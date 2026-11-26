import json
import queue
import subprocess
import sys
import threading

import pytest

from pango_sidecar.pipeline import ingest
from pango_sidecar.protocol import SidecarError

# Shared with test/pango/vod_id_test.dart: byte i of the file is (i * 7 + 3) % 251.
SMALL_ID = "sha256:a68e8c085f4d896a5c301c48bf452eb0ac578781a02eb44b6ea9a11e39a79182"
BIG_ID = "sha256:edb893b51ecf4f50b042a10e597dc0936470208e4313e50700da75e5e9cb4061"


def write_pattern(path, n):
    block = bytes((i * 7 + 3) % 251 for i in range(251 * 4096))
    with open(path, "wb") as f:
        while n > 0:
            chunk = block[: min(n, len(block))]
            f.write(chunk)
            n -= len(chunk)


def test_vod_id_small_file_hashes_whole_file(tmp_path):
    p = tmp_path / "s.bin"
    write_pattern(p, 1000)
    assert ingest.vod_id(p) == SMALL_ID


def test_vod_id_big_file_hashes_head_and_tail(tmp_path):
    p = tmp_path / "b.bin"
    write_pattern(p, 40 * 1024 * 1024)
    assert ingest.vod_id(p) == BIG_ID


def test_vod_id_ignores_the_middle(tmp_path):
    p = tmp_path / "b.bin"
    write_pattern(p, 40 * 1024 * 1024)
    with open(p, "r+b") as f:
        f.seek(20 * 1024 * 1024)
        f.write(b"changed")
    assert ingest.vod_id(p) == BIG_ID


def test_cache_dir_uses_hex_and_env_root(tmp_path, monkeypatch):
    monkeypatch.setenv(ingest.ANALYSES_DIR_ENV, str(tmp_path))
    d = ingest.cache_dir("sha256:abc")
    assert d == tmp_path / "abc" and d.is_dir()


def test_stage_cache_redoes_on_changed_params(tmp_path):
    cache = ingest.StageCache(tmp_path)
    assert not cache.done("rounds", {"fps": 2})
    cache.mark("rounds", {"fps": 2})
    assert cache.done("rounds", {"fps": 2})
    assert not cache.done("rounds", {"fps": 4})
    cache.clear("rounds")
    assert not cache.done("rounds", {"fps": 2})


def test_ffmpeg_dir_env_wins(tmp_path, monkeypatch):
    exe = tmp_path / ("ffmpeg.exe" if ingest.os.name == "nt" else "ffmpeg")
    exe.write_bytes(b"")
    monkeypatch.setenv(ingest.FFMPEG_DIR_ENV, str(tmp_path))
    assert ingest.ffmpeg_bin("ffmpeg") == str(exe)


def test_probe_missing_file():
    with pytest.raises(SidecarError) as e:
        ingest.probe("does/not/exist.mp4")
    assert e.value.code == "VOD_NOT_FOUND"


needs_ffmpeg = pytest.mark.skipif(not ingest.ffmpeg_available(), reason="ffmpeg not installed")


@pytest.fixture
def clip(tmp_path):
    out = tmp_path / "clip.mp4"
    subprocess.run(
        [ingest.ffmpeg_bin("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30:duration=2",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
         "-map", "0:v", "-map", "1:a", "-map", "2:a", "-t", "2", "-c:v", "mpeg4", "-c:a", "aac", str(out)],
        check=True,
    )
    return out


@needs_ffmpeg
def test_probe_and_extract(clip, tmp_path):
    info = ingest.probe(str(clip))
    assert (info["width"], info["height"]) == (320, 180)
    assert round(info["fps"]) == 30 and abs(info["durationMs"] - 2000) < 150
    assert [t["index"] for t in info["audioTracks"]] == [0, 1]
    assert info["id"] == ingest.vod_id(clip)
    wav = ingest.extract_audio(str(clip), 0, tmp_path / "a0.wav")
    samples = ingest.read_wav(wav)
    assert abs(samples.size - 2 * ingest.SAMPLE_RATE) < 3000
    assert samples.std() > 0.05  # lavfi sine is 1/8 amplitude
    assert not (tmp_path / "a0.partial.wav").exists()


@needs_ffmpeg
def test_probe_answers_while_stdin_stays_open(clip):
    """The app keeps the sidecar's stdin open between requests; loading numpy on a worker thread used to hang."""
    proc = subprocess.Popen([sys.executable, "-m", "pango_sidecar"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
    assert proc.stdin is not None and proc.stdout is not None
    replies: queue.Queue[str] = queue.Queue()
    threading.Thread(target=lambda: [replies.put(line) for line in proc.stdout], daemon=True).start()
    try:
        for i, (method, params) in enumerate([("ping", {}), ("probe_vod", {"path": str(clip)})]):
            proc.stdin.write(json.dumps({"id": str(i), "method": method, "params": params}) + "\n")
            proc.stdin.flush()
            reply = json.loads(replies.get(timeout=30))
            assert reply["id"] == str(i) and "result" in reply, reply
        assert reply["result"]["width"] == 320
    finally:
        proc.kill()


@needs_ffmpeg
def test_extract_bad_track_is_plain_error(clip, tmp_path):
    with pytest.raises(SidecarError) as e:
        ingest.extract_audio(str(clip), 5, tmp_path / "x.wav")
    assert e.value.code == "FFMPEG_FAILED"
