# Icarus Pango addition — Apache-2.0
"""Each pseudo-label filter rejects on its own, and a clean track passes."""

from pango_train.pseudo import accept


def _ok(**over):
    base = {
        "frames": 6, "speed_cm_s": 400, "inside": True, "agent": "viper", "roster": {"viper", "jett"},
        "copies_on_team": 1, "confidence": 0.8, "conf_min": 0.5,
    }
    base.update(over)
    return accept(**base)


def test_a_clean_track_passes():
    assert _ok() is True


def test_each_filter_rejects():
    assert _ok(frames=4) is False
    assert _ok(speed_cm_s=2000) is False
    assert _ok(inside=False) is False
    assert _ok(agent=None) is False
    assert _ok(agent="omen") is False
    assert _ok(copies_on_team=2) is False
    assert _ok(confidence=0.2) is False
