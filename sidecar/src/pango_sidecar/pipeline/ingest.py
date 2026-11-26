"""Stage 1: probe the VOD and extract audio tracks with ffprobe/ffmpeg (subprocesses)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def probe(path: str) -> dict[str, Any]:
    from ..protocol import SidecarError

    p = Path(path)
    if not p.is_file():
        raise SidecarError("VOD_NOT_FOUND", f"{path} does not exist", "That video file couldn't be found.")
    if not ffmpeg_available():
        raise SidecarError("FFMPEG_MISSING", "ffmpeg/ffprobe not on PATH", "ffmpeg is missing. Install it and retry.")
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(p)],
        capture_output=True, text=True, check=True,
    )
    info = json.loads(out.stdout)
    video = next((s for s in info["streams"] if s.get("codec_type") == "video"), None)
    audio = [s for s in info["streams"] if s.get("codec_type") == "audio"]
    fps = None
    if video and video.get("avg_frame_rate", "0/0") != "0/0":
        num, den = video["avg_frame_rate"].split("/")
        fps = float(num) / float(den)
    return {
        "path": str(p),
        "durationMs": int(float(info["format"].get("duration", 0)) * 1000),
        "width": video.get("width") if video else None,
        "height": video.get("height") if video else None,
        "fps": fps,
        "audioTracks": [
            {"index": i, "codec": s.get("codec_name"), "channels": s.get("channels"),
             "label": (s.get("tags") or {}).get("title")}
            for i, s in enumerate(audio)
        ],
    }


def extract_audio(vod: str, track: int, out_wav: str) -> str:
    """16 kHz mono PCM WAV for ASR."""
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", vod, "-map", f"0:a:{track}", "-ac", "1", "-ar", "16000",
         "-c:a", "pcm_s16le", out_wav],
        check=True,
    )
    return out_wav
