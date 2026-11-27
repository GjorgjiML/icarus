# Icarus Pango addition — Apache-2.0
"""Filters for pseudo-labels. A detection is kept only when every check passes.

The checks are: the track lasts at least 5 frames, the speed stays under the agent limit, the point is inside
the walkable mask, the agent is on that team's lobby roster, it is the only copy of that agent on the team,
and the confidence is at least the threshold chosen on the synthetic validation set.
"""

from __future__ import annotations

SPEED_MAX_CM_S = 1500.0  # 15 m/s, above a knife run, so a dash can pass and a cross-map jump cannot
MIN_FRAMES = 5


def accept(
    frames: int,
    speed_cm_s: float,
    inside: bool,
    agent: str | None,
    roster: set[str],
    copies_on_team: int,
    confidence: float,
    conf_min: float,
) -> bool:
    if frames < MIN_FRAMES or speed_cm_s > SPEED_MAX_CM_S or not inside:
        return False
    if agent is None or agent not in roster or copies_on_team != 1:
        return False
    return confidence >= conf_min
