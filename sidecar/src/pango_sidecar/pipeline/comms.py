# Icarus Pango addition — Apache-2.0
"""Stage `comms_analysis`: score each round's comms with the local model, check every answer, roll up the match.

The model runs in `workers/llm.py`, a child process holding one GGUF, while this process holds the GPU lock,
so Whisper and the LLM never share VRAM. Each round is one request: temperature 0, a fixed seed and a JSON
schema enforced by llama.cpp. pydantic validates the answer; a bad answer gets one retry, then that round is
marked failed. Results are cached per round in `comms.json`, keyed by the VOD id, the audio track, a hash of
the prompt inputs, the model's SHA-256 and `PROMPT_VERSION`, so a cancelled run resumes.

With no installed model for the chosen family the stage returns status "queued" and the analysis dir goes
into `comms_queue.json`; the queue runs when an LLM finishes downloading.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import logging
import math
import os
import queue
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Self

from pydantic import ValidationError

from .. import settings
from ..protocol import SidecarError
from . import asr, gpu
from . import comms_check as C
from . import comms_prompt as P
from . import comms_schema as S
from . import vocab as V
from .icrp_writer import read_icrp

log = logging.getLogger("pango_sidecar")

CACHE_NAME = "comms.json"
QUEUE_NAME = "comms_queue.json"
CONTEXTS = (8192, 6144, 4096)
SLOW_CONTEXT = 6144
CAP_MB = 6144
OVERHEAD_MB = 700
SEED = 7
MAX_TOKENS = 1100
LOAD_TIMEOUT_S = 600
ANSWER_TIMEOUT_S = 900
MIB = 1 << 20


class LoadFailed(SidecarError):
    def __init__(self, detail: str):
        super().__init__("LLM_LOAD_FAILED", detail, "The comms model couldn't be loaded.")


class WorkerFailed(SidecarError):
    def __init__(self, detail: str):
        super().__init__("LLM_FAILED", detail, "The comms model stopped while scoring.")


@dataclass(frozen=True)
class Runtime:
    asset_id: str
    family: str
    title: str
    licence: str
    path: Path
    sha256: str
    n_ctx: int
    gpu_layers: int
    slow: bool
    note: str | None = None
    backend: str = "cuda"

    def describe(self) -> dict[str, Any]:
        return {"id": self.asset_id, "family": self.family, "title": self.title, "licence": self.licence,
                "file": self.path.name, "sha256": self.sha256, "nCtx": self.n_ctx, "gpuLayers": self.gpu_layers,
                "slowMode": self.slow, "note": self.note, "backend": self.backend}


def model_sha(asset) -> str:
    shas = [f.sha256 or "" for f in asset.files]
    return shas[0] if len(shas) == 1 else hashlib.sha256("+".join(shas).encode()).hexdigest()


def _runtime(asset, folder: Path, n_ctx: int, gpu_layers: int, slow: bool, note: str | None,
             backend: str = "cuda") -> Runtime:
    return Runtime(asset.id, asset.family or "", asset.title, asset.licence, folder / asset.files[0].name,
                   model_sha(asset), n_ctx, gpu_layers, slow, note, backend)


def plan_runtimes(candidates: list[tuple[Any, Path]], free_mb: int | None, cap_mb: int = CAP_MB,
                  integrated: bool = False) -> list[Runtime]:
    """Ways to run, best first: the biggest model that fits in min(free VRAM, cap) at the longest context,
    shorter contexts, then the smallest model with some layers on the GPU, then the graphics chip, then the CPU."""
    ordered = sorted(candidates, key=lambda c: -c[0].size)
    budget = min(free_mb, cap_mb) if free_mb else 0
    plans: list[Runtime] = []
    for asset, folder in ordered:
        kv = int(asset.extra.get("kvBytesPerToken", 131072))
        for n_ctx in CONTEXTS:
            need = math.ceil((asset.size + kv * n_ctx) / MIB) + OVERHEAD_MB
            if free_mb is not None and need <= budget:
                note = None if n_ctx == CONTEXTS[0] else f"Context cut to {n_ctx} tokens to fit {budget} MiB of VRAM."
                plans.append(_runtime(asset, folder, n_ctx, -1, False, note))
    smallest, folder = ordered[-1]
    if integrated and free_mb is None:
        plans.append(_runtime(smallest, folder, 4096, -1, False, "Running on the graphics chip.",
                              backend="vulkan"))
    if free_mb:
        layers = int(smallest.extra.get("layers", 32))
        kv = int(smallest.extra.get("kvBytesPerToken", 131072))
        room = budget - OVERHEAD_MB - math.ceil(kv * SLOW_CONTEXT / MIB)
        n = min(layers - 1, math.floor(layers * room * MIB / smallest.size)) if room > 0 else 0
        if n > 0:
            plans.append(_runtime(smallest, folder, SLOW_CONTEXT, n, True,
                                  f"Slow mode: {n} of {layers} layers fit in {budget} MiB of free VRAM."))
    if integrated:
        why = "the graphics chip could not load the model"
    elif free_mb is None:
        why = "no graphics chip was usable"
    else:
        why = f"only {free_mb} MiB of VRAM free"
    plans.append(_runtime(smallest, folder, SLOW_CONTEXT, 0, True, f"Slow mode on the CPU: {why}.",
                          backend="cpu"))
    return plans


def engine_ready() -> bool:
    try:
        return importlib.util.find_spec("llama_cpp") is not None
    except (ImportError, ValueError):
        return False


CRASH_CODES = {
    0xC000001D: "the comms engine uses processor instructions this CPU doesn't have",
    0xC0000005: "the comms engine crashed (access violation)",
    0xC0000409: "the comms engine crashed (stack buffer overrun)",
}


def crash_reason(code: int | None, last_note: str | None) -> str:
    """Plain words for how the worker died; Windows exit codes arrive as signed or unsigned 32-bit ints."""
    if code is not None and (code & 0xFFFFFFFF) in CRASH_CODES:
        return f"{CRASH_CODES[code & 0xFFFFFFFF]} (exit code {code & 0xFFFFFFFF:#x})"
    if last_note:
        return last_note
    return f"the worker exited with code {code}" if code is not None else "the worker exited"


class Worker:
    """The llm worker process. Answers come back through a reader thread so a cancel never waits on a read."""

    def __init__(self, runtime: Runtime, ctx: Any | None, python: str = sys.executable):
        self.runtime = runtime
        self.ctx = ctx
        self.python = python
        self.proc: subprocess.Popen | None = None
        self.notes: deque[str] = deque(maxlen=12)
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._n = 0
        self.peak_mb: int | None = None
        self._baseline_mb: int | None = None
        self._sampling = threading.Event()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def start(self) -> dict[str, Any]:
        env = os.environ.copy()
        env["HF_HUB_OFFLINE"] = "1"
        env.pop("HF_TOKEN", None)
        env.pop("HUGGING_FACE_HUB_TOKEN", None)
        env["PANGO_LLM_BACKEND"] = self.runtime.backend
        if self.runtime.backend == "cpu":
            env["CUDA_VISIBLE_DEVICES"] = ""
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self._baseline_mb = _used_mb()
        self.proc = subprocess.Popen(
            [self.python, "-m", "pango_sidecar.workers.llm", str(self.runtime.path), str(self.runtime.n_ctx),
             str(self.runtime.gpu_layers), str(SEED)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
            env=env, creationflags=flags,
        )
        threading.Thread(target=self._read_out, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()
        if self._baseline_mb is not None:
            self._sampling.set()
            threading.Thread(target=self._sample_vram, daemon=True).start()
        try:
            ready = self._next(LOAD_TIMEOUT_S)
        except WorkerFailed as exc:
            raise LoadFailed(str(exc)) from exc
        if not ready.get("ready"):
            self.close()
            raise LoadFailed(str(ready.get("error") or (self.notes[-1] if self.notes else "no answer")))
        return ready

    def ask(self, messages: list[dict], schema: dict) -> dict[str, Any]:
        assert self.proc is not None and self.proc.stdin is not None
        self._n += 1
        request = {"id": str(self._n), "messages": messages, "schema": schema, "maxTokens": MAX_TOKENS}
        try:
            self.proc.stdin.write(json.dumps(request, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except OSError as exc:
            raise WorkerFailed(f"worker stdin closed: {exc}") from exc
        return self._next(ANSWER_TIMEOUT_S)

    def close(self) -> None:
        self._sampling.clear()
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
            proc.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            proc.kill()
            proc.wait()

    def _next(self, timeout_s: float) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_s
        while True:
            if self.ctx is not None and self.ctx.cancelled:
                self.close()
                self.ctx.check_cancelled()
            try:
                line = self._lines.get(timeout=0.25)
            except queue.Empty:
                if time.monotonic() > deadline:
                    self.close()
                    raise WorkerFailed("the comms model took too long to answer") from None
                continue
            if line is None:
                raise WorkerFailed(self._exit_reason())
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                self.notes.append(line[-300:])

    def _exit_reason(self) -> str:
        code = None
        if self.proc is not None:
            try:
                code = self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        return crash_reason(code, self.notes[-1] if self.notes else None)

    def _read_out(self) -> None:
        proc = self.proc
        assert proc is not None and proc.stdout is not None
        for line in proc.stdout:
            if line.strip():
                self._lines.put(line)
        self._lines.put(None)

    def _read_err(self) -> None:
        proc = self.proc
        assert proc is not None and proc.stderr is not None
        for line in proc.stderr:
            text = line.strip()
            if text and "hf_" not in text.lower():
                self.notes.append(text[-300:])

    def _sample_vram(self) -> None:
        while self._sampling.is_set():
            used = _used_mb()
            if used is not None and self._baseline_mb is not None:
                self.peak_mb = max(self.peak_mb or 0, used - self._baseline_mb)
            time.sleep(1.0)


def _used_mb() -> int | None:
    from ..assets import hardware

    card = hardware.gpu()
    return card.total_mb - card.free_mb if card else None


def _free_mb() -> int | None:
    from ..assets import hardware

    card = hardware.gpu()
    return card.free_mb if card else None


def inputs_hash(analysis: dict[str, Any], cache: Path) -> str:
    transcript = analysis.get("transcript") or {}
    segs = [[s.get("id"), s.get("round"), s.get("vodStartMs"), s.get("vodEndMs"), s.get("speaker"), s.get("text")]
            for s in transcript.get("segments") or []]
    keys = ("index", "number", "side", "scoreBefore", "winner", "endReason", "vodStartMs", "vodBuyEndMs",
            "vodEndMs", "plant")
    rounds = [{k: r.get(k) for k in keys} for r in analysis.get("rounds") or []]
    icrp = cache / "pango.icrp"
    positions = hashlib.sha256(icrp.read_bytes()).hexdigest() if icrp.is_file() else None
    players = sorted(p.get("agent") or "" for p in analysis.get("players") or [])
    doc = {"map": analysis.get("map"), "segments": segs, "rounds": rounds, "positions": positions,
           "players": players, "vocab": V.load().version}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, default=str).encode()).hexdigest()


def cache_key(analysis: dict[str, Any], inputs: str, sha: str) -> str:
    doc = {"vod": (analysis.get("vod") or {}).get("id"),
           "track": (analysis.get("transcript") or {}).get("audioTrack"),
           "inputs": inputs, "model": sha, "prompt": S.PROMPT_VERSION}
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()


def _load_cache(cache: Path) -> dict[str, Any]:
    path = cache / CACHE_NAME
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(cache: Path, doc: dict[str, Any]) -> None:
    path = cache / CACHE_NAME
    tmp = path.with_suffix(".json.partial")
    tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


LOBBY_SIZE = 5
TRACK_CONFIDENCE = 0.5
AGENT_NAMES = {"pheonix": "Phoenix", "kayo": "KAY/O"}


def agent_name(name: str, vocab: V.Vocab) -> str:
    low = name.lower()
    return AGENT_NAMES.get(low) or next((a for a in vocab.agents if a.lower() == low), name.title())


def lobby(players: list[dict], samples: dict[str, list], vocab: V.Vocab) -> dict[str, list[str]]:
    """The five agents seen longest per team. The minimap gives one entry per track, so a match has hundreds,
    with noisy agent labels; samples times label confidence picks the likely lobby."""
    weight: dict[tuple[str, str], float] = {}
    for p in players:
        team, agent = p.get("team"), p.get("agent")
        if team in ("Blue", "Red") and agent and float(p.get("confidence") or 0) >= TRACK_CONFIDENCE:
            key = (team, agent_name(agent, vocab))
            weight[key] = weight.get(key, 0.0) + len(samples.get(p["subject"], [])) * float(p["confidence"])
    out: dict[str, list[str]] = {"Blue": [], "Red": []}
    for (team, agent), w in sorted(weight.items(), key=lambda kv: -kv[1]):
        if w > 0 and len(out[team]) < LOBBY_SIZE:
            out[team].append(agent)
    return out


def _positions(analysis: dict[str, Any], cache: Path,
               vocab: V.Vocab) -> tuple[tuple[list[dict], dict, list[dict]] | None, dict[str, list[str]]]:
    """(players, samples, callouts) for the prompt with one merged track per lobby agent, and the lobby."""
    icrp = cache / "pango.icrp"
    if not icrp.is_file():
        return None, {}
    try:
        from . import assets as game

        _document, samples = read_icrp(icrp)
        callouts = game.map_info(str(analysis.get("map"))).get("callouts") or []
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        return None, {}
    tracks = analysis.get("players") or []
    teams = lobby(tracks, samples, vocab)
    merged: dict[str, list] = {}
    for p in tracks:
        team, agent = p.get("team"), p.get("agent")
        if team not in teams or not agent or float(p.get("confidence") or 0) < TRACK_CONFIDENCE:
            continue
        name = agent_name(agent, vocab)
        if name in teams[team]:
            merged.setdefault(f"{team}:{name}", []).extend(samples.get(p["subject"], []))
    players = [{"subject": key, "team": key.split(":")[0], "name": key.split(":")[1]} for key in merged]
    for rows in merged.values():
        rows.sort(key=lambda row: row[0])
    if not players or not callouts:
        return None, teams
    return (players, merged, callouts), teams


def fill_sides(rounds: list[dict]) -> dict[int, str]:
    """Round index -> side for rounds the video gave none, from the majority side of the same half."""
    halves: dict[int, list[str]] = {}
    for r in rounds:
        if r.get("side") in ("attack", "defense"):
            halves.setdefault(int(r.get("half") or 0), []).append(r["side"])
    out = {}
    for r in rounds:
        known = halves.get(int(r.get("half") or 0))
        if r.get("side") not in ("attack", "defense") and known:
            out[int(r["index"])] = max(set(known), key=known.count)
    return out


def _silent_round(index: int, lines: list[P.Line]) -> dict[str, Any]:
    return {"round": index, "status": "silent", "score": None, "subScores": None, "issues": [], "goodMoments": [],
            "summary": "Nobody spoke this round.", "takeaway": None, "dropped": C.empty_drops(), "source": "llm",
            "confidence": C.line_confidence(lines)}


def _failed_round(index: int, reason: str, attempts: int) -> dict[str, Any]:
    return {"round": index, "status": "failed", "score": None, "subScores": None, "issues": [], "goodMoments": [],
            "summary": None, "takeaway": None, "dropped": C.empty_drops(), "source": "llm", "confidence": None,
            "error": reason[-300:], "attempts": attempts}


def _short(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        first = exc.errors()[0]
        return f"{'.'.join(map(str, first.get('loc', ())))}: {first.get('msg')}"
    return str(exc)[:200]


def score_round(worker: Worker, system: str, facts: P.RoundFacts, lines: list[P.Line], rows: list[str] | None,
                window: tuple[int, int]) -> dict[str, Any]:
    """One round through the model: validate, retry once with the reason, then check the answer."""
    with_positions = bool(rows)
    schema = S.json_schema(with_positions)
    msgs = P.messages(system, facts, lines, rows)
    if P.estimate_tokens(msgs[0]["content"] + msgs[1]["content"]) + MAX_TOKENS > worker.runtime.n_ctx and rows:
        rows, with_positions = None, False
        schema = S.json_schema(False)
        msgs = P.messages(system, facts, lines, None)
    seconds, prompt_tokens, completion_tokens = 0.0, 0, 0
    reason = ""
    for attempt in (1, 2):
        reply = worker.ask(msgs, schema)
        if "error" in reply:
            reason = str(reply["error"])
            if rows:
                rows, with_positions = None, False
                schema = S.json_schema(False)
                msgs = P.messages(system, facts, lines, None)
            continue
        seconds += float(reply.get("seconds") or 0)
        prompt_tokens += int(reply.get("promptTokens") or 0)
        completion_tokens += int(reply.get("completionTokens") or 0)
        try:
            raw = S.parse(reply["text"])
        except (ValidationError, ValueError) as exc:
            reason = _short(exc)
            msgs = [*msgs, {"role": "assistant", "content": reply["text"]},
                    {"role": "user", "content": f"That answer was not valid ({reason}). Answer again with the JSON "
                                                "object only, with scores from 0 to 100 and short text fields."}]
            continue
        result = C.check_round(raw, lines, window, with_positions, P.checkable_lines(lines, facts))
        result.update(round=facts.index, attempts=attempt, seconds=round(seconds, 2), promptTokens=prompt_tokens,
                      completionTokens=completion_tokens, positions=with_positions)
        return result
    return _failed_round(facts.index, reason or "no valid answer", 2)


def run(analysis: dict[str, Any], cache: Path, ctx: Any | None = None, *, manager=None,
        family: str | None = None) -> dict[str, Any]:
    """The `comms` object for analysis.json. Never raises for a missing model: that is status "queued"."""
    base = {"promptVersion": S.PROMPT_VERSION}
    transcript = analysis.get("transcript") or {}
    rounds = analysis.get("rounds") or []
    if not rounds or not transcript:
        return {**base, "status": "skipped", "reason": "no-transcript", "rounds": []}
    family = family or settings.load()["llmFamily"]
    if not engine_ready():
        enqueue(cache)
        return {**base, "status": "queued", "reason": "no-engine", "family": family, "rounds": []}
    from ..assets import hardware
    from ..assets import manager as manager_mod

    mgr = manager or manager_mod.shared()
    candidates = [(a, mgr.path(a)) for a in mgr.assets if a.kind == "llm" and a.family == family and mgr.installed(a)]
    if not candidates:
        enqueue(cache)
        return {**base, "status": "queued", "reason": "no-model", "family": family, "rounds": []}
    with gpu.exclusive(ctx, "comms", "Waiting for the GPU to score comms"):
        card = hardware.gpu()
        nvidia = card is not None and card.kind == "nvidia"
        return _score_all(analysis, cache, ctx, plan_runtimes(
            candidates, card.free_mb if nvidia else None,
            integrated=card is not None and card.kind == "vulkan"), family)


def _score_all(analysis: dict[str, Any], cache: Path, ctx: Any | None, plans: list[Runtime],
               family: str) -> dict[str, Any]:
    started = time.monotonic()
    free_at_start = _free_mb()
    rounds = analysis["rounds"]
    segments = (analysis.get("transcript") or {}).get("segments") or []
    duration = int((analysis.get("vod") or {}).get("durationMs") or max(r["vodEndMs"] for r in rounds) + 10000)
    windows = {w.round: (w.start, w.end) for w in asr.windows_for(rounds, duration)}
    vocab = V.load()
    where, teams = _positions(analysis, cache, vocab)
    system = P.system_prompt(vocab, str(analysis.get("map")), teams)
    inferred = fill_sides(rounds)
    inputs = inputs_hash(analysis, cache)
    stored = _load_cache(cache)
    by_round: dict[int, list[dict]] = {}
    for seg in segments:
        if seg.get("round") is not None:
            by_round.setdefault(int(seg["round"]), []).append(seg)

    runtime = plans[0]
    key = cache_key(analysis, inputs, runtime.sha256)
    done: dict[str, dict] = dict(stored.get("rounds") or {}) if stored.get("key") == key else {}
    results: dict[int, dict] = {}
    warnings: list[str] = []
    worker: Worker | None = None
    ready: dict[str, Any] = {}
    total = len(rounds)
    try:
        for i, rnd in enumerate(rounds):
            index = int(rnd["index"])
            if ctx is not None:
                ctx.check_cancelled()
            lines = P.lines_for(by_round.get(index, []))
            cached = done.get(str(index))
            if cached is not None and cached.get("status") != "failed":
                results[index] = cached
            elif not lines:
                results[index] = _silent_round(index, lines)
            else:
                if worker is None:
                    worker, ready, runtime = _start(plans, ctx, warnings)
                    new_key = cache_key(analysis, inputs, runtime.sha256)
                    if new_key != key:
                        key, done = new_key, {}
                if ctx is not None:
                    ctx.progress("comms", i / total, f"Scoring comms, round {rnd.get('number', index + 1)}")
                facts = P.facts_for(rnd)
                if index in inferred:
                    facts = replace(facts, side=inferred[index],
                                    notes=["Our side is inferred from the other rounds of this half."])
                rows = P.positions(*where, facts) if where else None
                try:
                    results[index] = score_round(worker, system, facts, lines, rows, windows.get(index, (0, duration)))
                except WorkerFailed as exc:
                    warnings.append(f"The comms model stopped on round {index + 1}: {exc}")
                    worker.close()
                    worker = None
                    results[index] = _failed_round(index, str(exc), 1)
            done[str(index)] = results[index]
            _save_cache(cache, {"key": key, "model": runtime.describe(), "rounds": done})
            if ctx is not None:
                ctx.emit("comms", round=results[index])
    finally:
        peak = worker.peak_mb if worker else None
        if worker is not None:
            worker.close()
    ordered = [results[int(r["index"])] for r in rounds]
    scored = [r for r in ordered if r["status"] == "ok"]
    failed = [r for r in ordered if r["status"] == "failed"]
    status = "failed" if failed and not scored else "partial" if failed else "ok"
    if runtime.note:
        warnings.append(runtime.note)
    llm_seconds = sum(float(r.get("seconds") or 0) for r in ordered)
    wall = time.monotonic() - started
    if ctx is not None:
        ctx.progress("comms", 1.0, f"Scored comms for {len(scored)} rounds")
    return {
        "promptVersion": S.PROMPT_VERSION,
        "status": status,
        "family": family,
        "model": runtime.describe(),
        "key": key,
        "createdAt": dt.datetime.now(dt.UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "rounds": ordered,
        "match": C.match_summary(ordered, rounds, segments),
        "stats": {
            "roundsScored": len(scored),
            "llmSeconds": round(llm_seconds, 1),
            "wallSeconds": round(wall, 1),
            "loadSeconds": ready.get("seconds"),
            "promptTokens": sum(int(r.get("promptTokens") or 0) for r in ordered),
            "completionTokens": sum(int(r.get("completionTokens") or 0) for r in ordered),
            "peakVramMb": peak,
            "freeVramMbAtStart": free_at_start,
        },
        "warnings": warnings,
    }


def _start(plans: list[Runtime], ctx: Any | None, warnings: list[str]) -> tuple[Worker, dict[str, Any], Runtime]:
    errors = []
    for runtime in plans:
        if ctx is not None:
            ctx.progress("comms", 0.0, f"Loading {runtime.title}")
        worker = Worker(runtime, ctx)
        try:
            return worker, worker.start(), runtime
        except LoadFailed as exc:
            errors.append(f"{runtime.asset_id} at {runtime.n_ctx} tokens: {exc}")
            log.warning("comms model load failed: %s", errors[-1])
    warnings.extend(errors)
    raise LoadFailed("; ".join(errors) or "no way to run the comms model")


# Queue: analyses waiting for a model.

_QUEUE_LOCK = threading.Lock()
_DIR_LOCKS: dict[str, threading.Lock] = {}
_RUNNER: threading.Thread | None = None


def queue_path() -> Path:
    return settings.local_root() / QUEUE_NAME


def queued() -> list[str]:
    try:
        return list(json.loads(queue_path().read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, TypeError):
        return []


def _write_queue(items: list[str]) -> None:
    path = queue_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.partial")
    tmp.write_text(json.dumps(items), encoding="utf-8")
    tmp.replace(path)


def enqueue(cache: Path) -> None:
    with _QUEUE_LOCK:
        items = queued()
        if str(cache) not in items:
            _write_queue([*items, str(cache)])


def dequeue(cache: Path) -> None:
    with _QUEUE_LOCK:
        items = queued()
        if str(cache) in items:
            _write_queue([i for i in items if i != str(cache)])


def dir_lock(cache: Path) -> threading.Lock:
    with _QUEUE_LOCK:
        return _DIR_LOCKS.setdefault(str(cache), threading.Lock())


def update(cache: Path, ctx: Any | None = None, *, manager=None) -> dict[str, Any]:
    """Run the stage on the analysis.json in `cache` and save it with the new `comms` object."""
    from . import export
    from .models import Analysis

    with dir_lock(cache):
        analysis = export.read(cache)
        if analysis is None:
            dequeue(cache)
            raise SidecarError("NO_ANALYSIS", f"no analysis.json in {cache}",
                               "This video has no saved analysis yet. Analyze it first.")
        doc = analysis.to_json()
        comms = run(doc, cache, ctx, manager=manager)
        if comms["status"] != "queued":
            dequeue(cache)
        doc["comms"] = comms
        doc["schemaVersion"] = max(int(doc.get("schemaVersion", 1)), 2)
        path = export.write(Analysis.model_validate(doc), cache)
    return {"path": str(path), **{k: comms.get(k) for k in ("status", "reason", "family", "model", "stats")}}


def process_queue(manager=None) -> int:
    """Runs every queued analysis that now has a model. Returns how many ran."""
    ran = 0
    for item in queued():
        cache = Path(item)
        if not (cache / "analysis.json").is_file():
            dequeue(cache)
            continue
        try:
            result = update(cache, None, manager=manager)
        except SidecarError as exc:
            log.warning("queued comms analysis for %s failed: %s", cache.name, exc)
            continue
        if result["status"] == "queued":
            break
        ran += 1
    return ran


def start_queue(manager=None) -> bool:
    """Runs the queue on a background thread unless one is already running or nothing waits."""
    global _RUNNER
    with _QUEUE_LOCK:
        if (_RUNNER is not None and _RUNNER.is_alive()) or not queued():
            return False
        _RUNNER = threading.Thread(target=process_queue, args=(manager,), name="comms-queue", daemon=True)
        _RUNNER.start()
        return True


def watch(manager) -> None:
    """Start the queue whenever an LLM finishes downloading, and once now in case one already has."""
    manager.on_installed.append(lambda asset: asset.kind == "llm" and start_queue(manager))
    start_queue(manager)
