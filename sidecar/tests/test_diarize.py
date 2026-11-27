# Icarus Pango addition — Apache-2.0

from types import SimpleNamespace

from pango_sidecar.pipeline import diarize


def _line(start, end):
    return SimpleNamespace(vodStartMs=start, vodEndMs=end, speaker=None)


def test_the_largest_overlap_names_the_line():
    lines = [_line(0, 1000), _line(1000, 2000)]
    turns = [
        {"speaker": "Speaker 1", "startMs": 0, "endMs": 800},
        {"speaker": "Speaker 2", "startMs": 900, "endMs": 2000},
    ]
    diarize.assign_speakers(lines, turns)
    assert lines[0].speaker == "Speaker 1"
    assert lines[1].speaker == "Speaker 2"


def test_a_line_with_no_overlap_stays_unlabelled():
    lines = [_line(5000, 6000)]
    diarize.assign_speakers(lines, [{"speaker": "Speaker 1", "startMs": 0, "endMs": 1000}])
    assert lines[0].speaker is None


def test_missing_token_skips_without_changing_speakers(monkeypatch):
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HUGGING_FACE_HUB_TOKEN", raising=False)
    lines = [_line(0, 1000)]
    labelled, warning, status = diarize.label(lines)
    assert labelled[0].speaker is None
    assert warning is not None and "skipped" in warning
    assert status == {"status": "skipped", "reason": "no-token"}


def test_a_token_still_does_not_download(monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "not-a-real-token")
    lines = [_line(0, 1000)]
    _, warning, status = diarize.label(lines)
    assert status["reason"] == "no-model"
    assert warning is not None and "not been downloaded" in warning
