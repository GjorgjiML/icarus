# Icarus Pango addition — Apache-2.0
"""A 720p H.264 copy of a VOD for smooth playback. Analysis always reads the original.

The copy lives in the VOD's analysis dir as `proxy.mp4`, so it is cache like the rest and is rebuilt when missing.
Encoders are tried in order: NVENC, Media Foundation, then OpenH264. All three are in the LGPL ffmpeg build.
Timestamps pass through untouched, so a time in the copy is the same time in the original.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..protocol import SidecarError
from . import ingest

if TYPE_CHECKING:
    from ..protocol import Context

ENCODERS: tuple[tuple[str, list[str]], ...] = (
    ("h264_nvenc", ["-preset", "p4", "-rc", "vbr", "-cq", "23", "-b:v", "0"]),
    ("h264_mf", ["-b:v", "6M"]),
    ("libopenh264", ["-b:v", "6M"]),
)
SMOOTH_CODECS = {"h264", "hevc", "vp9", "av1"}
SEEK_POOR_CONTAINERS = ("mpegts", "avi", "flv", "asf")
MAX_DIRECT_HEIGHT = 1440
PROXY_NAME = "proxy.mp4"


def recommended(info: dict[str, Any]) -> str | None:
    """Why a playback copy would help, or None when the original should play smoothly."""
    codec = info.get("videoCodec")
    if codec and codec not in SMOOTH_CODECS:
        return f"{codec} video is decoded on the CPU"
    container = info.get("container") or ""
    if any(name in container.split(",") for name in SEEK_POOR_CONTAINERS):
        return "this container seeks slowly"
    if (info.get("height") or 0) > MAX_DIRECT_HEIGHT:
        return f"{info['height']}p is heavy to play"
    return None


def proxy_path(vid: str, root: Path | None = None) -> Path:
    return ingest.cache_dir(vid, root) / PROXY_NAME


def _args(src: str, out: Path, encoder: str, extra: list[str]) -> list[str]:
    return [
        "-i", src, "-map", "0:v:0", "-map", "0:a?", "-sn", "-dn",
        "-vf", "scale=-2:'trunc(min(720,ih)/2)*2'", "-pix_fmt", "yuv420p",
        "-c:v", encoder, *extra, "-c:a", "aac", "-b:a", "160k",
        "-fps_mode", "passthrough", "-movflags", "+faststart", "-f", "mp4",
        "-progress", "pipe:1", "-nostats", str(out),
    ]


def _encode(src: str, out: Path, encoder: str, extra: list[str], duration_ms: int, ctx: Context | None) -> str:
    """Runs one encoder. Returns "" on success, otherwise ffmpeg's last words."""
    proc = subprocess.Popen(
        [ingest.ffmpeg_bin("ffmpeg"), "-hide_banner", "-v", "error", "-y", *_args(src, out, encoder, extra)],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    assert proc.stdout is not None and proc.stderr is not None
    try:
        for line in proc.stdout:
            if ctx is not None and ctx.cancelled:
                proc.kill()
                proc.wait()
                ctx.check_cancelled()
            if line.startswith("out_time_us=") and ctx is not None and duration_ms > 0:
                value = line.split("=", 1)[1].strip()
                if value.isdigit():
                    pct = int(value) / 1000 / duration_ms
                    ctx.progress("proxy", pct, f"Making a smooth playback copy ({encoder})")
        err = proc.stderr.read()
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
    return "" if proc.returncode == 0 else (err.strip()[-400:] or f"exit {proc.returncode}")


def make(params: dict[str, Any], ctx: Context | None = None) -> dict[str, Any]:
    """params: {path, cacheDir?}. Returns {path, encoder, seconds, reused}."""
    info = ingest.probe(params["path"])
    root = Path(params["cacheDir"]) if params.get("cacheDir") else None
    out = proxy_path(info["id"], root)
    if out.is_file() and out.stat().st_size > 0:
        return {"path": str(out), "encoder": None, "seconds": 0.0, "reused": True}
    partial = out.with_suffix(".partial.mp4")
    failures = []
    started = time.perf_counter()
    for encoder, extra in ENCODERS:
        err = _encode(info["path"], partial, encoder, extra, info["durationMs"], ctx)
        if not err:
            partial.replace(out)
            if ctx is not None:
                ctx.progress("proxy", 1.0, "Playback copy ready")
            return {"path": str(out), "encoder": encoder, "seconds": round(time.perf_counter() - started, 1),
                    "reused": False}
        failures.append(f"{encoder}: {err}")
        partial.unlink(missing_ok=True)
    raise SidecarError("PROXY_FAILED", " | ".join(failures)[-800:],
                       "A playback copy couldn't be made. The original video still plays.")
