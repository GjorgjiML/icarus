# Icarus Pango addition — Apache-2.0
"""The `analyze` request: ingest -> rounds -> asr -> vocab correction -> analysis.json, streaming as it goes.

params: {vodPath, map, audioTrack?, startingSide?: "attack"|"defense", agents?: [..],
         options?: {asrPreset: "accurate"|"fast"|"cpu", stages: ["rounds", "asr"], allowDownload: bool},
         cacheDir?: <analyses root override>}

Events: progress (per stage), {"event": "round", "round": {...}} once rounds are known, and
{"event": "segments", "round": i, "segments": [...]} after each round is transcribed. Every stage caches its
output in the VOD's analysis dir, so a rerun with the same inputs (or after a cancel) picks up where it stopped.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import __version__
from ..protocol import SidecarError
from . import asr, diarize, export, ingest, minimap
from . import rounds as R
from . import vocab as V
from .digits import templates_version
from .hud_layout import layout_for
from .models import Analysis, Quality, Transcript
from .vocab_correct import Corrector

if TYPE_CHECKING:
    from ..protocol import Context

STAGES = ("rounds", "minimap", "asr")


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
    best, best_ratio = 0, -1.0
    for t in tracks:
        ctx.progress("audio", t["index"] / len(tracks), f"Listening for voices on track {t['index'] + 1}")
        wav = _audio(info, t["index"], cache, ctx)
        ratio = ingest.speech_ratio(ingest.read_wav(wav)) or 0.0
        if ratio > best_ratio:
            best, best_ratio = t["index"], ratio
    return best, [f"Picked audio track {best + 1}: it has the most speech ({best_ratio:.0%})."]


def _audio(info: dict, track: int, cache: Path, ctx: Context) -> Path:
    wav = cache / f"audio{track}.wav"
    stages = ingest.StageCache(cache)
    params = {"vod": info["id"], "track": track, "rate": ingest.SAMPLE_RATE}
    if not (wav.is_file() and stages.done(f"audio{track}", params)):
        ingest.extract_audio(info["path"], track, wav, ctx)
        stages.mark(f"audio{track}", params)
    return wav


def _observations(info: dict, cache: Path, ctx: Context) -> list[R.Obs]:
    layout = layout_for(info["width"], info["height"])
    params = {
        "vod": info["id"],
        "fps": R.FPS,
        "templates": templates_version(info["height"]),
        "topBar": [layout.top_bar.x, layout.top_bar.y, layout.top_bar.w, layout.top_bar.h],
    }
    path = cache / "rounds_obs.json"
    stages = ingest.StageCache(cache)
    if path.is_file() and stages.done("rounds_obs", params):
        return R.obs_from_rows(json.loads(path.read_text(encoding="utf-8")))
    duration = info["durationMs"]

    def on_progress(frac: float, obs: list[R.Obs]) -> None:
        ctx.progress("rounds", frac, f"Reading the scoreboard ({_mmss(obs[-1].t)} of {_mmss(duration)})")

    obs = R.scan(info["path"], layout, duration, ctx, on_progress)
    path.write_text(json.dumps(R.obs_to_rows(obs)), encoding="utf-8")
    stages.mark("rounds_obs", params)
    return obs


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
    ctx.progress("ingest", 1.0, "Video read")
    warnings: list[str] = []

    rounds: list[dict] = []
    if "rounds" in stages:
        obs = _observations(info, cache, ctx)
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
        raw, model_name, asr_warnings = _transcribe(
            info, track, rounds, map_name, agents, options, cache, ctx
        )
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
    return {
        "path": str(path),
        "vodId": info["id"],
        "roundsDetected": len(rounds),
        "segments": len(transcript.segments) if transcript else 0,
        "warnings": warnings,
    }
