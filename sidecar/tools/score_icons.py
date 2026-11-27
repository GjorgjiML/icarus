# Icarus Pango addition — Apache-2.0
"""Score agent-icon variants against one real frame and record the winners in the asset cache.

Usage (from sidecar/): uv run python tools/score_icons.py samples/haven
Reads the roster portraits and the teal minimap glyphs at the first round's barrier drop.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from pango_sidecar.pipeline import assets, icons
from pango_sidecar.pipeline import rounds as R
from pango_sidecar.pipeline.frames import iter_crops
from pango_sidecar.pipeline.hud_layout import Rect, layout_for
from pango_sidecar.pipeline.ingest import probe
from pango_sidecar.pipeline.minimap_calibration import ally_cluster


def _one(vod: str, rect: Rect, t: float) -> np.ndarray:
    for _, rgb in iter_crops(vod, rect, 4.0, start_s=t, duration_s=0.3):
        return rgb
    raise RuntimeError(f"no frame at {t} in {vod}")


def _teal_patches(minimap: np.ndarray, scale: float) -> list[np.ndarray]:
    hsv = cv2.cvtColor(minimap, cv2.COLOR_RGB2HSV)
    mask = (
        (hsv[:, :, 0] >= 70) & (hsv[:, :, 0] <= 105) & (hsv[:, :, 1] >= 70) & (hsv[:, :, 2] >= 80)
    ).astype(np.uint8)
    mask = cv2.dilate(mask, np.ones((3, 3), np.uint8))
    count, _, stats, cents = cv2.connectedComponentsWithStats(mask)
    side = round(16 * scale)
    patches = []
    lo, hi = 6 * scale * scale, 180 * scale * scale
    for i in range(1, count):
        area = stats[i, cv2.CC_STAT_AREA]
        if not lo <= area <= hi:
            continue
        cx, cy = cents[i]
        x, y = int(cx) - side // 2, int(cy) - side // 2
        if x < 0 or y < 0 or x + side > minimap.shape[1] or y + side > minimap.shape[0]:
            continue
        patches.append(minimap[y : y + side, x : x + side])
    return patches


def score(sample: Path, key: str = "vod") -> dict:
    match = json.loads((sample / "match.json").read_text(encoding="utf-8-sig"))
    vod = match[key]
    info = probe(vod)
    layout = layout_for(info["width"], info["height"])
    obs = R.obs_from_rows(json.loads((sample / "obs_2fps.json").read_text(encoding="utf-8-sig")))
    rounds, _ = R.assemble(obs, len(obs) * 500)
    buy_end = (rounds[1].vodBuyEndMs or rounds[1].vodStartMs + 30000) / 1000
    scale = info["height"] / 720
    strip = Rect(0, 0, info["width"], round(64 * scale))
    frame = _one(vod, strip, buy_end + 0.4)
    portraits = [frame[r.y : r.y + r.h, r.x : r.x + r.w] for r in layout.roster]
    minimap = _one(vod, layout.minimap, buy_end + 0.4)
    glyphs = _teal_patches(minimap, scale)
    templates = icons.load_templates()
    roster_scores = icons.score_variants(portraits, templates, circle=True)
    glyph_scores = icons.score_variants(glyphs, templates, circle=True) if glyphs else {}
    # A cluster here only confirms the frame still has ally rings. The boxes come from the layout.
    centroid = ally_cluster(minimap, (0, 0, minimap.shape[1], minimap.shape[0]), scale)
    return {
        "roster": icons.best_variant(roster_scores),
        "rosterScores": {k: round(v, 3) for k, v in roster_scores.items()},
        "minimap": icons.best_variant(glyph_scores) if glyph_scores else None,
        "minimapScores": {k: round(v, 3) for k, v in glyph_scores.items()},
        "rosterCrops": len(portraits),
        "minimapGlyphs": len(glyphs),
        "tealCentroid": centroid,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("sample", type=Path)
    ap.add_argument("--key", default="vod")
    args = ap.parse_args()
    result = score(args.sample, args.key)

    # A margin under 0.02 means the variants look alike at this size. The surface then keeps its default.
    def choose(scores: dict, default: str) -> tuple[str, str]:
        if not scores:
            return default, "default"
        ordered = sorted(scores, key=scores.__getitem__, reverse=True)
        if len(ordered) == 1 or scores[ordered[0]] - scores[ordered[1]] < 0.02:
            return default, "margin"
        return ordered[0], "score"

    roster, roster_why = choose(result["rosterScores"], "displayIcon")
    minimap, minimap_why = choose(result["minimapScores"], "minimapPortrait")
    result["roster"], result["minimap"] = roster, minimap
    path = assets.assets_root() / "agents" / "variants.json"
    path.write_text(
        json.dumps(
            {
                "roster": roster,
                "minimap": minimap,
                "reason": {"roster": roster_why, "minimap": minimap_why},
                "scores": {"roster": result["rosterScores"], "minimap": result["minimapScores"]},
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    print(
        json.dumps(
            {k: result[k] for k in ("roster", "rosterScores", "minimap", "minimapScores", "minimapGlyphs")}
        )
    )


if __name__ == "__main__":
    main()
