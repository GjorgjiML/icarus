# Icarus Pango addition — Apache-2.0
"""Calibrate one VOD's minimap against valorant-api map art and write an overlay plus the residuals.

Usage (from sidecar/): uv run python tools/calibrate_minimap.py samples/haven samples/sunset --keys vod,vod1080p
Outputs land in %LOCALAPPDATA%/IcarusPango/calibration/<sample>_<height>p.jpg and .json.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from pango_sidecar.pipeline import assets
from pango_sidecar.pipeline import minimap_calibration as C
from pango_sidecar.pipeline import rounds as R
from pango_sidecar.pipeline.frames import iter_crops
from pango_sidecar.pipeline.hud_layout import layout_for
from pango_sidecar.pipeline.icarus_projection import cm_to_uv
from pango_sidecar.pipeline.ingest import probe


def _rounds(sample: Path) -> list[R.DetectedRound]:
    obs = R.obs_from_rows(json.loads((sample / "obs_2fps.json").read_text(encoding="utf-8-sig")))
    rounds, _ = R.assemble(obs, len(obs) * 500)
    return rounds


def _grab(vod: str, rect, times: list[float]) -> list[np.ndarray]:
    frames = []
    for t in times:
        for _, rgb in iter_crops(vod, rect, 4.0, start_s=max(0.0, t), duration_s=0.3):
            frames.append(rgb)
            break
    return frames


def calibrate_sample(sample: Path, key: str, out: Path) -> dict:
    match = json.loads((sample / "match.json").read_text(encoding="utf-8-sig"))
    vod = match[key]
    info = probe(vod)
    layout = layout_for(info["width"], info["height"])
    rounds = _rounds(sample)
    times, barrier = [], []
    for rnd in rounds:
        # 18 s into the round is still the buy on these VODs, so the allies are in or at their spawn.
        buy = rnd.vodStartMs / 1000 + 18
        combat = (
            (rnd.vodBuyEndMs if rnd.vodBuyEndMs is not None else rnd.vodStartMs + 30000) + rnd.vodEndMs
        ) / 2000
        times += [buy, combat]
        barrier += [True, False]
    frames = _grab(vod, layout.minimap, times)
    barrier_arr = np.array(barrier[: len(frames)])
    stack = np.stack(frames)
    art = assets.map_art(match["map"])
    map_info = assets.map_info(match["map"])
    spawns = [(c["x"], c["y"]) for c in map_info["callouts"] if "Spawn" in c["name"]]
    result = C.calibrate_frames(stack, art, map_info["transform"], spawns, barrier_arr, info["height"] / 720)
    alignment, median = result.pop("_alignment"), result.pop("_median")
    placed = C.art_gray_placed(art, alignment, median.shape[:2])
    overlay = cv2.addWeighted(median, 0.62, cv2.cvtColor(placed, cv2.COLOR_GRAY2RGB), 0.38, 0)
    for callout in map_info["callouts"]:
        if "Spawn" not in callout["name"]:
            continue
        u, v = cm_to_uv(map_info["transform"], callout["x"], callout["y"], result["axisOrder"])
        px = alignment.crop_point(u * alignment.art_size - 0.5, v * alignment.art_size - 0.5)
        cv2.circle(overlay, (round(px[0]), round(px[1])), 5, (255, 40, 40), 1)
    name = f"{sample.name}_{info['height']}p"
    out.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(
        str(out / f"{name}.jpg"), cv2.cvtColor(overlay, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 85]
    )
    # The raw median is a real background for the synthetic generator. It is a cache, not a label.
    cv2.imwrite(str(out / f"{name}_median.png"), cv2.cvtColor(median, cv2.COLOR_RGB2BGR))
    result.update(
        {
            "vod": Path(vod).name,
            "map": match["map"],
            "width": info["width"],
            "height": info["height"],
            "minimap": [layout.minimap.x, layout.minimap.y, layout.minimap.w, layout.minimap.h],
        }
    )
    (out / f"{name}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    return result


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("samples", nargs="+", type=Path)
    ap.add_argument("--keys", default="vod,vod1080p")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    out = args.out or (assets.assets_root().parent / "calibration")
    for sample in args.samples:
        for key in args.keys.split(","):
            result = calibrate_sample(sample, key, out)
            spawn = result["spawn"]
            print(
                f"{sample.name} {result['height']}p {result['method']} rot {result['rotationCw'] * 90} "
                f"corr {result['edgeCorrelation']} residual {result['residualPx']}px "
                f"inliers {result['featureInliers']} axis {result['axisOrder']} "
                f"spawn {spawn['hits']} hit {spawn['misses']} miss of {spawn['checked']} "
                f"accepted {result['accepted']}",
                flush=True,
            )


if __name__ == "__main__":
    main()
