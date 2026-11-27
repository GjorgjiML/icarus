"""Stage 2: HUD regions of interest: the top bar (ally score, round timer, enemy score), the roster portraits beside
it, and the minimap.

Measured on the golden VODs (1280x720 and 1920x1080, default HUD scale; see docs/pango/M1_REPORT.md and
docs/pango/M2_GLYPHS.md). Values are pixels in a 1280x720 reference frame. VALORANT scales its HUD with the frame
height. The top bar and roster are centred, so x maps as `W/2 + (x - 640) * H/720`; the minimap is anchored to the
left edge, so its x maps as `x * H/720`. y is `y * H/720` for both.

A manual override per resolution lives in `%LOCALAPPDATA%/IcarusPango/roi_overrides.json`:
`{"1920x1080": {"top_bar": [x, y, w, h], "ally_score": [...], "timer": [...], "enemy_score": [...],
"minimap": [...]}}`, all in that frame's absolute pixels. Any region left out keeps its measured value.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

REF_W, REF_H = 1280, 720
OVERRIDES_ENV = "PANGO_ROI_OVERRIDES"

# (x, y, w, h) in the 1280x720 reference frame.
REF_ROIS: dict[str, tuple[float, float, float, float]] = {
    "top_bar": (516, 12, 248, 36),
    "ally_score": (528, 22, 42, 22),
    "timer": (610, 17, 60, 28),
    "enemy_score": (710, 22, 46, 22),
    # Square around the minimap circle; holds the map art of every map (Haven art 39..268 x 42..297, Sunset
    # 32..303 x 38..324, measured by tools/census_minimap.py).
    "minimap": (8, 16, 320, 320),
}
LEFT_ANCHORED = {"minimap"}
# Roster portraits in the top bar: 5 allies left of the scores, 5 enemies right, mirrored about x = 640.
ROSTER_X = (312.0, 355.5, 399.0, 442.5, 486.0, 795.0, 838.5, 882.0, 925.5, 969.0)
ROSTER_Y = 30.0
ROSTER_SIZE = 26
# Digit centres and sizes in the reference frame. The timer is a fixed-width "M:SS"; scores are centred on
# their slot whether they have one digit or two.
TIMER_SLOT_X = (625.0, 641.5, 654.0)
TIMER_Y = 31.5
TIMER_DIGIT = (12, 19)  # template w, h
SCORE_CENTER_X = {"ally": 549.0, "enemy": 732.5}
SCORE_Y = 33.5
SCORE_DIGIT = (10, 16)
SCORE_PITCH = 10.5


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int

    def shifted(self, dx: int, dy: int) -> Rect:
        return Rect(self.x - dx, self.y - dy, self.w, self.h)


@dataclass(frozen=True)
class HudLayout:
    width: int
    height: int
    scale: float
    top_bar: Rect  # absolute, what ffmpeg crops
    ally_score: Rect  # the rest are relative to top_bar
    timer: Rect
    enemy_score: Rect
    source: str  # "measured" | "override"
    minimap: Rect = Rect(0, 0, 0, 0)  # absolute
    roster: tuple[Rect, ...] = ()  # absolute, allies 0-4 then enemies 5-9, each left to right

    @property
    def hud_height(self) -> int:
        """Height of the game picture the HUD is drawn for; the frame height unless there are black bars."""
        return round(self.scale * REF_H)

    def x(self, ref_x: float) -> float:
        """Reference x to a position inside the top-bar crop. Digit slots move with an overridden top bar."""
        return (ref_x - REF_ROIS["top_bar"][0]) * self.scale

    def y(self, ref_y: float) -> float:
        return (ref_y - REF_ROIS["top_bar"][1]) * self.scale


def overrides_path() -> Path:
    env = os.environ.get(OVERRIDES_ENV)
    if env:
        return Path(env)
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "IcarusPango" / "roi_overrides.json"


def _scaled(roi: tuple[float, float, float, float], area: Rect, left: bool = False) -> Rect:
    s = area.h / REF_H
    x, y, w, h = roi
    ax = area.x + (x * s if left else area.w / 2 + (x - REF_W / 2) * s)
    return Rect(round(ax), round(area.y + y * s), round(w * s), round(h * s))


def layout_for(width: int, height: int, overrides_file: Path | None = None,
               content: Rect | None = None) -> HudLayout:
    """`content` is the game picture inside black bars (frames.content_rect); the HUD scales with its height."""
    area = content or Rect(0, 0, width, height)
    rects = {name: _scaled(roi, area, name in LEFT_ANCHORED) for name, roi in REF_ROIS.items()}
    half = ROSTER_SIZE / 2
    roster = tuple(_scaled((x - half, ROSTER_Y - half, ROSTER_SIZE, ROSTER_SIZE), area) for x in ROSTER_X)
    source = "measured"
    path = overrides_file or overrides_path()
    if path.is_file():
        entry = json.loads(path.read_text(encoding="utf-8")).get(f"{width}x{height}") or {}
        for name, value in entry.items():
            if name in rects:
                rects[name] = Rect(*(int(v) for v in value))
                source = "override"
    top = rects["top_bar"]
    return HudLayout(
        width=width, height=height, scale=area.h / REF_H, top_bar=top,
        ally_score=rects["ally_score"].shifted(top.x, top.y),
        timer=rects["timer"].shifted(top.x, top.y),
        enemy_score=rects["enemy_score"].shifted(top.x, top.y),
        source=source,
        minimap=rects["minimap"],
        roster=roster,
    )
