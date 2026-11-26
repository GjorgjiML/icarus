# Icarus Pango addition — Apache-2.0
"""Eval metrics on toy data."""

from __future__ import annotations

from pango_sidecar import eval as E
from pango_sidecar.pipeline import vocab as V

TRUTH = [
    {"number": 1, "vodStartMs": 10_000, "vodEndMs": 100_000, "vodBuyEndMs": 40_000, "winner": "ally"},
    {"number": 2, "vodStartMs": 107_000, "vodEndMs": 200_000, "winner": "enemy"},
    {"number": 3, "vodStartMs": 207_000, "vodEndMs": 300_000},
]


def test_rounds_perfect():
    detected = [{**t, "index": i} for i, t in enumerate(TRUTH)]
    s = E.score_rounds(detected, TRUTH).summary()
    assert s["detectionRate"] == 1.0 and s["numberAccuracy"] == 1.0 and s["winnerAccuracy"] == 1.0
    assert s["boundariesWithin1s"] == 1.0
    assert s["startErrorMs"] == {"median": 0, "max": 0, "n": 3}
    assert s["buyEndErrorMs"]["n"] == 1


def test_rounds_missing_wrong_number_and_late_start():
    detected = [
        {"number": 1, "vodStartMs": 12_500, "vodEndMs": 100_000, "winner": "enemy"},  # 2.5 s late, wrong winner
        {"number": 4, "vodStartMs": 207_000, "vodEndMs": 300_500},  # wrong number, end 0.5 s off
    ]
    s = E.score_rounds(detected, TRUTH).summary()
    assert s["detectionRate"] == round(2 / 3, 4)
    assert s["numberAccuracy"] == 0.5
    assert s["winnerAccuracy"] == 0.0
    assert s["boundariesWithin1s"] == 0.75
    assert s["startErrorMs"]["max"] == 2_500


def test_normalize():
    assert E.normalize("Uh, two A main — one lit for 80! KAY/O's flash") == \
        ["2", "a", "main", "1", "lit", "for", "80", "kayos", "flash"]
    assert E.normalize("Okay. It's fine") == ["okay", "its", "fine"]


def test_wer():
    assert E.wer("two B one lit", "2 B, one lit") == (0, 4)
    assert E.wer("two C", "2 B one lit") == (3, 4)


def test_term_counts_prefer_longer_terms():
    terms = E.term_list(V.load(), "haven")
    counts = E.count_terms("C Long smoke, then Jett to Garage, Jett dash", terms)
    assert counts == {"c long": 1, "jett": 2, "garage": 1}


def test_asr_scores_and_false_corrections():
    rounds = [{"index": 0, "number": 1}, {"index": 1, "number": 2}]
    segs = [
        {"round": 0, "text": "2 B, Phoenix short", "rawText": "two b fenix short",
         "corrections": [{"from": "two", "to": "2", "rule": "numbers"},
                         {"from": "fenix", "to": "Phoenix", "rule": "misheard"}]},
        {"round": 1, "text": "Shorty on C", "rawText": "short on c",
         "corrections": [{"from": "short", "to": "Shorty", "rule": "fuzzy"}]},
    ]
    truth = [{"number": 1, "text": "Two B, Phoenix short"}, {"number": 2, "text": "Short on C"}]
    s = E.score_asr(segs, rounds, truth, E.term_list(V.load(), "haven")).summary()
    assert s["referenceWords"] == 7
    assert s["wer"] == round(1 / 7, 4)
    assert s["werBeforeCorrection"] == round(1 / 7, 4)  # "fenix" vs "phoenix"
    assert s["terms"] == 1  # Phoenix; a bare "C" or "short" isn't a term
    assert s["termRecall"] == 1.0 and s["termRecallBeforeCorrection"] == 0.0
    assert s["corrections"] == 3
    assert s["falseCorrectionsPerToken"] == round(1 / 7, 4)  # "Shorty" isn't in the truth


def test_round_missing_from_detection_counts_every_word_as_an_error():
    s = E.score_asr([], [], [{"number": 5, "text": "rotate B"}], []).summary()
    assert s["wer"] == 1.0


def test_no_truth_is_an_error_not_an_empty_report(tmp_path, capsys):
    (tmp_path / "m").mkdir()
    (tmp_path / "m" / "match.json").write_text('{"vod": "v.mp4", "map": "haven"}', encoding="utf-8")
    for kind, truth_file in (("rounds", "rounds.json"), ("asr", "transcript.json")):
        assert E.main([kind, "--set", str(tmp_path)]) == 1
        assert f"truth/{truth_file}" in capsys.readouterr().err
