# Icarus Pango addition — Apache-2.0
"""The `analyze` request: ingest -> rounds -> asr -> vocab correction -> minimap -> comms -> analysis.json.

params: {vodPath, map, audioTrack?, startingSide?: "attack"|"defense", agents?: [..],
         options?: {asrPreset: "accurate"|"fast"|"cpu", stages: ["rounds", "minimap", "asr", "comms"],
                    allowDownload: bool},
         cacheDir?: <analyses root override>}

Events: progress (per stage), {"event": "round", "round": {...}} once rounds are known,
{"event": "segments", "round": i, "segments": [...]} after each round is transcribed, and
{"event": "comms", "round": {...}} as each round's comms are scored. Every stage caches its output in the VOD's
analysis dir, so a rerun with the same inputs (or after a cancel) picks up where it stopped. analysis.json is
written before the comms stage starts, so rounds and the transcript never wait on the comms model.
"""

from __future__ import annotations

import datetime as dt
import gc
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import __version__
from ..protocol import SidecarError
from . import asr, comms, diarize, export, frames, gpu, ingest, minimap
from . import rounds as R
from . import vocab as V
from .digits import templates_version
from .hud_layout import HudLayout, Rect, layout_for
from .models import Analysis, Quality, Transcript
from .vocab_correct import Corrector

if TYPE_CHECKING:
    from ..protocol import Context

STAGES = ("rounds", "minimap", "asr", "comms")


def _mmss(ms: float) -> str:
    s = int(ms // 1000)
    return f"{s // 60}:{s % 60:02d}"


def _choose_track(info: dict, requested: Any, cache: Path, ctx: Context) -> tuple[int, list[str]]:
    tracks = info["audioTracks"]
    if not tracks:
        raise SidecarError(
            "NO_AUDIO", "no audio stream", "This video has no audio, so there are no comms to read."
        )
    if requested is not None:
        k = int(requested)
        if not 0 <= k < len(tracks):
            raise SidecarError(
                "BAD_PARAMS",
                f"audio track {k} not in 0..{len(tracks) - 1}",
                "That audio track isn't in this video.",
            )
        return k, []
    if len(tracks) == 1:
        return 0, []
    ratios: dict[int, float] = {}
    for t in tracks:
        ctx.progress("audio", t["index"] / len(tracks), f"Listening for voices on track {t['index'] + 1}")
        wav = _audio(info, t["index"], cache, ctx)
        ratios[t["index"]] = ingest.speech_ratio(ingest.read_wav(wav)) or 0.0
    return pick_track(tracks, ratios)


VOICE_NAMES = re.compile(r"voice|comms?\b|\bmic|discord|team|party|chat", re.IGNORECASE)
MIN_VOICE_SPEECH = 0.02


def pick_track(tracks: list[dict], ratios: dict[int, float]) -> tuple[int, list[str]]:
    """A track named like a voice track wins when it carries any speech; otherwise the one with the most speech."""
    named = [t for t in tracks if VOICE_NAMES.search(t.get("label") or "") and
             ratios.get(t["index"], 0.0) >= MIN_VOICE_SPEECH]
    if named:
        best = max(named, key=lambda t: ratios[t["index"]])
        why = f"it is named as a voice track and has speech ({ratios[best['index']]:.0%})."
        return best["index"], [f"Picked audio track {best['index'] + 1} ({best['label']}): {why}"]
    best_index = max(ratios, key=lambda i: ratios[i])
    return best_index, [f"Picked audio track {best_index + 1}: it has the most speech ({ratios[best_index]:.0%})."]


TESTED_HUD_HEIGHTS = (720, 1080)


def _content(info: dict, cache: Path, ctx: Context) -> Rect | None:
    path = cache / "content.json"
    params = {"vod": info["id"], "level": frames.BAR_LEVEL}
    stages = ingest.StageCache(cache)
    if path.is_file() and stages.done("content", params):
        box = json.loads(path.read_text(encoding="utf-8")).get("content")
        return Rect(*box) if box else None
    ctx.progress("ingest", 0.5, "Looking for black bars")
    rect = frames.content_rect(info["path"], info["width"], info["height"], info["durationMs"])
    box = [rect.x, rect.y, rect.w, rect.h] if rect else None
    path.write_text(json.dumps({"content": box}), encoding="utf-8")
    stages.mark("content", params)
    return rect


def _layout(info: dict) -> HudLayout:
    box = info.get("content")
    return layout_for(info["width"], info["height"], content=Rect(*box) if box else None)


def frame_warnings(info: dict, layout: HudLayout) -> list[str]:
    out = []
    if info.get("content"):
        w, h = info["content"][2:]
        out.append(f"The game picture is {w}x{h} inside black bars, so HUD regions were placed inside it.")
    if layout.hud_height not in TESTED_HUD_HEIGHTS:
        out.append(f"The game picture is {layout.hud_height} pixels tall. Only 720 and 1080 were measured, so "
                   "round and minimap reads are scaled from those and less certain.")
    return out


def decode_warnings(decode: dict, duration_ms: int) -> list[str]:
    out = []
    last = decode.get("lastMs")
    if last is not None and duration_ms - last > DECODE_GAP_MS:
        out.append(f"The video stops decoding at {_mmss(last)} of {_mmss(duration_ms)}, so anything after that "
                   "is missing. The file may have been cut off.")
    if decode.get("errors"):
        out.append(f"ffmpeg reported {decode['errors']} decode errors, so some frames were skipped.")
    return out


DECODE_GAP_MS = 5000


def _audio(info: dict, track: int, cache: Path, ctx: Context) -> Path:
    wav = cache / f"audio{track}.wav"
    stages = ingest.StageCache(cache)
    params = {"vod": info["id"], "track": track, "rate": ingest.SAMPLE_RATE}
    if not (wav.is_file() and stages.done(f"audio{track}", params)):
        ingest.extract_audio(info["path"], track, wav, ctx)
        stages.mark(f"audio{track}", params)
    return wav


def _observations(info: dict, cache: Path, ctx: Context) -> tuple[list[R.Obs], dict]:
    """Top-bar reads and how far the video decoded ({lastMs, errors})."""
    layout = _layout(info)
    params = {
        "vod": info["id"],
        "fps": R.FPS,
        "sampler": "select-pts",
        "templates": templates_version(layout.hud_height),
        "topBar": [layout.top_bar.x, layout.top_bar.y, layout.top_bar.w, layout.top_bar.h],
    }
    path = cache / "rounds_obs.json"
    decode_path = cache / "decode.json"
    stages = ingest.StageCache(cache)
    if path.is_file() and stages.done("rounds_obs", params):
        decode = json.loads(decode_path.read_text(encoding="utf-8")) if decode_path.is_file() else {}
        return R.obs_from_rows(json.loads(path.read_text(encoding="utf-8"))), decode
    duration = info["durationMs"]

    def on_progress(frac: float, obs: list[R.Obs]) -> None:
        ctx.progress("rounds", frac, f"Reading the scoreboard ({_mmss(obs[-1].t)} of {_mmss(duration)})")

    report = frames.DecodeReport()
    obs = R.scan(info["path"], layout, duration, ctx, on_progress, report)
    decode = {"lastMs": report.last_ms, "errors": report.errors, "untimed": report.untimed}
    path.write_text(json.dumps(R.obs_to_rows(obs)), encoding="utf-8")
    decode_path.write_text(json.dumps(decode), encoding="utf-8")
    stages.mark("rounds_obs", params)
    return obs, decode


def _transcribe(
    info: dict,
    track: int,
    rounds: list[dict],
    map_name: str,
    agents: list[str] | None,
    options: dict,
    cache: Path,
    ctx: Context,
) -> tuple[list[dict], str, list[str]]:
    """Raw segments for every round (resuming per round), the model name used, and warnings."""
    wav = _audio(info, track, cache, ctx)
    windows = asr.windows_for(rounds, info["durationMs"])
    prompt, hotwords = asr.prompt_for(map_name, agents)
    preset = asr.preset_for(options.get("asrPreset", "accurate"))
    raw_path = cache / "asr_raw.json"

    def key_for(model: str) -> str:
        return ingest.StageCache._hash(
            {
                "vod": info["id"],
                "track": track,
                "model": model,
                "revision": asr.MODELS[model].revision,
                "prompt": prompt,
                "hotwords": hotwords,
                "windows": [w.__dict__ for w in windows],
            }
        )

    stored = json.loads(raw_path.read_text(encoding="utf-8")) if raw_path.is_file() else {}
    for model_name in (preset.model, asr.PRESETS["cpu"].model):
        if stored.get("key") == key_for(model_name) and len(stored.get("rounds", {})) == len(windows):
            segs = [s for w in windows for s in stored["rounds"].get(str(w.round), [])]
            return segs, model_name, list(stored.get("warnings", []))

    model, used, warnings = asr.load_model(
        preset_name=options.get("asrPreset", "accurate"),
        ctx=ctx,
        allow_download=bool(options.get("allowDownload")),
    )
    key = key_for(used.model)
    done: dict[str, list[dict]] = stored.get("rounds", {}) if stored.get("key") == key else {}
    todo = [w for w in windows if str(w.round) not in done]
    corrector = Corrector(V.load(), map_name, agents)
    for w in windows:
        if str(w.round) in done:
            ctx.emit("segments", round=w.round, segments=asr.apply_corrections(done[str(w.round)], corrector))

    def on_round(round_index: int, segs: list[dict]) -> None:
        done[str(round_index)] = segs
        tmp = raw_path.with_suffix(".json.partial")
        tmp.write_text(json.dumps({"key": key, "warnings": warnings, "rounds": done}), encoding="utf-8")
        tmp.replace(raw_path)
        ctx.emit("segments", round=round_index, segments=asr.apply_corrections(segs, corrector))

    samples = ingest.read_wav(wav)
    asr.transcribe(model, used, samples, todo, prompt, hotwords, ctx, on_round)
    segs = [s for w in windows for s in done.get(str(w.round), [])]
    return segs, used.model, warnings


def analyze(params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    vod_path = params.get("vodPath")
    map_name = params.get("map")
    if not vod_path or not map_name:
        raise SidecarError("BAD_PARAMS", "vodPath and map are required", "Pick a video and its map first.")
    options = params.get("options") or {}
    stages = tuple(options.get("stages") or STAGES)
    starting_side = params.get("startingSide")
    if starting_side not in (None, "attack", "defense"):
        raise SidecarError(
            "BAD_PARAMS", f"startingSide {starting_side!r}", "Starting side must be attack or defense."
        )
    agents = params.get("agents") or None

    ctx.progress("ingest", 0.0, "Reading the video")
    info = ingest.probe(vod_path)
    root = Path(params["cacheDir"]) if params.get("cacheDir") else None
    cache = ingest.cache_dir(info["id"], root)
    if info["durationMs"] <= 0:
        raise SidecarError("VOD_UNREADABLE", "zero duration", "This video seems to be empty.")
    content = _content(info, cache, ctx)
    info["content"] = [content.x, content.y, content.w, content.h] if content else None
    ctx.progress("ingest", 1.0, "Video read")
    warnings: list[str] = frame_warnings(info, _layout(info))

    rounds: list[dict] = []
    if "rounds" in stages:
        obs, decode = _observations(info, cache, ctx)
        warnings += decode_warnings(decode, info["durationMs"])
        found, round_warnings = R.assemble(obs, info["durationMs"], starting_side)
        warnings += round_warnings
        rounds = [r.to_json() for r in found]
        ctx.progress("rounds", 1.0, f"Found {len(rounds)} rounds")
        for r in rounds:
            ctx.emit("round", round=r)

    transcript = None
    if "asr" in stages and rounds:
        track, track_warnings = _choose_track(info, params.get("audioTrack"), cache, ctx)
        warnings += track_warnings
        with gpu.exclusive(ctx, "asr", "Waiting for the GPU"):
            raw, model_name, asr_warnings = _transcribe(
                info, track, rounds, map_name, agents, options, cache, ctx
            )
            gc.collect()
            warnings += asr_warnings
            segments = asr.apply_corrections(raw, Corrector(V.load(), map_name, agents))
            wav = cache / f"audio{track}.wav"
            segments, speaker_warning, diarization = diarize.label(segments, wav=wav, ctx=ctx)
        if speaker_warning:
            warnings.append(speaker_warning)
        ctx.progress("asr", 1.0, f"Transcribed {len(segments)} lines")
        transcript = Transcript(
            asrModel=model_name,
            vocabVersion=V.load().version,
            audioTrack=track,
            separation="none",
            segments=segments,
            diarization=diarization,
        )
    elif "asr" in stages:
        warnings.append("No rounds were found, so comms weren't transcribed.")

    positions = None
    players: list[dict] = []
    if "minimap" in stages and rounds:
        positions, players, mini_warnings = minimap.run_stage(
            vod_path,
            info,
            rounds,
            map_name,
            cache,
            ctx,
            starting_side,
        )
        warnings += mini_warnings
    elif "minimap" in stages:
        warnings.append("No rounds were found, so positions were not read.")

    ctx.check_cancelled()
    analysis = Analysis(
        pipeline={
            "sidecarVersion": __version__,
            "models": {
                "asr": transcript.asrModel if transcript else None,
                "detector": positions["detector"] if positions else None,
            },
            "createdAt": dt.datetime.now(dt.UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        },
        vod={k: info[k] for k in ("path", "id", "durationMs", "fps", "width", "height", "audioTracks")},
        map=map_name,
        rounds=rounds,
        players=players,
        positions=positions,
        transcript=transcript,
        quality=Quality(roundsDetected=len(rounds), warnings=warnings),
    )
    path = export.write(analysis, cache)
    ctx.progress("export", 1.0, "Saved")
    comms_status = None
    if "comms" in stages and transcript is not None:
        doc = analysis.to_json()
        with comms.dir_lock(cache):
            doc["comms"] = comms.run(doc, cache, ctx)
            if doc["comms"]["status"] != "queued":
                comms.dequeue(cache)
            analysis = Analysis.model_validate(doc)
            path = export.write(analysis, cache)
        comms_status = doc["comms"]["status"]
    return {
        "path": str(path),
        "vodId": info["id"],
        "roundsDetected": len(rounds),
        "segments": len(transcript.segments) if transcript else 0,
        "comms": comms_status,
        "warnings": warnings,
    }
