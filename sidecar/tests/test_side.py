# Icarus Pango addition — Apache-2.0
"""Side from a centroid: near the attacker spawn, between the two, and a user override."""

from pango_sidecar.pipeline.side import apply_user_side, side_from_centroid

ATTACKER = (0.0, 0.0)
DEFENDER = (10000.0, 0.0)


def test_near_the_attacker_spawn_is_attack():
    side, conf = side_from_centroid((500.0, 0.0), ATTACKER, DEFENDER)
    assert side == "attack"
    assert conf > 0.5


def test_the_middle_is_unknown():
    side, conf = side_from_centroid((5000.0, 0.0), ATTACKER, DEFENDER)
    assert side is None
    assert conf == 0.0


def test_a_user_side_overrides_the_camera():
    assert apply_user_side("defense", "attack", 0.9) == ("defense", "user", 1.0)
