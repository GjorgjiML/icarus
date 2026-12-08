# Icarus Pango addition — Apache-2.0
"""Stage 6: comms transcription with faster-whisper.

Presets: `accurate` = large-v3 fp16 on CUDA, `fast` = large-v3-turbo fp16 on CUDA, `cpu` = small int8 (used
automatically, with a warning, when no CUDA GPU is usable). Settings: language "en", Silero VAD, no conditioning
on previous text (anti-hallucination), word timestamps, and an initial prompt + hotwords from the vocab for the map.

Each round is transcribed as its own window so results stream to the UI round by round. A round owns the audio
from its buy start to the next round's buy start (so post-round talk stays with the round that just ended); the
window is padded by 2 s each side and segments are kept by the round whose span holds their midpoint.

Models are downloaded only when the user agrees (`allowDownload`), from a pinned Hugging Face commit, with the
weights checked against a pinned SHA-256. Loading never touches the network.
"""

from __future__ import annotations

import hashlib
import math
import os
import sys
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from .. import settings
from ..protocol import SidecarError
from . import vocab as V
from .ingest import SAMPLE_RATE, analyses_root
from .vocab_correct import Corrector

if TYPE_CHECKING:
    from ..protocol import Context

# faster-whisper imports huggingface_hub; models load from local folders only, so keep the hub offline and quiet.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

PAD_MS = 2000
POST_ROUND_MS = 7000
NO_SPEECH_DROP = 0.6  # with avg_logprob below LOGPROB_DROP: Whisper's own "this was silence" signal
LOGPROB_DROP = -1.0
# Phrases Whisper invents over noise. Kept only when it is confident (people do say "thank you").
STOCK_PHRASES = {"thank you", "thanks for watching", "thank you for watching", "bye", "you", "subtitles by",
                 "please subscribe"}
STOCK_MIN_CONFIDENCE = 0.75
REPEAT_MS = 1000  # the same text again within this gap is one utterance decoded twice
MODELS_DIR_ENV = "PANGO_MODELS_DIR"


@dataclass(frozen=True)
class ModelFile:
    name: str
    size: int
    sha256: str | None = None  # weights are hash-checked; the small text files are pinned by the commit


@dataclass(frozen=True)
class ModelSpec:
    name: str
    repo: str
    revision: str
    files: tuple[ModelFile, ...]
    licence: str = "MIT"

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files)


MODELS = {
    "large-v3": ModelSpec("large-v3", "Systran/faster-whisper-large-v3", "edaa852ec7e145841d8ffdb056a99866b5f0a478", (
        ModelFile("config.json", 2394), ModelFile("preprocessor_config.json", 340),
        ModelFile("tokenizer.json", 2480617), ModelFile("vocabulary.json", 1068114),
        ModelFile("model.bin", 3087284237, "69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1"),
    )),
    "large-v3-turbo": ModelSpec(
        "large-v3-turbo", "mobiuslabsgmbh/faster-whisper-large-v3-turbo", "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf", (
            ModelFile("config.json", 2263), ModelFile("preprocessor_config.json", 340),
            ModelFile("tokenizer.json", 2710337), ModelFile("vocabulary.json", 1068114),
            ModelFile("model.bin", 1617884929, "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da"),
        )),
    "small": ModelSpec("small", "Systran/faster-whisper-small", "536b0662742c02347bc0e980a01041f333bce120", (
        ModelFile("config.json", 2370), ModelFile("tokenizer.json", 2203239), ModelFile("vocabulary.txt", 459861),
        ModelFile("model.bin", 483546902, "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671"),
    )),
}


@dataclass(frozen=True)
class Preset:
    model: str
    device: str
    compute_type: str
    beam_size: int = 5


PRESETS = {
    "accurate": Preset("large-v3", "cuda", "float16"),
    "fast": Preset("large-v3-turbo", "cuda", "float16"),
    "cpu": Preset("small", "cpu", "int8"),
}


def models_root() -> Path:
    """`PANGO_MODELS_DIR`, else the storage folder chosen in settings, else beside the analyses."""
    env = os.environ.get(MODELS_DIR_ENV)
    if env:
        return Path(env)
    chosen = settings.load().get("storageDir")
    return Path(chosen) / "models" if chosen else analyses_root().parent / "models"


def model_dir(spec: ModelSpec, root: Path | None = None) -> Path:
    return (root or models_root()) / f"faster-whisper-{spec.name}"


def model_present(spec: ModelSpec, root: Path | None = None) -> bool:
    d = model_dir(spec, root)
    return (d / ".verified").is_file() and all((d / f.name).is_file() and (d / f.name).stat().st_size == f.size
                                                for f in spec.files)


def preset_for(name: str) -> Preset:
    if name not in PRESETS:
        raise SidecarError("BAD_PARAMS", f"unknown asr preset {name!r}", "Pick accurate, fast or cpu for comms.")
    return PRESETS[name]


def model_status(preset: str) -> dict[str, Any]:
    p = preset_for(preset)
    spec = MODELS[p.model]
    return {"preset": preset, "model": spec.name, "present": model_present(spec), "bytes": spec.size,
            "licence": spec.licence, "cuda": cuda_available()}


def download_model(spec: ModelSpec, ctx: Context | None = None, root: Path | None = None,
                   base_url: str = "https://huggingface.co") -> Path:
    """Fetch the pinned files, checking sizes and the weights' SHA-256. A failed check deletes the file."""
    d = model_dir(spec, root)
    d.mkdir(parents=True, exist_ok=True)
    (d / ".verified").unlink(missing_ok=True)
    done = 0
    for f in spec.files:
        target = d / f.name
        if target.is_file() and target.stat().st_size == f.size and f.sha256 is None:
            done += f.size
            continue
        part = target.with_suffix(target.suffix + ".partial")
        url = f"{base_url}/{spec.repo}/resolve/{spec.revision}/{f.name}"
        digest = hashlib.sha256()
        try:
            with urllib.request.urlopen(url, timeout=60) as r, open(part, "wb") as out:
                last = 0.0
                while chunk := r.read(1 << 20):
                    if ctx is not None:
                        ctx.check_cancelled()
                    out.write(chunk)
                    digest.update(chunk)
                    done += len(chunk)
                    if ctx is not None and time.monotonic() - last > 0.5:
                        last = time.monotonic()
                        ctx.progress("model", done / spec.size, f"Downloading the {spec.name} speech model")
        except SidecarError:
            part.unlink(missing_ok=True)
            raise
        except OSError as exc:
            part.unlink(missing_ok=True)
            raise SidecarError("MODEL_DOWNLOAD_FAILED", f"{url}: {exc}",
                               "The speech model couldn't be downloaded. Check the connection and retry.") from exc
        if part.stat().st_size != f.size or (f.sha256 and digest.hexdigest() != f.sha256):
            part.unlink(missing_ok=True)
            raise SidecarError("MODEL_CHECK_FAILED", f"{f.name}: size or SHA-256 mismatch",
                               "The downloaded speech model didn't match its checksum, so it was deleted.")
        part.replace(target)
    (d / ".verified").write_text(spec.revision, encoding="utf-8")
    return d


def register_cuda_dlls() -> list[str]:
    """Make cuBLAS/cuDNN from the nvidia-* wheels loadable on Windows (CTranslate2 loads them by name)."""
    if sys.platform != "win32":
        return []
    added = []
    for base in map(Path, sys.path):
        nvidia = base / "nvidia"
        if not nvidia.is_dir():
            continue
        for bin_dir in sorted(nvidia.glob("*/bin")):
            os.add_dll_directory(str(bin_dir))
            added.append(str(bin_dir))
    if added:
        os.environ["PATH"] = os.pathsep.join([*added, os.environ.get("PATH", "")])
    return added


def cuda_available() -> bool:
    try:
        import ctranslate2
    except ImportError:
        return False
    try:
        return ctranslate2.get_cuda_device_count() > 0
    except RuntimeError:
        return False


def load_model(preset_name: str, ctx: Context | None = None, allow_download: bool = False,
               root: Path | None = None) -> tuple[Any, Preset, list[str]]:
    """The WhisperModel for a preset, falling back to the CPU preset without CUDA. Returns (model, preset, warnings)."""
    warnings: list[str] = []
    preset = preset_for(preset_name)
    if preset.device == "cuda":
        register_cuda_dlls()
        if not cuda_available():
            from ..assets import hardware

            card = hardware.gpu()
            if card is not None and card.kind != "nvidia":
                warnings.append(
                    f"{card.name} can't run the speech model, so comms were transcribed on the processor "
                    "with the small model.")
            else:
                warnings.append(
                    "No NVIDIA GPU was usable, so comms were transcribed on the processor with the small model.")
            preset = PRESETS["cpu"]
    spec = MODELS[preset.model]
    if not model_present(spec, root):
        if not allow_download:
            raise SidecarError("MODEL_MISSING", f"{spec.name} is not downloaded",
                               f"The {spec.name} speech model ({spec.size / 1e9:.1f} GB) needs a one-time download.")
        download_model(spec, ctx, root)
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise SidecarError("ASR_MISSING", "faster-whisper is not installed",
                           "Transcription isn't installed. Run uv sync --extra asr in the sidecar folder.") from exc
    threads = os.cpu_count() or 4
    model = WhisperModel(str(model_dir(spec, root)), device=preset.device, compute_type=preset.compute_type,
                         cpu_threads=threads if preset.device == "cpu" else 0)
    return model, preset, warnings


@dataclass(frozen=True)
class Window:
    round: int
    own_start: int
    own_end: int
    start: int
    end: int


def windows_for(rounds: list[dict], duration_ms: int, pad_ms: int = PAD_MS) -> list[Window]:
    out = []
    for i, r in enumerate(rounds):
        own_start = r["vodStartMs"] if i else max(0, r["vodStartMs"] - pad_ms)
        own_end = rounds[i + 1]["vodStartMs"] if i + 1 < len(rounds) else min(duration_ms, r["vodEndMs"] +
                                                                                 POST_ROUND_MS)
        out.append(Window(r["index"], own_start, own_end, max(0, own_start - pad_ms), min(duration_ms, own_end + pad_ms)))
    return out


def _confidence(words: list[dict], avg_logprob: float) -> float:
    if words:
        return round(sum(w["p"] for w in words) / len(words), 3)
    return round(min(1.0, math.exp(avg_logprob)), 3)


def to_segment(seg: Any, offset_ms: int, round_index: int, k: int) -> dict | None:
    """One faster-whisper segment as an analysis.json transcript segment (before vocab correction)."""
    text = (seg.text or "").strip()
    if not text or (seg.no_speech_prob > NO_SPEECH_DROP and seg.avg_logprob < LOGPROB_DROP):
        return None
    words = [{"w": w.word.strip(), "s": offset_ms + round(w.start * 1000), "e": offset_ms + round(w.end * 1000),
              "p": round(float(w.probability), 3)} for w in (seg.words or []) if w.word.strip()]
    return {
        "id": f"r{round_index}s{k}", "round": round_index,
        "vodStartMs": offset_ms + round(seg.start * 1000), "vodEndMs": offset_ms + round(seg.end * 1000),
        "text": text, "rawText": text, "words": words, "corrections": [],
        "confidence": _confidence(words, seg.avg_logprob), "source": "asr",
    }


def _plain(text: str) -> str:
    return " ".join("".join(c for c in text.lower() if c.isalnum() or c.isspace()).split())


def keep_segment(s: dict, previous: dict | None) -> bool:
    """False for stock phrases Whisper hallucinates over noise and for a repeat of the previous segment."""
    plain = _plain(s["rawText"])
    if plain in STOCK_PHRASES and s["confidence"] < STOCK_MIN_CONFIDENCE:
        return False
    return not (previous is not None and _plain(previous["rawText"]) == plain
                and s["vodStartMs"] - previous["vodStartMs"] <= REPEAT_MS)


def apply_corrections(segments: list[dict], corrector: Corrector) -> list[dict]:
    out = []
    for s in segments:
        fixed = corrector.correct(s["rawText"])
        out.append({**s, "text": fixed.text, "corrections": [c.to_json() for c in fixed.corrections]})
    return out


def transcribe(model: Any, preset: Preset, samples: np.ndarray, windows: list[Window], prompt: str, hotwords: str,
               ctx: Context | None = None,
               on_round: Callable[[int, list[dict]], None] | None = None) -> list[dict]:
    """Raw segments for every window, in order. on_round(round_index, segments) fires after each window."""
    total = sum(w.end - w.start for w in windows) or 1
    done = 0
    out: list[dict] = []
    for w in windows:
        if ctx is not None:
            ctx.check_cancelled()
            ctx.progress("asr", done / total, f"Transcribing round {w.round + 1}")
        audio = samples[w.start * SAMPLE_RATE // 1000:w.end * SAMPLE_RATE // 1000]
        kept: list[dict] = []
        if audio.size:
            segs, _ = model.transcribe(
                audio, language="en", beam_size=preset.beam_size, vad_filter=True,
                condition_on_previous_text=False, word_timestamps=True, initial_prompt=prompt or None,
                hotwords=hotwords or None,
            )
            for seg in segs:
                if ctx is not None:
                    ctx.check_cancelled()
                s = to_segment(seg, w.start, w.round, len(kept))
                if s is not None and w.own_start <= (s["vodStartMs"] + s["vodEndMs"]) // 2 < w.own_end \
                        and keep_segment(s, kept[-1] if kept else None):
                    kept.append(s)
        out += kept
        done += w.end - w.start
        if on_round is not None:
            on_round(w.round, kept)
    return out


def prompt_for(map_name: str, agents: list[str] | None = None) -> tuple[str, str]:
    vocab = V.load()
    return V.build_prompt(vocab, map_name, agents), V.build_hotwords(vocab, map_name, agents)
