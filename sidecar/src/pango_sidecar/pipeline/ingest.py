"""Stage 1: probe the VOD, give it a stable id, keep its cache dir, and extract audio tracks.

ffmpeg/ffprobe run as subprocesses with argument lists. `PANGO_FFMPEG_DIR` points at a folder holding them
(packaged builds); otherwise they come from PATH.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import wave
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING:
    from ..protocol import Context

FFMPEG_DIR_ENV = "PANGO_FFMPEG_DIR"
ANALYSES_DIR_ENV = "PANGO_ANALYSES_DIR"
VOD_ID_CHUNK = 16 * 1024 * 1024
SAMPLE_RATE = 16000


def ffmpeg_bin(name: str) -> str:
    """`PANGO_FFMPEG_DIR`, then the LGPL build the asset manager installed, then PATH."""
    exe = name + (".exe" if os.name == "nt" else "")
    for folder in (os.environ.get(FFMPEG_DIR_ENV), _managed_ffmpeg_dir()):
        if folder and (Path(folder) / exe).is_file():
            return str(Path(folder) / exe)
    return shutil.which(name) or name


def _managed_ffmpeg_dir() -> str | None:
    from .. import settings

    folder = settings.storage_root() / "tools" / "ffmpeg"
    return str(folder) if (folder / ".verified").is_file() else None


def ffmpeg_available() -> bool:
    return all(shutil.which(ffmpeg_bin(n)) is not None for n in ("ffmpeg", "ffprobe"))


def vod_id(path: str | os.PathLike[str]) -> str:
    """sha256 over the size line plus the first and last 16 MiB (the whole file once when smaller than 32 MiB).

    lib/pango/model/vod_id.dart computes the same id; tests on both sides share one vector.
    """
    size = os.path.getsize(path)
    digest = hashlib.sha256(f"{size}\n".encode())
    with open(path, "rb") as f:
        if size <= 2 * VOD_ID_CHUNK:
            digest.update(f.read())
        else:
            digest.update(f.read(VOD_ID_CHUNK))
            f.seek(size - VOD_ID_CHUNK)
            digest.update(f.read(VOD_ID_CHUNK))
    return "sha256:" + digest.hexdigest()


def analyses_root() -> Path:
    override = os.environ.get(ANALYSES_DIR_ENV)
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "IcarusPango" / "analyses"


def cache_dir(vid: str, root: Path | None = None) -> Path:
    d = (root or analyses_root()) / vid.removeprefix("sha256:")
    d.mkdir(parents=True, exist_ok=True)
    return d


class StageCache:
    """Per-stage `stage.<name>.done` markers holding a hash of the stage's inputs, so a rerun with the same
    inputs skips the stage and a changed input redoes it."""

    def __init__(self, directory: Path):
        self.dir = directory

    @staticmethod
    def _hash(params: dict[str, Any]) -> str:
        return hashlib.sha256(json.dumps(params, sort_keys=True, default=str).encode()).hexdigest()

    def _marker(self, stage: str) -> Path:
        return self.dir / f"stage.{stage}.done"

    def done(self, stage: str, params: dict[str, Any]) -> bool:
        m = self._marker(stage)
        return m.is_file() and m.read_text(encoding="utf-8").strip() == self._hash(params)

    def mark(self, stage: str, params: dict[str, Any]) -> None:
        self._marker(stage).write_text(self._hash(params), encoding="utf-8")

    def clear(self, stage: str) -> None:
        self._marker(stage).unlink(missing_ok=True)


def probe(path: str) -> dict[str, Any]:
    from ..protocol import SidecarError

    p = Path(path)
    if not p.is_file():
        raise SidecarError("VOD_NOT_FOUND", f"{path} does not exist", "That video file couldn't be found.")
    if not ffmpeg_available():
        raise SidecarError("FFMPEG_MISSING", "ffmpeg/ffprobe not found", "ffmpeg is missing. Install it and retry.")
    out = subprocess.run(
        [ffmpeg_bin("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(p)],
        check=False, capture_output=True, text=True, stdin=subprocess.DEVNULL,
    )
    if out.returncode != 0:
        if "moov atom not found" in out.stderr and _starts_like_mp4(p):
            raise SidecarError(
                "VOD_TRUNCATED", out.stderr.strip()[-500:],
                "This MP4 was cut off before it was finished, so it has no index and can't be read. That happens "
                "when a recording crashes. Recording to MKV keeps a crashed recording readable.",
            )
        raise SidecarError("VOD_UNREADABLE", out.stderr.strip()[-500:], "This file couldn't be read as a video.")
    info = json.loads(out.stdout)
    video = next((s for s in info["streams"] if s.get("codec_type") == "video"), None)
    if video is None:
        raise SidecarError("VOD_UNREADABLE", "no video stream", "This file has no video in it.")
    audio = [s for s in info["streams"] if s.get("codec_type") == "audio"]
    fps = None
    if video.get("avg_frame_rate", "0/0") != "0/0":
        num, den = video["avg_frame_rate"].split("/")
        fps = float(num) / float(den) if float(den) else None
    duration_s = float(info["format"].get("duration") or 0) or _last_packet_s(p)
    return {
        "path": str(p),
        "id": vod_id(p),
        "durationMs": int(duration_s * 1000),
        "container": info["format"].get("format_name"),
        "width": video.get("width"),
        "height": video.get("height"),
        "fps": fps,
        "videoCodec": video.get("codec_name"),
        "audioTracks": [
            {"index": i, "codec": s.get("codec_name"), "channels": s.get("channels"),
             "label": (s.get("tags") or {}).get("title")}
            for i, s in enumerate(audio)
        ],
    }


def _starts_like_mp4(path: Path) -> bool:
    with open(path, "rb") as f:
        return f.read(12)[4:8] == b"ftyp"


def _last_packet_s(path: Path) -> float:
    """End of the last video packet, for files whose header has no duration (a recording that never finished)."""
    out = subprocess.run(
        [ffmpeg_bin("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
         "-of", "csv=p=0", str(path)],
        check=False, capture_output=True, text=True, stdin=subprocess.DEVNULL,
    )
    times = [float(t) for t in out.stdout.split() if t.replace(".", "", 1).isdigit()]
    return max(times, default=0.0)


def run_ffmpeg(args: list[str], ctx: Context | None = None) -> None:
    """Runs ffmpeg to completion, killing it as soon as the request is cancelled."""
    from ..protocol import SidecarError

    proc = subprocess.Popen([ffmpeg_bin("ffmpeg"), "-v", "error", "-y", *args],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        while True:
            try:
                _, err = proc.communicate(timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                if ctx is not None and ctx.cancelled:
                    proc.kill()
                    proc.wait()
                    ctx.check_cancelled()
    finally:
        if proc.poll() is None:
            proc.kill()
    if proc.returncode != 0:
        raise SidecarError("FFMPEG_FAILED", err.decode(errors="replace").strip()[-500:],
                           "ffmpeg couldn't read part of this video.")


def extract_audio(vod: str, track: int, out_wav: Path, ctx: Context | None = None) -> Path:
    """16 kHz mono PCM WAV for ASR. Written beside its final name first so a cancelled run leaves no half file."""
    partial = out_wav.with_suffix(".partial.wav")
    run_ffmpeg(["-i", vod, "-map", f"0:a:{track}", "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le",
                str(partial)], ctx)
    partial.replace(out_wav)
    return out_wav


def read_wav(path: Path) -> np.ndarray:
    """float32 mono samples in [-1, 1] from a 16-bit WAV written by extract_audio."""
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise ValueError(f"{path} is not 16-bit mono")
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def speech_ratio(samples: np.ndarray) -> float | None:
    """Share of the track Silero VAD (bundled with faster-whisper) calls speech; None without faster-whisper."""
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
    except ImportError:
        return None
    if samples.size == 0:
        return 0.0
    spans = get_speech_timestamps(samples, VadOptions())
    return sum(s["end"] - s["start"] for s in spans) / samples.size
