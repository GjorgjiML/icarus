# Icarus Pango addition — Apache-2.0
"""Hand-worked detection scores: one hit, one miss, and the area under that curve."""

from pango_train.metrics import average_precision, summarise


def test_average_precision_of_a_hit_then_a_miss():
    # Precision 1 at recall 0.5, then precision 0.5 at recall 0.5. Area is 0.5.
    assert average_precision([(0.9, True), (0.4, False)], n_gt=2) == 0.5


def test_a_close_right_class_matches_and_a_far_one_does_not():
    labels = [
        {"class": "ally", "agent": "viper", "x": 10.0, "y": 10.0},
        {"class": "enemy", "agent": None, "x": 40.0, "y": 40.0},
    ]
    preds = [
        {"class": "ally", "agent": "viper", "x": 11.0, "y": 10.0, "confidence": 0.8},
        {"class": "enemy", "agent": None, "x": 80.0, "y": 80.0, "confidence": 0.7},
    ]
    out = summarise([(preds, labels)], tol_px=5)
    assert out["matched"] == 1
    assert out["labels"] == 2
    assert out["positionPx"] == 1.0
    assert out["idAccuracy"] == 1.0  # the only labelled agent was named correctly
    assert out["ap"] == 0.5
