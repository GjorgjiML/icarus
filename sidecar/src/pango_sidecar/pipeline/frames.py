"""Cropped frames from a VOD through an ffmpeg pipe (`-vf fps=N,crop=...` as raw RGB).

Software decode on purpose: on the reference PC it reads a 720p60 VOD's top bar at 2 fps about 40x faster than
realtime, and hardware decode is slower here because every frame has to come back to system memory.
"""

from __future__ import annotations

import subprocess
import tempfile
from collections.abc import Iterator
from typing import TYPE_CHECKING

import numpy as np

from .hud_layout import Rect
from .ingest import ffmpeg_bin

if TYPE_CHECKING:
    from ..protocol import Context


def iter_crops(vod: str, rect: Rect, fps: float, ctx: Context | None = None,
               start_s: float = 0.0, duration_s: float | None = None) -> Iterator[tuple[int, np.ndarray]]:
    """Yields (vodMs, HxWx3 uint8 RGB) for frame k at start + k/fps."""
    args = [ffmpeg_bin("ffmpeg"), "-v", "error", "-nostdin"]
    if start_s:
        args += ["-ss", f"{start_s:.3f}"]
    if duration_s is not None:
        args += ["-t", f"{duration_s:.3f}"]
    args += ["-i", vod, "-an", "-vf", f"fps={fps},crop={rect.w}:{rect.h}:{rect.x}:{rect.y}",
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    frame_bytes = rect.w * rect.h * 3
    with tempfile.TemporaryFile() as errlog:
        proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errlog,
                                bufsize=frame_bytes * 8)
        assert proc.stdout is not None
        k = 0
        try:
            while True:
                if ctx is not None:
                    ctx.check_cancelled()
                buf = proc.stdout.read(frame_bytes)
                if len(buf) < frame_bytes:
                    break
                yield round((start_s + k / fps) * 1000), np.frombuffer(buf, np.uint8).reshape(rect.h, rect.w, 3)
                k += 1
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
        if proc.returncode != 0 and k == 0:
            from ..protocol import SidecarError

            errlog.seek(0)
            err = errlog.read().decode(errors="replace").strip()
            raise SidecarError("FFMPEG_FAILED", err[-500:], "ffmpeg couldn't decode this video.")


def white(rgb: np.ndarray) -> np.ndarray:
    """Per-pixel min over R, G, B: HUD text is white, so it stays bright while coloured backgrounds drop."""
    return rgb.min(axis=2)
