"""Reads the top bar's scores and round timer by template matching (OpenCV normalised cross-correlation).

Templates in `sidecar/assets/digits/{timer,score}/<d>.png` are white-channel crops at 720p, built by
`tools/label_digits.py` from labelled golden-VOD crops. Sets cut natively at other heights live in
`assets/digits/<height>p/{timer,score}/`. A frame uses the set nearest its height, scaled to fit. Every read carries
the match score as its confidence; a slot whose best match is weak reads as unknown rather than as a guess.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .hud_layout import (
    SCORE_CENTER_X,
    SCORE_DIGIT,
    SCORE_PITCH,
    SCORE_Y,
    TIMER_DIGIT,
    TIMER_SLOT_X,
    TIMER_Y,
    HudLayout,
)

ASSETS = Path(__file__).resolve().parents[3] / "assets" / "digits"
BASE_HEIGHT = 720  # the set directly under ASSETS
TIMER_MIN = 0.6
SCORE_MIN = 0.6
SEARCH = 3  # px (at 720p) a digit may sit away from its measured slot


@dataclass(frozen=True)
class Reading:
    value: int | None
    confidence: float


def cut(img: np.ndarray, cx: float, cy: float, size: tuple[int, int], pad: int = 0) -> np.ndarray:
    """The size=(w, h) box centred on (cx, cy), grown by pad on every side, edge-padded at image borders."""
    w, h = size
    x0, y0 = round(cx - w / 2) - pad, round(cy - h / 2) - pad
    x1, y1 = x0 + w + 2 * pad, y0 + h + 2 * pad
    padded = cv2.copyMakeBorder(img, h + pad, h + pad, w + pad, w + pad, cv2.BORDER_REPLICATE)
    ox, oy = w + pad, h + pad
    return padded[y0 + oy:y1 + oy, x0 + ox:x1 + ox]


def template_sets(root: Path = ASSETS) -> dict[int, Path]:
    """Native height -> folder holding its timer/ and score/ templates."""
    sets = {BASE_HEIGHT: root}
    for d in root.glob("*p"):
        if d.name[:-1].isdigit() and (d / "timer").is_dir() and (d / "score").is_dir():
            sets[int(d.name[:-1])] = d
    return sets


def template_set_for(height: int, root: Path = ASSETS) -> tuple[int, Path]:
    """The set whose native height is closest to `height` (by ratio, so 1440p takes 1080p over 720p)."""
    sets = template_sets(root)
    native = min(sets, key=lambda h: abs(math.log(height / h)))
    return native, sets[native]


def templates_version(height: int = BASE_HEIGHT, root: Path = ASSETS) -> str:
    """Short hash of the template files a frame of this height uses, so cached reads are redone when they change."""
    _, folder = template_set_for(height, root)
    digest = hashlib.sha256()
    for f in sorted(folder.glob("*/*.png")):
        digest.update(f"{f.parent.name}/{f.name}".encode())
        digest.update(f.read_bytes())
    return digest.hexdigest()[:16]


def load_templates(kind: str, scale: float = 1.0, root: Path = ASSETS) -> dict[int, np.ndarray]:
    out = {}
    for d in range(10):
        img = cv2.imread(str(root / kind / f"{d}.png"), cv2.IMREAD_GRAYSCALE)
        if img is None:
            continue
        if scale != 1.0:
            img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else
                             cv2.INTER_LINEAR)
        out[d] = img
    if len(out) < 10:
        raise FileNotFoundError(f"digit templates for {kind} are incomplete in {root / kind}")
    return out


def _responses(region: np.ndarray, templates: dict[int, np.ndarray]) -> dict[int, np.ndarray]:
    """Per digit, the best match score at each x (max over y)."""
    out = {}
    for d, tpl in templates.items():
        if region.shape[0] < tpl.shape[0] or region.shape[1] < tpl.shape[1]:
            continue
        r = cv2.matchTemplate(region, tpl, cv2.TM_CCOEFF_NORMED)
        out[d] = np.nan_to_num(r, nan=0.0, posinf=0.0, neginf=0.0).max(axis=0)
    return out


class DigitReader:
    def __init__(self, layout: HudLayout, assets: Path = ASSETS):
        self.layout = layout
        native, folder = template_set_for(layout.hud_height, assets)
        self.template_height = native
        self.timer_tpl = load_templates("timer", layout.hud_height / native, folder)
        self.score_tpl = load_templates("score", layout.hud_height / native, folder)
        self.search = max(1, round(SEARCH * layout.scale))

    def _slot(self, white: np.ndarray, ref_x: float, ref_y: float, size: tuple[int, int],
              templates: dict[int, np.ndarray]) -> tuple[int, float]:
        s = self.layout.scale
        region = cut(white, self.layout.x(ref_x), self.layout.y(ref_y), (round(size[0] * s), round(size[1] * s)),
                     pad=self.search)
        best_d, best = -1, -1.0
        for d, resp in _responses(region, templates).items():
            v = float(resp.max())
            if v > best:
                best_d, best = d, v
        return best_d, best

    def read_timer(self, white: np.ndarray) -> Reading:
        """Seconds shown as M:SS, or None when the timer isn't readable (spike icon, transitions, clutter)."""
        slots = [self._slot(white, x, TIMER_Y, TIMER_DIGIT, self.timer_tpl) for x in TIMER_SLOT_X]
        conf = min(c for _, c in slots)
        (m, _), (tens, _), (ones, _) = slots
        if conf < TIMER_MIN or m > 2 or tens > 5:
            return Reading(None, max(conf, 0.0))
        return Reading(m * 60 + tens * 10 + ones, conf)

    def read_score(self, white: np.ndarray, side: str) -> Reading:
        """A one- or two-digit score centred on its slot, or None."""
        s = self.layout.scale
        w = SCORE_DIGIT[0] * s
        pitch = SCORE_PITCH * s
        center = self.layout.x(SCORE_CENTER_X[side])
        span = round(2 * pitch + w + 2 * self.search)
        region = cut(white, center, self.layout.y(SCORE_Y), (span, round(SCORE_DIGIT[1] * s)), pad=self.search)
        left = center - region.shape[1] / 2  # region x -> top-bar x
        cands: list[tuple[float, int, float]] = []
        for d, resp in _responses(region, self.score_tpl).items():
            tw = self.score_tpl[d].shape[1]
            for x in range(len(resp)):
                v = resp[x]
                if v >= SCORE_MIN and v == resp[max(0, x - 2):x + 3].max():
                    cands.append((float(v), d, left + x + tw / 2))
        cands.sort(reverse=True)
        picked: list[tuple[float, int, float]] = []
        for c in cands:
            if all(abs(c[2] - p[2]) >= 0.6 * w for p in picked):
                picked.append(c)
            if len(picked) == 2:
                break
        tol = max(1.5, 0.3 * w)
        if len(picked) == 2 and abs(picked[0][2] - picked[1][2]) <= 1.5 * pitch:
            a, b = sorted(picked, key=lambda p: p[2])
            if abs((a[2] + b[2]) / 2 - center) <= tol and a[1] != 0:
                return Reading(a[1] * 10 + b[1], min(a[0], b[0]))
        if picked and abs(picked[0][2] - center) <= tol:
            return Reading(picked[0][1], picked[0][0])
        return Reading(None, picked[0][0] if picked else 0.0)
