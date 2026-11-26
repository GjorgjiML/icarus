# Icarus Pango addition — Apache-2.0
"""ASR stage without a real model: windows, segment conversion, streaming, and pinned model downloads."""

from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from pango_sidecar.pipeline import asr
from pango_sidecar.pipeline import vocab as V
from pango_sidecar.pipeline.vocab_correct import Corrector
from pango_sidecar.protocol import SidecarError

ROUNDS = [
    {"index": 0, "vodStartMs": 10_000, "vodEndMs": 60_000},
    {"index": 1, "vodStartMs": 67_000, "vodEndMs": 120_000},
]


def word(w, s, e, p=0.9):
    return SimpleNamespace(word=f" {w}", start=s, end=e, probability=p)


def seg(text, s, e, words=None, no_speech=0.01, logprob=-0.2):
    return SimpleNamespace(text=f" {text}", start=s, end=e, words=words or [], no_speech_prob=no_speech,
                           avg_logprob=logprob)


def test_windows_tile_the_rounds():
    ws = asr.windows_for(ROUNDS, 200_000)
    assert [(w.own_start, w.own_end) for w in ws] == [(8_000, 67_000), (67_000, 127_000)]
    assert [(w.start, w.end) for w in ws] == [(6_000, 69_000), (65_000, 129_000)]
    assert asr.windows_for(ROUNDS, 121_000)[-1].end == 121_000


def test_to_segment_offsets_words_and_confidence():
    s = asr.to_segment(seg("two B", 1.0, 2.0, [word("two", 1.0, 1.4, 0.8), word("B", 1.5, 2.0, 1.0)]), 6_000, 0, 3)
    assert s == {
        "id": "r0s3", "round": 0, "vodStartMs": 7_000, "vodEndMs": 8_000, "text": "two B", "rawText": "two B",
        "words": [{"w": "two", "s": 7_000, "e": 7_400, "p": 0.8}, {"w": "B", "s": 7_500, "e": 8_000, "p": 1.0}],
        "corrections": [], "confidence": 0.9, "source": "asr",
    }


def test_to_segment_drops_silence_and_empty_text():
    assert asr.to_segment(seg("Thank you.", 0, 1, no_speech=0.9, logprob=-1.5), 0, 0, 0) is None
    assert asr.to_segment(seg("  ", 0, 1), 0, 0, 0) is None
    kept = asr.to_segment(seg("rotate", 0, 1, logprob=-0.5), 0, 0, 0)
    assert kept is not None and 0 < kept["confidence"] <= 1


class FakeModel:
    def __init__(self, per_call):
        self.per_call = list(per_call)
        self.calls = []

    def transcribe(self, audio, **kw):
        self.calls.append((audio.size, kw))
        return iter(self.per_call.pop(0)), None


def test_transcribe_streams_rounds_and_keeps_segments_by_midpoint():
    samples = np.zeros(asr.SAMPLE_RATE * 130, dtype=np.float32)
    model = FakeModel([
        # window 0 starts at 6 s: 7.5 s is before round 0 owns audio (8 s), 67.5 s is round 1's
        [seg("pre-game", 1.0, 2.0), seg("hello", 3.0, 4.0), seg("late", 61.5, 62.5)],
        [seg("early", 0.5, 1.5), seg("two b", 10.0, 11.0)],  # window 1 starts at 65 s: 65.5-66.5 is round 0's
    ])
    streamed = []
    out = asr.transcribe(model, asr.PRESETS["accurate"], samples, asr.windows_for(ROUNDS, 130_000), "prompt", "hot",
                         on_round=lambda r, s: streamed.append((r, [x["text"] for x in s])))
    assert streamed == [(0, ["hello"]), (1, ["two b"])]
    assert [s["vodStartMs"] for s in out] == [9_000, 75_000]
    assert [s["id"] for s in out] == ["r0s0", "r1s0"]
    _, kw = model.calls[0]
    assert kw["language"] == "en" and kw["vad_filter"] and kw["word_timestamps"]
    assert kw["condition_on_previous_text"] is False
    assert kw["initial_prompt"] == "prompt" and kw["hotwords"] == "hot"
    assert model.calls[0][0] == (69_000 - 6_000) * asr.SAMPLE_RATE // 1000


def test_stock_phrases_and_repeats_are_dropped():
    thanks = asr.to_segment(seg("Thank you.", 0, 0.5, logprob=-0.6), 0, 0, 0)
    assert thanks is not None and thanks["confidence"] < asr.STOCK_MIN_CONFIDENCE
    assert not asr.keep_segment(thanks, None)
    sure = asr.to_segment(seg("Thank you.", 0, 0.5, [word("Thank", 0, 0.2, 0.95), word("you.", 0.2, 0.5, 0.97)]),
                          0, 0, 0)
    assert asr.keep_segment(sure, None)
    first = asr.to_segment(seg("Heaven, Heaven", 1.0, 1.4), 0, 0, 0)
    again = asr.to_segment(seg("heaven heaven", 1.6, 2.0), 0, 0, 1)
    later = asr.to_segment(seg("Heaven, Heaven", 5.0, 5.4), 0, 0, 2)
    assert not asr.keep_segment(again, first)
    assert asr.keep_segment(later, first)


def test_apply_corrections_keeps_raw_text():
    segs = [asr.to_segment(seg("two b one lit for eighty", 0, 1), 0, 0, 0)]
    fixed = asr.apply_corrections(segs, Corrector(V.load(), "haven"))
    assert fixed[0]["text"] == "2 B one lit for 80"
    assert fixed[0]["rawText"] == "two b one lit for eighty"
    assert {c["rule"] for c in fixed[0]["corrections"]} == {"numbers"}


def test_unknown_preset_is_a_plain_error():
    with pytest.raises(SidecarError) as e:
        asr.preset_for("huge")
    assert e.value.code == "BAD_PARAMS"


def _serve(tmp_path: Path, spec: asr.ModelSpec, files: dict[str, bytes]) -> str:
    base = tmp_path / "hub"
    d = base / spec.repo / "resolve" / spec.revision
    d.mkdir(parents=True)
    for name, data in files.items():
        (d / name).write_bytes(data)
    return base.as_uri()


def _spec(weights: bytes, sha: str | None = None) -> asr.ModelSpec:
    return asr.ModelSpec("tiny-test", "org/tiny", "abc123", (
        asr.ModelFile("config.json", 2), asr.ModelFile("model.bin", len(weights),
                                                       sha or hashlib.sha256(weights).hexdigest()),
    ))


def test_download_checks_sha_and_marks_verified(tmp_path: Path):
    weights = b"\x01" * 3000
    spec = _spec(weights)
    url = _serve(tmp_path, spec, {"config.json": b"{}", "model.bin": weights})
    root = tmp_path / "models"
    assert not asr.model_present(spec, root)
    d = asr.download_model(spec, root=root, base_url=url)
    assert (d / "model.bin").read_bytes() == weights
    assert asr.model_present(spec, root)


def test_download_with_wrong_sha_deletes_the_file(tmp_path: Path):
    weights = b"\x02" * 100
    spec = _spec(weights, sha="0" * 64)
    url = _serve(tmp_path, spec, {"config.json": b"{}", "model.bin": weights})
    root = tmp_path / "models"
    with pytest.raises(SidecarError) as e:
        asr.download_model(spec, root=root, base_url=url)
    assert e.value.code == "MODEL_CHECK_FAILED"
    assert not (asr.model_dir(spec, root) / "model.bin").exists()
    assert not asr.model_present(spec, root)


def test_missing_model_needs_consent(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(asr, "cuda_available", lambda: False)
    with pytest.raises(SidecarError) as e:
        asr.load_model("accurate", root=tmp_path)
    assert e.value.code == "MODEL_MISSING"
    assert "small" in str(e.value)  # no GPU: fell back to the CPU preset's model
    assert "download" in e.value.user_message


def test_pinned_models_are_hash_checked():
    for spec in asr.MODELS.values():
        assert len(spec.revision) == 40
        weights = [f for f in spec.files if f.name == "model.bin"]
        assert weights and len(weights[0].sha256 or "") == 64
