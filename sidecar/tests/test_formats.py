# Icarus Pango addition — Apache-2.0
"""Every accepted container gives the same probe facts and the same top-bar reads. The clips are built at test time
from a golden top-bar crop pasted into a 720p frame and are never committed."""

from __future__ import annotations

import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest

from pango_sidecar.pipeline import ingest
from pango_sidecar.pipeline.digits import DigitReader
from pango_sidecar.pipeline.frames import iter_crops, white
from pango_sidecar.pipeline.hud_layout import layout_for

NO_OVERRIDES = Path(__file__).parent / "fixtures" / "no_overrides.json"
FIXTURE = Path(__file__).parent / "fixtures" / "topbar" / "haven_2470.png"
EXPECTED = (8, 15, 94)

# (extension, encoder, extra args). Software encoders this repo's LGPL ffmpeg builds carry.
FORMATS = [
    ("mp4", "mpeg4", ["-q:v", "2"]),
    ("mkv", "mpeg4", ["-q:v", "2"]),
    ("mov", "mpeg4", ["-q:v", "2"]),
    ("avi", "mpeg4", ["-q:v", "2"]),
    ("m4v", "mpeg4", ["-q:v", "2"]),
    ("ts", "mpeg4", ["-q:v", "2"]),
    ("flv", "flv", ["-q:v", "2"]),
    ("webm", "libvpx-vp9", ["-crf", "12", "-b:v", "0", "-deadline", "realtime", "-cpu-used", "8"]),
]
# Hardware encoders: run only where the encoder works on this machine.
OPTIONAL = [
    ("mp4", "h264_nvenc", ["-cq", "18"]),
    ("mkv", "hevc_nvenc", ["-cq", "18"]),
    ("mp4", "h264_mf", ["-b:v", "8M"]),
]

needs_ffmpeg = pytest.mark.skipif(not ingest.ffmpeg_available(), reason="ffmpeg not installed")


@pytest.fixture(scope="module")
def frame_png(tmp_path_factory) -> Path:
    layout = layout_for(1280, 720, NO_OVERRIDES)
    top = layout.top_bar
    frame = np.zeros((720, 1280, 3), np.uint8)
    crop = cv2.imread(str(FIXTURE), cv2.IMREAD_GRAYSCALE)
    frame[top.y:top.y + top.h, top.x:top.x + top.w] = crop[..., None]
    out = tmp_path_factory.mktemp("formats") / "frame.png"
    cv2.imwrite(str(out), frame)
    return out


def _encode(png: Path, out: Path, encoder: str, extra: list[str]) -> bool:
    proc = subprocess.run(
        [ingest.ffmpeg_bin("ffmpeg"), "-v", "error", "-y", "-loop", "1", "-framerate", "30", "-i", str(png),
         "-t", "3", "-c:v", encoder, "-pix_fmt", "yuv420p", *extra, str(out)],
        capture_output=True, stdin=subprocess.DEVNULL, check=False,
    )
    return proc.returncode == 0 and out.is_file() and out.stat().st_size > 0


def _check(path: Path, codec: str) -> None:
    info = ingest.probe(str(path))
    assert (info["width"], info["height"]) == (1280, 720)
    assert info["fps"] is not None and round(info["fps"]) == 30
    assert abs(info["durationMs"] - 3000) <= 100
    assert info["videoCodec"] == codec
    layout = layout_for(1280, 720, NO_OVERRIDES)
    reader = DigitReader(layout)
    reads = []
    for _, rgb in iter_crops(str(path), layout.top_bar, 2.0, start_s=1.0, duration_s=1.0):
        img = white(rgb)
        reads.append((reader.read_score(img, "ally").value, reader.read_score(img, "enemy").value,
                      reader.read_timer(img).value))
    assert reads and all(r == EXPECTED for r in reads), reads


CODEC_OF = {"mpeg4": "mpeg4", "flv": "flv1", "libvpx-vp9": "vp9", "h264_nvenc": "h264", "hevc_nvenc": "hevc",
            "h264_mf": "h264"}


@needs_ffmpeg
@pytest.mark.parametrize(("ext", "encoder", "extra"), FORMATS, ids=[f"{e}-{c}" for e, c, _ in FORMATS])
def test_every_container_reads_the_same(frame_png, tmp_path, ext, encoder, extra):
    out = tmp_path / f"clip.{ext}"
    assert _encode(frame_png, out, encoder, extra), f"{encoder} into .{ext} failed"
    _check(out, CODEC_OF[encoder])


@needs_ffmpeg
@pytest.mark.parametrize(("ext", "encoder", "extra"), OPTIONAL, ids=[f"{e}-{c}" for e, c, _ in OPTIONAL])
def test_hardware_codecs_read_the_same(frame_png, tmp_path, ext, encoder, extra):
    out = tmp_path / f"clip.{ext}"
    if not _encode(frame_png, out, encoder, extra):
        pytest.skip(f"{encoder} is not usable on this machine")
    _check(out, CODEC_OF[encoder])


@needs_ffmpeg
def test_a_file_without_video_is_a_plain_error(tmp_path):
    from pango_sidecar.protocol import SidecarError

    audio_only = tmp_path / "comms.mkv"
    subprocess.run([ingest.ffmpeg_bin("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "sine=duration=1",
                    "-c:a", "pcm_s16le", str(audio_only)], check=True, stdin=subprocess.DEVNULL)
    with pytest.raises(SidecarError) as e:
        ingest.probe(str(audio_only))
    assert e.value.code == "VOD_UNREADABLE" and "no video" in e.value.user_message.lower()

    junk = tmp_path / "not_a_video.mp4"
    junk.write_bytes(b"this is not a video" * 100)
    with pytest.raises(SidecarError) as e:
        ingest.probe(str(junk))
    assert e.value.code == "VOD_UNREADABLE"
