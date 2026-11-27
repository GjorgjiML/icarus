# Icarus Pango addition — Apache-2.0
"""Which agent-icon variant matches a real glyph.

valorant-api publishes several portraits per agent. The roster and the minimap do not use the same one, so each
surface is scored on its own: for every crop, every agent template of a variant is scaled to the crop and scored
by masked normalized correlation. The variant whose best template, averaged over the crops, wins is the one to
match with. The choice is written to the asset cache by tools/score_icons.py.
"""

from __future__ import annotations

import json

import cv2
import numpy as np

from . import assets

SURFACES = {"roster": "displayIcon", "minimap": "minimapPortrait"}


def _ncc(crop_gray: np.ndarray, template_rgba: np.ndarray, circle: bool = False) -> float:
    gray = cv2.cvtColor(template_rgba[..., :3], cv2.COLOR_RGB2GRAY)
    alpha = template_rgba[..., 3]
    sized = cv2.resize(gray, (crop_gray.shape[1], crop_gray.shape[0]), interpolation=cv2.INTER_AREA)
    mask = cv2.resize(alpha, (crop_gray.shape[1], crop_gray.shape[0]), interpolation=cv2.INTER_AREA) > 20
    if circle:
        yy, xx = np.ogrid[: crop_gray.shape[0], : crop_gray.shape[1]]
        cy, cx = (crop_gray.shape[0] - 1) / 2, (crop_gray.shape[1] - 1) / 2
        radius = 0.46 * min(crop_gray.shape[:2])
        mask = mask & ((xx - cx) ** 2 + (yy - cy) ** 2 <= radius**2)
    if int(mask.sum()) < 8:
        return 0.0
    a = crop_gray[mask].astype(np.float32)
    b = sized[mask].astype(np.float32)
    a -= a.mean()
    b -= b.mean()
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom < 1e-3:
        return 0.0
    return float((a * b).sum() / denom)


def score_variants(
    crops: list[np.ndarray], templates: dict[str, list[np.ndarray]], circle: bool = False
) -> dict[str, float]:
    """`templates` maps a variant name to RGBA icons. Crops are RGB or gray. Returns the mean best score."""
    scores = {}
    for variant, icons in templates.items():
        per_crop = []
        for crop in crops:
            gray = crop if crop.ndim == 2 else cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
            per_crop.append(max(_ncc(gray, icon, circle) for icon in icons))
        scores[variant] = float(np.mean(per_crop)) if per_crop else 0.0
    return scores


def best_variant(scores: dict[str, float]) -> str:
    return max(scores, key=scores.__getitem__)


def load_templates(root=None) -> dict[str, list[np.ndarray]]:
    """Every cached variant, each a list of RGBA icons in agent-name order."""
    out: dict[str, list[np.ndarray]] = {variant: [] for variant in assets.ICON_VARIANTS}
    for agent in assets.agents(root):
        for variant in assets.ICON_VARIANTS:
            try:
                out[variant].append(assets.agent_icon(agent["name"], variant, root))
            except FileNotFoundError:
                continue
    return {variant: icons for variant, icons in out.items() if icons}


def chosen_variant(surface: str, root=None) -> str:
    """The scored variant for `roster` or `minimap`, or the default when nothing has been scored."""
    path = (root or assets.assets_root()) / "agents" / "variants.json"
    if path.is_file():
        saved = json.loads(path.read_text(encoding="utf-8")).get(surface)
        if isinstance(saved, str):
            return saved
    return SURFACES[surface]
