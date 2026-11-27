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


def test_missing_token_skips_without_changing_speakers(monkeypatch, tmp_path):
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HUGGING_FACE_HUB_TOKEN", raising=False)
    monkeypatch.setattr(diarize, "token_file", lambda: tmp_path / "missing")
    lines = [_line(0, 1000)]
    labelled, warning, status = diarize.label(lines)
    assert labelled[0].speaker is None
    assert warning is not None and "skipped" in warning
    assert status == {"status": "skipped", "reason": "no-token"}


def test_a_token_without_the_model_does_not_download(monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "not-a-real-token")
    monkeypatch.setattr(diarize, "model_present", lambda: False)

    def fail(*_args, **_kwargs):
        raise AssertionError("label downloaded the model")

    monkeypatch.setattr(diarize, "download_model", fail)
    lines = [_line(0, 1000)]
    _, warning, status = diarize.label(lines)
    assert status["reason"] == "no-model"
    assert warning is not None and "not been downloaded" in warning


def test_a_dict_line_takes_the_overlapping_speaker():
    line = {"vodStartMs": 0, "vodEndMs": 1000, "speaker": None}
    diarize.assign_speakers([line], [{"speaker": "Speaker 1", "startMs": 100, "endMs": 900}])
    assert line["speaker"] == "Speaker 1"


def test_threshold_sits_between_same_speaker_and_different_speaker_scores():
    assert diarize.separating_threshold([0.8, 0.7], [0.2, 0.4]) == 0.55
    assert diarize.separating_threshold([0.4], [0.5]) is None
    assert diarize.separating_threshold([], [0.2]) is None


def test_a_cluster_whose_crops_miss_its_centroid_does_not_close_the_gap():
    speakers = [
        {"embedding": [1.0, 0.0], "turnEmbeddings": [[1.0, 0.0], [1.0, 0.0]]},
        {"embedding": [0.6, 0.8], "turnEmbeddings": [[0.6, 0.8], [0.6, 0.8]]},
        {"embedding": [0.0, 1.0], "turnEmbeddings": [[1.0, 0.0], [1.0, 0.0]]},
    ]
    within, between = diarize.cluster_scores(speakers)
    assert min(within) > max(between)
    threshold = diarize.separating_threshold(within, between)
    assert threshold is not None and threshold > max(between)


def test_profiles_match_only_above_the_threshold():
    found = [
        {"raw": "A", "embedding": [1.0, 0.0]},
        {"raw": "B", "embedding": [0.0, 1.0]},
    ]
    profiles = [{"label": "Speaker 1", "embedding": [0.9, 0.1], "count": 1}]
    mapping, saved = diarize.match_speakers(found, profiles, 0.9)
    assert mapping["A"] == "Speaker 1"
    assert mapping["B"] == "Speaker 2"
    assert [row["label"] for row in saved] == ["Speaker 1", "Speaker 2"]
