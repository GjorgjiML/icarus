# Icarus Pango addition — Apache-2.0
"""M3 formats: any container and codec ffmpeg reads, frames at their real presentation time, black bars, cut-off
recordings, two audio tracks and the playback copy. Every clip is generated here into a temp dir and never
committed. A clip whose encoder this ffmpeg build lacks is skipped."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest

from pango_sidecar.pipeline import ingest, proxy, run
from pango_sidecar.pipeline.digits import DigitReader
from pango_sidecar.pipeline.frames import DecodeReport, content_rect, iter_crops, white
from pango_sidecar.pipeline.hud_layout import Rect, layout_for
from pango_sidecar.protocol import SidecarError

FF = ingest.ffmpeg_bin("ffmpeg")
NO_OVERRIDES = Path(__file__).parent / "fixtures" / "no_overrides.json"
TOPBAR = Path(__file__).parent / "fixtures" / "topbar" / "haven_2470.png"
EXPECTED_TOPBAR = (8, 15, 94)

pytestmark = pytest.mark.skipif(not ingest.ffmpeg_available(), reason="ffmpeg not installed")

# Brightness encodes the second the frame was made, so a frame's label can be checked against its content.
CLOCK = "color=c=black:s=64x64:r={rate}:d={d},format=yuv420p,geq=lum='16+20*floor(T)':cb=128:cr=128"


def make(out: Path, *args: str) -> Path:
    proc = subprocess.run([FF, "-v", "error", "-y", *args, str(out)], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, check=False)
    if proc.returncode != 0 or not out.is_file():
        pytest.skip(f"this ffmpeg can't make {out.name}: {proc.stderr.strip()[-200:]}")
    return out


def second_of(rgb: np.ndarray) -> int:
    """Limited-range luma 16 + 20s decodes to RGB 20s * 255/219."""
    return round(float(rgb.mean()) / (20 * 255 / 219))


SRC = ["-f", "lavfi", "-i", "testsrc2=d=3:s=320x240:r=30", "-f", "lavfi", "-i", "sine=f=440:d=3"]
# (file name, encode args, expected video codec, expected audio codec)
MATRIX = [
    ("h264.mp4", ["-c:v", "libopenh264", "-c:a", "aac"], "h264", "aac"),
    ("vp9.mkv", ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-c:a", "libopus"], "vp9", "opus"),
    ("vp8.webm", ["-c:v", "libvpx", "-c:a", "libvorbis"], "vp8", "vorbis"),
    ("mpeg4.avi", ["-c:v", "mpeg4", "-c:a", "libmp3lame"], "mpeg4", "mp3"),
    ("prores.mov", ["-c:v", "prores_ks", "-c:a", "pcm_s16le"], "prores", "pcm_s16le"),
    ("mpeg2.ts", ["-c:v", "mpeg2video", "-c:a", "ac3"], "mpeg2video", "ac3"),
    ("mpeg2.m2ts", ["-c:v", "mpeg2video", "-c:a", "ac3", "-f", "mpegts", "-mpegts_m2ts_mode", "1"],
     "mpeg2video", "ac3"),
    ("wmv2.wmv", ["-c:v", "wmv2", "-c:a", "wmav2"], "wmv2", "wmav2"),
    ("flv1.flv", ["-c:v", "flv", "-c:a", "libmp3lame", "-ar", "44100"], "flv1", "mp3"),
    ("mpeg4.m4v", ["-c:v", "mpeg4", "-c:a", "aac", "-f", "mp4"], "mpeg4", "aac"),
    ("hevc.mkv", ["-c:v", "libkvazaar", "-c:a", "flac"], "hevc", "flac"),
    ("av1.mkv", ["-c:v", "libsvtav1", "-preset", "12", "-c:a", "libopus"], "av1", "opus"),
    ("no_extension", ["-c:v", "mpeg4", "-c:a", "aac", "-f", "matroska"], "mpeg4", "aac"),
]


@pytest.mark.parametrize(("name", "args", "vcodec", "acodec"), MATRIX, ids=[m[0] for m in MATRIX])
def test_every_container_and_codec_probes_and_decodes(tmp_path, name, args, vcodec, acodec):
    clip = make(tmp_path / name, *SRC, *args, "-shortest")
    info = ingest.probe(str(clip))
    assert (info["width"], info["height"], info["videoCodec"]) == (320, 240, vcodec)
    assert [t["codec"] for t in info["audioTracks"]] == [acodec]
    assert abs(info["durationMs"] - 3000) <= 150
    labels = [ms for ms, _ in iter_crops(str(clip), Rect(0, 0, 32, 32), 2.0)]
    # Containers start the first frame up to a frame or two late (ASF's preroll gives 46 ms); the label is that time.
    assert len(labels) >= 6
    assert all(abs(got - want) <= 50 for got, want in zip(labels, [0, 500, 1000, 1500, 2000, 2500], strict=False))


def test_the_vod_id_ignores_the_file_name(tmp_path):
    clip = make(tmp_path / "a.mkv", *SRC, "-c:v", "mpeg4", "-c:a", "aac", "-shortest")
    renamed = tmp_path / "renamed.mp4"
    renamed.write_bytes(clip.read_bytes())
    assert ingest.vod_id(clip) == ingest.vod_id(renamed)


def test_video_that_starts_after_its_audio_has_no_invented_first_frame(tmp_path):
    clip = make(tmp_path / "late.mkv", "-itsoffset", "0.5", "-f", "lavfi", "-i", CLOCK.format(rate=30, d=4),
                "-f", "lavfi", "-i", "sine=d=4.5", "-map", "0:v", "-map", "1:a", "-c:v", "mpeg4", "-q:v", "2",
                "-c:a", "aac")
    frames = list(iter_crops(str(clip), Rect(0, 0, 64, 64), 2.0))
    assert frames[0][0] == 500
    assert all(second_of(rgb) == (ms - 500) // 1000 for ms, rgb in frames)


def test_a_hole_in_variable_frame_rate_video_gives_no_frames(tmp_path):
    clip = make(tmp_path / "vfr.mkv", "-f", "lavfi", "-i", CLOCK.format(rate=60, d=6),
                "-vf", "select='not(between(t,2,3.4))'", "-fps_mode", "vfr", "-c:v", "mpeg4", "-q:v", "2")
    frames = list(iter_crops(str(clip), Rect(0, 0, 64, 64), 2.0))
    labels = [ms for ms, _ in frames]
    assert not any(2000 <= ms <= 3400 for ms in labels)
    assert 3500 in labels
    assert all(second_of(rgb) == ms // 1000 for ms, rgb in frames)


def test_seeking_keeps_vod_time(tmp_path):
    clip = make(tmp_path / "clock.mp4", "-f", "lavfi", "-i", CLOCK.format(rate=30, d=6),
                "-c:v", "mpeg4", "-q:v", "2")
    frames = list(iter_crops(str(clip), Rect(0, 0, 64, 64), 2.0, start_s=2.0, duration_s=2.0))
    assert [ms for ms, _ in frames] == [2000, 2500, 3000, 3500]
    assert all(second_of(rgb) == ms // 1000 for ms, rgb in frames)


def test_a_transport_stream_that_starts_late_is_read_from_its_first_frame(tmp_path):
    clip = make(tmp_path / "late.ts", "-f", "lavfi", "-i", CLOCK.format(rate=30, d=4),
                "-output_ts_offset", "1.5", "-c:v", "mpeg2video", "-q:v", "2")
    frames = list(iter_crops(str(clip), Rect(0, 0, 64, 64), 2.0))
    assert frames[0][0] == 0
    assert all(second_of(rgb) == ms // 1000 for ms, rgb in frames)


def test_a_crashed_mp4_says_why(tmp_path):
    whole = make(tmp_path / "whole.mp4", *SRC, "-c:v", "mpeg4", "-c:a", "aac", "-shortest")
    cut = tmp_path / "cut.mp4"
    cut.write_bytes(whole.read_bytes()[: whole.stat().st_size // 2])
    with pytest.raises(SidecarError) as e:
        ingest.probe(str(cut))
    assert e.value.code == "VOD_TRUNCATED"
    assert "MKV" in e.value.user_message


def test_a_cut_off_mkv_is_read_as_far_as_it_goes(tmp_path):
    whole = make(tmp_path / "whole.mkv", "-f", "lavfi", "-i", "testsrc2=d=20:s=320x240:r=30",
                 "-c:v", "mpeg4", "-q:v", "4")
    cut = tmp_path / "cut.mkv"
    cut.write_bytes(whole.read_bytes()[: whole.stat().st_size // 2])
    info = ingest.probe(str(cut))
    report = DecodeReport()
    labels = [ms for ms, _ in iter_crops(str(cut), Rect(0, 0, 32, 32), 1.0, report=report)]
    assert labels and report.last_ms == labels[-1]
    assert info["durationMs"] - report.last_ms > run.DECODE_GAP_MS
    warnings = run.decode_warnings({"lastMs": report.last_ms, "errors": report.errors}, info["durationMs"])
    assert any("stops decoding" in w for w in warnings)


def test_a_recording_without_a_duration_is_measured_from_its_packets(tmp_path):
    out = tmp_path / "piped.mkv"
    with out.open("wb") as f:
        subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "testsrc2=d=4:s=160x120:r=30", "-c:v", "mpeg4",
                        "-f", "matroska", "-"], stdout=f, stdin=subprocess.DEVNULL, check=True)
    header = subprocess.run([ingest.ffmpeg_bin("ffprobe"), "-v", "error", "-show_format", "-of", "json", str(out)],
                            capture_output=True, text=True, check=True)
    if json.loads(header.stdout)["format"].get("duration"):
        pytest.skip("this ffmpeg wrote a duration into piped matroska")
    assert abs(ingest.probe(str(out))["durationMs"] - 3967) <= 100


def test_two_audio_tracks_are_listed(tmp_path):
    clip = make(tmp_path / "two.mkv", "-f", "lavfi", "-i", "testsrc2=d=2:s=160x120:r=30",
                "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-f", "lavfi", "-i", "sine=d=2",
                "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:v", "mpeg4", "-c:a", "aac",
                "-metadata:s:a:0", "title=Game", "-metadata:s:a:1", "title=Discord", "-shortest")
    tracks = ingest.probe(str(clip))["audioTracks"]
    assert [(t["index"], t["label"]) for t in tracks] == [(0, "Game"), (1, "Discord")]


def test_a_voice_named_track_with_speech_wins():
    tracks = [{"index": 0, "label": "Game"}, {"index": 1, "label": "Mic/Aux"}, {"index": 2, "label": None}]
    assert run.pick_track(tracks, {0: 0.40, 1: 0.12, 2: 0.30})[0] == 1
    # Named but silent: speech decides.
    assert run.pick_track(tracks, {0: 0.40, 1: 0.0, 2: 0.30})[0] == 0
    assert run.pick_track([{"index": 0, "label": "Track 1"}, {"index": 1, "label": ""}], {0: 0.1, 1: 0.2})[0] == 1


def _scene(h: int, w: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return cv2.resize(rng.integers(40, 200, (h // 8, w // 8, 3), dtype=np.uint8), (w, h),
                      interpolation=cv2.INTER_NEAREST)


def test_black_bars_are_found_and_the_hud_is_read_inside_them(tmp_path):
    # A 1280x720 game picture boxed inside a 1920x1080 frame, with the golden top bar where the game draws it.
    game = _scene(720, 1280, 1)
    top = layout_for(1280, 720, NO_OVERRIDES).top_bar
    crop = cv2.imread(str(TOPBAR), cv2.IMREAD_GRAYSCALE)
    game[top.y:top.y + top.h, top.x:top.x + top.w] = crop[..., None]
    frames_dir = tmp_path / "frames"
    frames_dir.mkdir()
    for i in range(3):
        frame = np.zeros((1080, 1920, 3), np.uint8)
        frame[180:900, 320:1600] = game if i == 0 else np.where(game == crop.max(), game, _scene(720, 1280, i + 1))
        frame[180 + top.y:180 + top.y + top.h, 320 + top.x:320 + top.x + top.w] = crop[..., None]
        cv2.imwrite(str(frames_dir / f"{i}.png"), frame)
    clip = make(tmp_path / "boxed.mp4", "-framerate", "1", "-i", str(frames_dir / "%d.png"), "-vf", "fps=30",
                "-c:v", "mpeg4", "-q:v", "2", "-pix_fmt", "yuv420p")
    info = ingest.probe(str(clip))
    rect = content_rect(str(clip), info["width"], info["height"], info["durationMs"])
    assert rect is not None
    assert abs(rect.x - 320) <= 2 and abs(rect.y - 180) <= 2
    assert abs(rect.w - 1280) <= 4 and abs(rect.h - 720) <= 4
    layout = layout_for(1920, 1080, NO_OVERRIDES, content=Rect(320, 180, 1280, 720))
    assert layout.hud_height == 720
    assert (layout.top_bar.x, layout.top_bar.y) == (320 + top.x, 180 + top.y)
    assert layout.minimap.x == 320 + layout_for(1280, 720, NO_OVERRIDES).minimap.x
    reader = DigitReader(layout)
    for _, rgb in iter_crops(str(clip), layout.top_bar, 2.0, start_s=0.2, duration_s=0.6):
        img = white(rgb)
        got = (reader.read_score(img, "ally").value, reader.read_score(img, "enemy").value,
               reader.read_timer(img).value)
        assert got == EXPECTED_TOPBAR


def test_a_full_frame_has_no_content_rect(tmp_path):
    png = tmp_path / "scene.png"
    cv2.imwrite(str(png), _scene(240, 320, 3))
    clip = make(tmp_path / "full.mp4", "-loop", "1", "-framerate", "30", "-i", str(png), "-t", "2",
                "-c:v", "mpeg4", "-q:v", "2", "-pix_fmt", "yuv420p")
    assert content_rect(str(clip), 320, 240, 2000) is None


def test_a_pillarboxed_four_by_three_picture_is_found(tmp_path):
    png = tmp_path / "scene.png"
    cv2.imwrite(str(png), _scene(720, 960, 4))
    clip = make(tmp_path / "pillar.mp4", "-loop", "1", "-framerate", "30", "-i", str(png), "-t", "2",
                "-vf", "pad=1280:720:160:0:black", "-c:v", "mpeg4", "-q:v", "2", "-pix_fmt", "yuv420p")
    rect = content_rect(str(clip), 1280, 720, 2000)
    assert rect is not None and abs(rect.x - 160) <= 2 and abs(rect.w - 960) <= 4 and rect.h == 720


def test_untested_sizes_and_bars_are_named_in_warnings():
    lay = layout_for(2560, 1440, NO_OVERRIDES)
    warnings = run.frame_warnings({"content": None}, lay)
    assert any("1440 pixels tall" in w for w in warnings)
    boxed = layout_for(1920, 1080, NO_OVERRIDES, content=Rect(240, 0, 1440, 1080))
    warnings = run.frame_warnings({"content": [240, 0, 1440, 1080]}, boxed)
    assert any("inside black bars" in w for w in warnings)
    assert not any("pixels tall" in w for w in warnings)


def test_playback_copy_is_recommended_only_where_it_helps():
    assert proxy.recommended({"videoCodec": "h264", "container": "mov,mp4,m4a,3gp,3g2,mj2", "height": 1080}) is None
    assert proxy.recommended({"videoCodec": "prores", "container": "mov,mp4,m4a,3gp,3g2,mj2", "height": 1080})
    assert proxy.recommended({"videoCodec": "h264", "container": "mpegts", "height": 720})
    assert proxy.recommended({"videoCodec": "hevc", "container": "matroska,webm", "height": 2160})


def test_the_playback_copy_is_h264_at_most_720p_and_keeps_its_clock(tmp_path):
    clip = make(tmp_path / "src.ts", "-f", "lavfi", "-i", "testsrc2=d=3:s=1280x960:r=30",
                "-f", "lavfi", "-i", "sine=d=3", "-c:v", "mpeg2video", "-c:a", "ac3", "-shortest")
    result = proxy.make({"path": str(clip), "cacheDir": str(tmp_path / "cache")})
    info = ingest.probe(result["path"])
    assert info["videoCodec"] == "h264" and info["height"] == 720 and info["width"] % 2 == 0
    assert [t["codec"] for t in info["audioTracks"]] == ["aac"]
    assert abs(info["durationMs"] - 3000) <= 150
    assert result["encoder"] in {e for e, _ in proxy.ENCODERS}
    again = proxy.make({"path": str(clip), "cacheDir": str(tmp_path / "cache")})
    assert again["reused"] and again["path"] == result["path"]
