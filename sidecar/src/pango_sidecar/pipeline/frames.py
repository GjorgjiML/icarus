"""Cropped frames from a VOD through an ffmpeg pipe, as raw RGB, each labelled with its presentation time.

`select` keeps the first decoded frame in every 1/fps slot and `-fps_mode passthrough` stops ffmpeg from padding
to a constant rate, so a video that starts after its audio, or has a hole, yields no invented frames. `showinfo`
prints each kept frame's presentation time on stderr; a reader thread pairs those times with the frames on stdout.

Software decode by default: on the reference PC it reads a 720p60 VOD's top bar at 2 fps about 40x faster than
realtime, and hardware decode is slower here because every frame has to come back to system memory.
`PANGO_HWACCEL` (cuda, d3d11va, ...) switches it on for measurement.
"""

from __future__ import annotations

import collections
import functools
import os
import queue
import re
import subprocess
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import IO, TYPE_CHECKING

import numpy as np

from .hud_layout import Rect
from .ingest import ffmpeg_bin

if TYPE_CHECKING:
    from ..protocol import Context

HWACCEL_ENV = "PANGO_HWACCEL"
_PTS = re.compile(r"\bn:\s*(\d+)\s+pts:\s*\S+\s+pts_time:\s*(\S+)")
_PTS_WAIT_S = 5.0


@dataclass
class DecodeReport:
    """Filled in by `iter_crops` as it reads: how far the video decoded and what ffmpeg complained about."""

    frames: int = 0
    last_ms: int | None = None
    errors: int = 0
    tail: list[str] = field(default_factory=list)
    untimed: int = 0


def select_filter(fps: float) -> str:
    return f"select='isnan(prev_selected_t)+gt(floor(t*{fps}),floor(prev_selected_t*{fps}))'"


def _seconds(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if np.isfinite(value) else None


def _read_log(stream: IO[bytes], times: queue.Queue[tuple[int, float | None] | None], report: DecodeReport) -> None:
    tail: collections.deque[str] = collections.deque(maxlen=20)
    for raw in stream:
        line = raw.decode(errors="replace").rstrip()
        match = _PTS.search(line)
        if match and "showinfo" in line:
            times.put((int(match.group(1)), _seconds(match.group(2))))
            continue
        if "[error]" in line or "[fatal]" in line:
            report.errors += 1
            tail.append(line)
        elif "[warning]" in line:
            tail.append(line)
    report.tail = list(tail)
    times.put(None)


@functools.lru_cache(maxsize=64)
def _container(vod: str, mtime_ns: int) -> str:
    out = subprocess.run(
        [ffmpeg_bin("ffprobe"), "-v", "error", "-show_entries", "format=format_name", "-of", "csv=p=0", vod],
        check=False, capture_output=True, text=True, stdin=subprocess.DEVNULL,
    )
    return out.stdout.strip()


def seek_preroll_s(vod: str) -> float:
    """How far before a seek target to start decoding. Containers without a seek index can land on a frame that
    needs an earlier one; decoding from there gives a damaged picture until the next keyframe."""
    try:
        name = _container(vod, os.stat(vod).st_mtime_ns)
    except OSError:
        return 0.0
    return SEEK_PREROLL_S if set(name.split(",")) & UNINDEXED_CONTAINERS else 0.0


UNINDEXED_CONTAINERS = {"mpegts", "mpeg", "flv", "h264", "hevc", "mpegvideo"}
SEEK_PREROLL_S = 2.0


def iter_crops(vod: str, rect: Rect, fps: float, ctx: Context | None = None,
               start_s: float = 0.0, duration_s: float | None = None,
               report: DecodeReport | None = None) -> Iterator[tuple[int, np.ndarray]]:
    """Yields (vodMs, HxWx3 uint8 RGB): at most one frame per 1/fps slot, at the frame's own time."""
    report = report if report is not None else DecodeReport()
    args = [ffmpeg_bin("ffmpeg"), "-hide_banner", "-nostats", "-loglevel", "level+info", "-nostdin"]
    hwaccel = os.environ.get(HWACCEL_ENV)
    if hwaccel:
        args += ["-hwaccel", hwaccel]
    preroll = min(start_s, round(seek_preroll_s(vod) * fps) / fps) if start_s > 0 else 0.0
    seek_s = start_s - preroll
    first_ms = round(start_s * 1000)
    if seek_s > 0:
        args += ["-ss", f"{seek_s:.3f}"]
    if duration_s is not None:
        args += ["-t", f"{duration_s + preroll:.3f}"]
    args += ["-i", vod, "-an", "-sn", "-dn",
             "-vf", f"{select_filter(fps)},crop={rect.w}:{rect.h}:{rect.x}:{rect.y},showinfo=checksum=0",
             "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    frame_bytes = rect.w * rect.h * 3
    proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            bufsize=frame_bytes * 8)
    assert proc.stdout is not None and proc.stderr is not None
    times: queue.Queue[tuple[int, float | None] | None] = queue.Queue()
    log_thread = threading.Thread(target=_read_log, args=(proc.stderr, times, report), daemon=True)
    log_thread.start()
    log_open = True
    ahead: tuple[int, float | None] | None = None
    k = 0
    try:
        while True:
            if ctx is not None:
                ctx.check_cancelled()
            buf = proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            pts = None
            while True:
                if ahead is None and log_open:
                    try:
                        ahead = times.get(timeout=_PTS_WAIT_S)
                    except queue.Empty:
                        break
                    log_open = ahead is not None
                if ahead is None or ahead[0] > k:
                    break
                n, seconds = ahead
                ahead = None
                if n == k:
                    pts = seconds
                    break
            if pts is None:
                report.untimed += 1
                pts = k / fps
            ms = round((seek_s + pts) * 1000)
            if ms < first_ms - 5:
                k += 1
                continue
            report.frames += 1
            report.last_ms = ms
            yield ms, np.frombuffer(buf, np.uint8).reshape(rect.h, rect.w, 3)
            k += 1
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        log_thread.join(timeout=5)
    if proc.returncode != 0 and k == 0:
        from ..protocol import SidecarError

        raise SidecarError("FFMPEG_FAILED", "\n".join(report.tail)[-500:], "ffmpeg couldn't decode this video.")


BAR_LEVEL = 32
BAR_MIN_PX = 4


def content_rect(vod: str, width: int, height: int, duration_ms: int, samples: int = 9) -> Rect | None:
    """The game picture inside black bars, or None when it fills the frame.

    Takes the brightest value each pixel reaches over frames spread through the VOD, so a dark scene cannot pass
    for a bar. A row or column belongs to the picture when more than 2% of it rises above `BAR_LEVEL`.
    """
    peak = np.zeros((height, width), np.uint8)
    full = Rect(0, 0, width, height)
    span = max(duration_ms, 1) / 1000
    for i in range(samples):
        t = span * (i + 1) / (samples + 1)
        for _, rgb in iter_crops(vod, full, 10.0, start_s=t, duration_s=0.2):
            np.maximum(peak, rgb.max(axis=2), out=peak)
            break
    bright = peak > BAR_LEVEL
    rows = np.flatnonzero(bright.mean(axis=1) > 0.02)
    cols = np.flatnonzero(bright.mean(axis=0) > 0.02)
    if rows.size == 0 or cols.size == 0:
        return None
    x0, x1, y0, y1 = int(cols[0]), int(cols[-1]) + 1, int(rows[0]), int(rows[-1]) + 1
    if max(x0, y0, width - x1, height - y1) < BAR_MIN_PX:
        return None
    if (x1 - x0) * (y1 - y0) < width * height / 3:
        return None
    return Rect(x0, y0, x1 - x0, y1 - y0)


def white(rgb: np.ndarray) -> np.ndarray:
    """Per-pixel min over R, G, B: HUD text is white, so it stays bright while coloured backgrounds drop."""
    return rgb.min(axis=2)
