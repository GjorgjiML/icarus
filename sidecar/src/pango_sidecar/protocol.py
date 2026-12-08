"""NDJSON protocol (SPEC.md §6). stdout carries protocol lines only; logs go to stderr.

Quick methods (ping, cancel) answer on the reader thread. Everything else runs on its own worker thread so
the reader keeps taking lines, which is what lets `cancel` reach a running `analyze`.
"""

from __future__ import annotations

import json
import logging
import sys
import threading
from collections.abc import Callable
from typing import Any, TextIO

from . import __version__

log = logging.getLogger("pango_sidecar")


class SidecarError(Exception):
    def __init__(self, code: str, message: str, user_message: str | None = None):
        super().__init__(message)
        self.code = code
        self.user_message = user_message or message


class Cancelled(SidecarError):
    def __init__(self) -> None:
        super().__init__("CANCELLED", "request was cancelled", "Analysis was cancelled.")


class Channel:
    def __init__(self, out: TextIO):
        self._out = out
        self._lock = threading.Lock()

    def send(self, obj: dict[str, Any]) -> None:
        line = json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n"
        with self._lock:
            self._out.write(line)
            self._out.flush()


class Context:
    """One request as its handler sees it: progress/partial events out, cancellation in."""

    def __init__(self, req_id: str, channel: Channel, server: Server | None = None):
        self.id = req_id
        self.server = server
        self._channel = channel
        self._cancel = threading.Event()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def cancel(self) -> None:
        self._cancel.set()

    def check_cancelled(self) -> None:
        if self._cancel.is_set():
            raise Cancelled()

    def progress(self, stage: str, pct: float, message: str = "") -> None:
        self._channel.send(
            {"id": self.id, "event": "progress", "stage": stage, "pct": round(min(max(pct, 0.0), 1.0), 4),
             "message": message}
        )

    def emit(self, event: str, **payload: Any) -> None:
        self._channel.send({"id": self.id, "event": event, **payload})


Handler = Callable[[dict[str, Any], Context], Any]
_HANDLERS: dict[str, tuple[Handler, bool]] = {}


def method(name: str, *, inline: bool = False) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        _HANDLERS[name] = (fn, inline)
        return fn

    return deco


class Server:
    def __init__(self, out: TextIO):
        self.channel = Channel(out)
        self._active: dict[str, Context] = {}
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()

    def handle_line(self, line: str) -> None:
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            self.channel.send({"id": None, "error": {"code": "BAD_JSON", "message": str(exc)}})
            return
        if not isinstance(req, dict):
            self.channel.send({"id": None, "error": {"code": "BAD_JSON", "message": "request must be a JSON object"}})
            return
        req_id = str(req.get("id"))
        entry = _HANDLERS.get(req.get("method", ""))
        if entry is None:
            self.channel.send({"id": req_id, "error": {"code": "UNKNOWN_METHOD", "message": str(req.get("method"))}})
            return
        fn, inline = entry
        params = req.get("params") or {}
        ctx = Context(req_id, self.channel, self)
        if inline:
            self._run(fn, params, ctx, track=False)
            return
        with self._lock:
            self._active[req_id] = ctx
        thread = threading.Thread(target=self._run, args=(fn, params, ctx), name=f"req-{req_id}", daemon=True)
        self._threads.append(thread)
        thread.start()

    def cancel(self, req_id: str) -> bool:
        with self._lock:
            ctx = self._active.get(req_id)
        if ctx is None:
            return False
        ctx.cancel()
        return True

    def wait(self) -> None:
        for thread in self._threads:
            thread.join()

    def _run(self, fn: Handler, params: dict[str, Any], ctx: Context, track: bool = True) -> None:
        try:
            result = fn(params, ctx)
            self.channel.send({"id": ctx.id, "result": result})
        except SidecarError as exc:
            self.channel.send(
                {"id": ctx.id, "error": {"code": exc.code, "message": str(exc), "userMessage": exc.user_message}}
            )
        except Exception as exc:
            log.exception("request %s failed", ctx.id)
            self.channel.send({"id": ctx.id, "error": {"code": "INTERNAL", "message": repr(exc)}})
        finally:
            if track:
                with self._lock:
                    self._active.pop(ctx.id, None)


@method("ping", inline=True)
def _ping(_params: dict[str, Any], _ctx: Context) -> dict[str, Any]:
    return {"version": __version__}


@method("cancel", inline=True)
def _cancel(params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    target = str(params.get("id"))
    return {"id": target, "cancelled": ctx.server is not None and ctx.server.cancel(target)}


@method("probe_vod")
def _probe(params: dict[str, Any], _ctx: Context) -> dict[str, Any]:
    from .pipeline import ingest, proxy

    info = ingest.probe(params["path"])
    return {**info, "proxyReason": proxy.recommended(info)}


@method("make_proxy")
def _make_proxy(params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    from .pipeline import proxy

    return proxy.make(params, ctx)


@method("analyze")
def _analyze(params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    from .pipeline import run

    return run.analyze(params, ctx)


@method("model_status")
def _model_status(params: dict[str, Any], _ctx: Context) -> dict[str, Any]:
    from .pipeline import asr

    return asr.model_status(params.get("preset", "accurate"))


@method("engine_status")
def _engine_status(_params: dict[str, Any], _ctx: Context) -> dict[str, Any]:
    """Which optional package groups (pyproject extras) this environment has, so the app syncs only what's missing."""
    import importlib.metadata
    import importlib.util

    def module(name: str) -> bool:
        try:
            return importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            return False

    def dist(name: str) -> bool:
        try:
            importlib.metadata.version(name)
            return True
        except importlib.metadata.PackageNotFoundError:
            return False

    return {"version": __version__, "asr": module("faster_whisper"), "gpu": dist("onnxruntime-gpu"),
            "llm": module("llama_cpp"), "llmBackend": _llm_backend(), "diarize": module("pyannote.audio")}


def _llm_backend() -> str:
    """Which llama-cpp-python wheel is installed: cuda, vulkan, cpu, or empty when it is missing."""
    import importlib.util
    from pathlib import Path

    try:
        spec = importlib.util.find_spec("llama_cpp")
    except (ImportError, ValueError):
        return ""
    if spec is None or not spec.origin:
        return ""
    names = [path.name.lower() for path in Path(spec.origin).parent.rglob("*")
             if path.suffix.lower() in {".dll", ".so", ".dylib"}]
    if any("vulkan" in name for name in names):
        return "vulkan"
    if any("cuda" in name or "cublas" in name for name in names):
        return "cuda"
    return "cpu"


_WATCH_LOCK = threading.Lock()
_watching = False


def _assets():
    """The shared asset manager. The first call also starts queued comms runs whenever an LLM lands."""
    global _watching
    from .assets import manager

    shared = manager.shared()
    with _WATCH_LOCK:
        if not _watching:
            _watching = True
            from .pipeline import comms

            comms.watch(shared)
    return shared


@method("analyze_comms")
def _analyze_comms(params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Score comms for an analysis already on disk: {analysisDir} or {vodId, cacheDir?}."""
    from pathlib import Path

    from .pipeline import comms, ingest

    if params.get("analysisDir"):
        cache = Path(params["analysisDir"])
    elif params.get("vodId"):
        cache = ingest.cache_dir(str(params["vodId"]), Path(params["cacheDir"]) if params.get("cacheDir") else None)
    else:
        raise SidecarError("BAD_PARAMS", "analysisDir or vodId is required", "Open an analyzed video first.")
    return comms.update(cache, ctx, manager=_assets())


@method("assets_status")
def _assets_status(_params: dict[str, Any], _ctx: Context) -> dict[str, Any]:
    return _assets().status()


@method("assets_download")
def _assets_download(params: dict[str, Any], _ctx: Context) -> dict[str, Any]:
    queued = _assets().download(params.get("ids"))
    return {**_assets().status(), "queued": queued}


@method("assets_pause")
def _assets_pause(params: dict[str, Any], _ctx: Context) -> dict[str, Any]:
    _assets().pause(params["id"])
    return _assets().status()


@method("assets_resume")
def _assets_resume(params: dict[str, Any], _ctx: Context) -> dict[str, Any]:
    _assets().resume(params["id"])
    return _assets().status()


@method("assets_cancel")
def _assets_cancel(params: dict[str, Any], _ctx: Context) -> dict[str, Any]:
    _assets().cancel(params["id"])
    return _assets().status()


@method("assets_verify")
def _assets_verify(params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    results = _assets().verify(params.get("ids"), lambda pct, msg: ctx.progress("verify", pct, msg))
    return {**_assets().status(), "results": results}


@method("storage_move")
def _storage_move(params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    from pathlib import Path

    _assets().move_storage(Path(params["path"]), lambda pct, msg: ctx.progress("move", pct, msg))
    return _assets().status()


def serve(inp: TextIO, out: TextIO) -> int:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    server = Server(out)
    for line in inp:
        line = line.strip()
        if line:
            server.handle_line(line)
    # stdin closed: let running work finish (a terminal user piping one request expects its answer).
    server.wait()
    return 0
