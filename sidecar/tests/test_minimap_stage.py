# Icarus Pango addition — Apache-2.0
"""A crop pixel goes through the same UV helper the calibration uses, and allies on the attacker spawn are attack."""

import numpy as np

from pango_sidecar.pipeline import assets
from pango_sidecar.pipeline.icarus_projection import uv_to_cm
from pango_sidecar.pipeline.minimap import apply_sides, point_to_cm
from pango_sidecar.pipeline.minimap_calibration import Alignment


def test_a_crop_pixel_uses_the_calibrated_uv():
    matrix = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    alignment = Alignment(0, matrix, matrix, 100, 1.0, 0.0, 0, "test")
    transform = {"xMultiplier": 0.01, "yMultiplier": -0.01, "xScalarToAdd": 0.0, "yScalarToAdd": 0.0}
    assert point_to_cm(10, 20, alignment, transform, "api") == uv_to_cm(
        transform, *alignment.uv(10, 20), "api"
    )


def test_allies_standing_on_the_attacker_spawn_are_attack():
    if not assets.available():
        return
    info = assets.map_info("haven")
    attacker = next(c for c in info["callouts"] if "Attacker" in c["name"] and "Spawn" in c["name"])
    rounds = [{"index": 0, "vodStartMs": 0, "vodBuyEndMs": 1000, "vodEndMs": 5000}]
    players = [{"subject": "pango:1", "team": "Blue"}]
    samples = [{"subject": "pango:1", "ms": 1000, "x": attacker["x"], "y": attacker["y"]} for _ in range(3)]
    apply_sides(rounds, samples, players, "haven")
    assert rounds[0]["side"] == "attack"
    assert rounds[0]["sideSource"] == "cv"


def test_a_user_side_is_left_alone():
    if not assets.available():
        return
    info = assets.map_info("haven")
    attacker = next(c for c in info["callouts"] if "Attacker" in c["name"] and "Spawn" in c["name"])
    rounds = [
        {
            "index": 0,
            "vodStartMs": 0,
            "vodBuyEndMs": 1000,
            "vodEndMs": 5000,
            "side": "defense",
            "sideSource": "user",
        }
    ]
    players = [{"subject": "pango:1", "team": "Blue"}]
    samples = [{"subject": "pango:1", "ms": 1000, "x": attacker["x"], "y": attacker["y"]} for _ in range(3)]
    apply_sides(rounds, samples, players, "haven")
    assert rounds[0]["side"] == "defense"
    assert rounds[0]["sideSource"] == "user"
