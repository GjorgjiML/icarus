# Icarus Pango addition — Apache-2.0
"""Which side the watched team is on, from where the allies stand at barrier drop.

The allies' median point is compared with the two spawn callouts. The nearer spawn wins when it is at least
20 m closer. Otherwise the round is left unknown. A user-supplied side is kept and marked as coming from the user.
"""

from __future__ import annotations

import math

GAP_CM = 2000.0


def side_from_centroid(
    point: tuple[float, float] | None,
    attacker: tuple[float, float],
    defender: tuple[float, float],
) -> tuple[str | None, float]:
    """Returns (attack or defense or None, confidence). Confidence is 0 when the point sits between the spawns."""
    if point is None:
        return None, 0.0
    da = math.hypot(point[0] - attacker[0], point[1] - attacker[1])
    dd = math.hypot(point[0] - defender[0], point[1] - defender[1])
    if abs(da - dd) < GAP_CM:
        return None, 0.0
    chosen = "attack" if da < dd else "defense"
    confidence = min(1.0, abs(da - dd) / (GAP_CM * 4))
    return chosen, round(confidence, 3)


def apply_user_side(user: str | None, inferred: str | None, confidence: float) -> tuple[str | None, str | None, float]:
    """A side the user typed wins. Otherwise the inferred side is tagged cv."""
    if user in ("attack", "defense"):
        return user, "user", 1.0
    if inferred is None:
        return None, None, 0.0
    return inferred, "cv", confidence
