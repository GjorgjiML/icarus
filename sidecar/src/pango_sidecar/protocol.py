"""NDJSON protocol (SPEC.md §6). stdout carries protocol lines only; logs go to stderr."""

from __future__ import annotations

import json
import logging
import sys
from typing import Any, Callable, TextIO

from . import __version__

log = logging.getLogger("pango_sidecar")


class SidecarError(Exception):
    def __init__(self, code: str, message: str, user_message: str | None = None):
        super().__init__(message)
        self.code = code
        self.user_message = user_message or message


class Channel:
    def __init__(self, out: TextIO):
        self._out = out

    def send(self, obj: dict[str, Any]) -> None:
        self._out.write(json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n")
        self._out.flush()

    def progress(self, req_id: str, stage: str, pct: float, message: str = "") -> None:
        self.send({"id": req_id, "event": "progress", "stage": stage, "pct": round(pct, 4), "message": message})


Handler = Callable[[str, dict[str, Any], Channel], Any]
_HANDLERS: dict[str, Handler] = {}


def method(name: str) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        _HANDLERS[name] = fn
        return fn

    return deco


@method("ping")
def _ping(_id: str, _params: dict[str, Any], _ch: Channel) -> dict[str, Any]:
    return {"version": __version__}


@method("probe_vod")
def _probe(_id: str, params: dict[str, Any], _ch: Channel) -> dict[str, Any]:
    from .pipeline import ingest

    return ingest.probe(params["path"])


@method("analyze")
def _analyze(req_id: str, params: dict[str, Any], ch: Channel) -> dict[str, Any]:
    # M1: ingest -> rounds -> asr -> vocab_correct -> export. Implemented milestone by milestone.
    raise SidecarError("NOT_IMPLEMENTED", "analyze is implemented in milestone 1", "Match analysis isn't built yet.")


def handle_line(line: str, ch: Channel) -> None:
    try:
        req = json.loads(line)
    except json.JSONDecodeError as exc:
        ch.send({"id": None, "error": {"code": "BAD_JSON", "message": str(exc)}})
        return
    req_id = str(req.get("id"))
    fn = _HANDLERS.get(req.get("method", ""))
    if fn is None:
        ch.send({"id": req_id, "error": {"code": "UNKNOWN_METHOD", "message": str(req.get("method"))}})
        return
    try:
        ch.send({"id": req_id, "result": fn(req_id, req.get("params") or {}, ch)})
    except SidecarError as exc:
        ch.send({"id": req_id, "error": {"code": exc.code, "message": str(exc), "userMessage": exc.user_message}})
    except Exception as exc:  # noqa: BLE001
        log.exception("request %s failed", req_id)
        ch.send({"id": req_id, "error": {"code": "INTERNAL", "message": repr(exc)}})


def serve(inp: TextIO, out: TextIO) -> int:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ch = Channel(out)
    for line in inp:
        line = line.strip()
        if line:
            handle_line(line, ch)
    return 0
