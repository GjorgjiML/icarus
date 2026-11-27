# Icarus Pango addition — Apache-2.0
"""One hand-placed peak decodes to the offset centre, and a roster mask hides every other agent."""

import numpy as np

from pango_sidecar.pipeline.minimap_decode import decode_maps


def _maps():
    heat = np.full((1, 4, 4), -8, np.float32)
    heat[0, 1, 2] = 6
    offset = np.zeros((2, 4, 4), np.float32)
    offset[0, 1, 2] = 0.5
    offset[1, 1, 2] = 0.25
    agent = np.full((3, 4, 4), -4, np.float32)
    agent[0, 1, 2] = 5  # viper
    agent[2, 1, 2] = 0  # unknown beats jett once viper is masked
    team = np.full((3, 4, 4), -4, np.float32)
    team[0, 1, 2] = 5  # ally
    return heat, offset, agent, team


def test_a_peak_lands_on_the_offset_centre():
    found = decode_maps(*_maps(), stride=4, agents=["viper", "jett"])
    assert len(found) == 1
    assert found[0]["x"] == 10  # (2 + 0.5) * 4
    assert found[0]["y"] == 5  # (1 + 0.25) * 4
    assert found[0]["agent"] == "viper"
    assert found[0]["class"] == "ally"
    assert found[0]["source"] == "cv"


def test_roster_mask_drops_an_agent_that_is_not_playing():
    found = decode_maps(*_maps(), stride=4, agents=["viper", "jett"], roster={"jett"})
    assert found[0]["agent"] is None
