# Icarus Pango addition — Apache-2.0
"""The analyze request end to end with ffmpeg, the frame scan and Whisper faked."""

from __future__ import annotations

import io
import json
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from pango_sidecar.pipeline import asr, frames, ingest, run
from pango_sidecar.pipeline import rounds as R
from pango_sidecar.protocol import Cancelled, Channel, Context, SidecarError

from .test_rounds import Vod


class Recorder:
    def __init__(self):
        self.buf = io.StringIO()
        self.ctx = Context("1", Channel(self.buf))

    def events(self, kind: str | None = None) -> list[dict]:
        lines = [json.loads(x) for x in self.buf.getvalue().splitlines()]
        return [x for x in lines if kind is None or x.get("event") == kind]


class FakeModel:
    def __init__(self, cancel_after: int | None = None, ctx: Context | None = None):
        self.calls = 0
        self.cancel_after = cancel_after
        self.ctx = ctx

    def transcribe(self, audio, **kw):
        self.calls += 1
        if self.cancel_after is not None and self.calls > self.cancel_after:
            self.ctx.cancel()
        mid = audio.size / asr.SAMPLE_RATE / 2
        return iter([SimpleNamespace(text=" two b one lit for eighty", start=mid, end=mid + 1.0, words=[],
                                     no_speech_prob=0.01, avg_logprob=-0.1)]), None


@pytest.fixture
def game(tmp_path: Path, monkeypatch):
    vod = Vod()
    for w in ("ally", "enemy", "ally"):
        vod.round(w)
    vod.hidden(5)
    duration = vod.t
    video = tmp_path / "match.mp4"
    video.write_bytes(b"not really a video")
    info = {"path": str(video), "id": "sha256:" + "ab" * 32, "durationMs": duration, "fps": 60.0, "width": 1280,
            "height": 720, "audioTracks": [{"index": 0, "codec": "aac", "channels": 2}]}
    scans = []

    def fake_scan(path, layout, duration_ms, ctx=None, on_progress=None, report=None):
        scans.append(path)
        if on_progress:
            on_progress(0.5, vod.obs[:10])
        if report is not None:
            report.last_ms = duration_ms
        return vod.obs

    def fake_extract(vod_path, track, out_wav, ctx=None):
        with wave.open(str(out_wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(asr.SAMPLE_RATE)
            w.writeframes(b"\0\0" * (asr.SAMPLE_RATE * duration // 1000))
        return out_wav

    models: list[FakeModel] = []
    monkeypatch.setattr(ingest, "probe", lambda path: info)
    monkeypatch.setattr(ingest, "extract_audio", fake_extract)
    monkeypatch.setattr(R, "scan", fake_scan)
    monkeypatch.setattr(frames, "content_rect", lambda *a, **k: None)
    monkeypatch.setattr(run.comms, "run", lambda *a, **k: {
        "promptVersion": "comms-2", "status": "queued", "reason": "no-model", "rounds": []})
    monkeypatch.setattr(asr, "load_model", lambda preset_name, ctx=None, allow_download=False, root=None: (
        models[-1], asr.PRESETS["accurate"], []))
    return SimpleNamespace(info=info, scans=scans, models=models, root=tmp_path / "analyses", vod=vod)


def params(game, **extra):
    return {"vodPath": game.info["path"], "map": "haven", "startingSide": "defense", "cacheDir": str(game.root),
            **extra}


def test_analyze_streams_rounds_and_segments_and_writes_the_file(game):
    rec = Recorder()
    game.models.append(FakeModel())
    result = run.analyze(params(game), rec.ctx)
    assert result["roundsDetected"] == 3 and result["segments"] == 3
    rounds = [e["round"] for e in rec.events("round")]
    assert [r["number"] for r in rounds] == [1, 2, 3]
    assert {r["side"] for r in rounds} == {"defense"} and {r["sideSource"] for r in rounds} == {"user"}
    segs = rec.events("segments")
    assert [e["round"] for e in segs] == [0, 1, 2]
    assert segs[0]["segments"][0]["text"] == "2 B one lit for 80"
    assert segs[0]["segments"][0]["rawText"] == "two b one lit for eighty"
    stages = [e["stage"] for e in rec.events("progress")]
    assert stages[0] == "ingest" and "rounds" in stages and "asr" in stages and stages[-1] == "export"
    doc = json.loads(Path(result["path"]).read_text(encoding="utf-8"))
    assert doc["schemaVersion"] == 2 and doc["map"] == "haven" and doc["positions"] is None
    assert doc["comms"]["status"] == "queued" and result["comms"] == "queued"
    assert doc["transcript"]["asrModel"] == "large-v3" and doc["transcript"]["audioTrack"] == 0
    assert doc["transcript"]["separation"] == "none"
    assert Path(result["path"]).parent.name == "ab" * 32


def test_rerun_uses_the_cache(game):
    game.models.append(FakeModel())
    run.analyze(params(game), Recorder().ctx)
    game.models.append(FakeModel())
    rec = Recorder()
    run.analyze(params(game, startingSide="attack"), rec.ctx)
    assert len(game.scans) == 1
    assert game.models[-1].calls == 0
    assert {e["round"]["side"] for e in rec.events("round")} == {"attack"}


def test_cancel_mid_asr_then_resume(game):
    rec = Recorder()
    game.models.append(FakeModel(cancel_after=1, ctx=rec.ctx))
    with pytest.raises(Cancelled):
        run.analyze(params(game), rec.ctx)
    assert [e["round"] for e in rec.events("segments")] == [0]  # cancelled while round 2 was transcribing
    game.models.append(FakeModel())
    rec2 = Recorder()
    result = run.analyze(params(game), rec2.ctx)
    assert game.models[-1].calls == 2  # round 1 came from the cache
    assert [e["round"] for e in rec2.events("segments")] == [0, 1, 2]
    assert result["segments"] == 3


def test_rounds_only(game):
    result = run.analyze(params(game, options={"stages": ["rounds"]}), Recorder().ctx)
    assert result["segments"] == 0
    doc = json.loads(Path(result["path"]).read_text(encoding="utf-8"))
    assert "transcript" not in doc


@pytest.mark.parametrize("bad", [{"vodPath": ""}, {"map": None}, {"startingSide": "mid"}, {"audioTrack": 3}])
def test_bad_params_are_plain_errors(game, bad):
    game.models.append(FakeModel())
    with pytest.raises(SidecarError) as e:
        run.analyze({**params(game), **bad}, Recorder().ctx)
    assert e.value.code == "BAD_PARAMS"
