# Icarus Pango addition — Apache-2.0
"""Automatic minimap census (M2a A0): what the minimap shows in a VOD, measured from frames, no clicking.

For each VOD it samples frames across every round (buy start, barrier drop, combat, round end, after the end), then:
- finds the static map art from the per-pixel temporal median absolute deviation (the game world behind the minimap
  moves, the map art doesn't), and its bounding box in 1280x720 reference pixels;
- flags frames where the minimap isn't drawn (low correlation with the median inside the static mask);
- registers the first-half median to the second-half median (ECC, affine) to check for rotation or zoom;
- finds markers as blobs that differ from the median, sorts them by dominant colour, and writes one contact sheet per
  colour cluster.

Usage (from sidecar/): uv run python tools/census_minimap.py samples/haven samples/sunset --out ../docs/pango/m2_glyphs
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import cv2
import numpy as np

from pango_sidecar.pipeline import rounds as R
from pango_sidecar.pipeline.frames import iter_crops
from pango_sidecar.pipeline.hud_layout import REF_H, Rect
from pango_sidecar.pipeline.ingest import probe

HUE_CLUSTERS = [  # OpenCV hue 0..180
    ("red", (0, 8)), ("orange", (9, 22)), ("yellow", (23, 35)), ("green", (36, 74)), ("teal", (75, 97)),
    ("blue", (98, 130)), ("magenta", (131, 164)), ("red", (165, 180)),
]
ICON_REF_PX = 12.5  # agent icon diameter at 720p, measured by eye on golden frames; the census reports the real one
PRESENT_EDGE_CORR = 0.5


def load_rounds(sample: Path) -> list[R.DetectedRound]:
    obs = R.obs_from_rows(json.loads((sample / "obs_2fps.json").read_text(encoding="utf-8-sig")))
    rounds, _ = R.assemble(obs, len(obs) * 500)
    return rounds


def sample_times(rounds: list[R.DetectedRound], combat: int = 8) -> list[tuple[float, str]]:
    out = []
    for r in rounds:
        bd = r.vodBuyEndMs or r.vodStartMs + 30000
        out.append(((r.vodStartMs + 5000) / 1000, "buy"))
        out.append(((bd + 2000) / 1000, "barrier"))
        span = r.vodEndMs - bd
        out += [((bd + span * (k + 1) / (combat + 1)) / 1000, "combat") for k in range(combat)]
        out.append(((r.vodEndMs - 1500) / 1000, "end"))
        out.append(((r.vodEndMs + 2500) / 1000, "after"))
    return out


def grab(vod: str, rect: Rect, times: list[tuple[float, str]]) -> tuple[np.ndarray, list[str]]:
    frames, phases = [], []
    for t, phase in times:
        for _, rgb in iter_crops(vod, rect, 2.0, start_s=t, duration_s=0.5):
            frames.append(rgb)
            phases.append(phase)
            break
    return np.stack(frames), phases


def static_mask(frames: np.ndarray, present: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    gray = frames[present].astype(np.int16).mean(axis=3)
    med = np.median(gray, axis=0)
    mad = np.median(np.abs(gray - med), axis=0)
    mask = (mad < 6).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask)
    if n <= 1:
        return np.zeros_like(mask, bool), med
    biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return lab == biggest, med


def _edges(gray: np.ndarray) -> np.ndarray:
    g = cv2.GaussianBlur(gray.astype(np.float32), (3, 3), 0)
    return cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))


def presence(frames: np.ndarray, mask: np.ndarray, med: np.ndarray) -> np.ndarray:
    """Edge correlation with the median inside the map art: the white wall outlines stay put while vision shading,
    flashes and the world behind change."""
    region = cv2.dilate(mask.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    ref = _edges(med)[region]
    ref = ref - ref.mean()
    out = []
    for f in frames:
        v = _edges(f.astype(np.float32).mean(axis=2))[region]
        v = v - v.mean()
        out.append(float((v * ref).sum() / (np.linalg.norm(v) * np.linalg.norm(ref) + 1e-6)))
    return np.array(out)


def ecc_affine(a: np.ndarray, b: np.ndarray, mask: np.ndarray) -> tuple[float, float, float, float]:
    """Rotation (deg), scale, dx, dy that maps b onto a."""
    warp = np.eye(2, 3, dtype=np.float32)
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6)
    _, warp = cv2.findTransformECC(a.astype(np.float32), b.astype(np.float32), warp, cv2.MOTION_AFFINE, crit,
                                   mask.astype(np.uint8), 5)
    scale = math.sqrt(abs(np.linalg.det(warp[:, :2])))
    rot = math.degrees(math.atan2(warp[1, 0], warp[0, 0]))
    return rot, scale, float(warp[0, 2]), float(warp[1, 2])


def cluster_of(patch_rgb: np.ndarray, blob: np.ndarray) -> str:
    hsv = cv2.cvtColor(patch_rgb, cv2.COLOR_RGB2HSV)
    px = hsv[blob]
    sat = px[(px[:, 1] > 90) & (px[:, 2] > 90)]
    if len(sat) >= max(4, 0.15 * len(px)):
        hist = np.bincount(sat[:, 0], minlength=181)
        h = int(np.argmax(np.convolve(hist, np.ones(5), "same")))
        return next(name for name, (lo, hi) in HUE_CLUSTERS if lo <= h <= hi)
    if len(px) == 0:
        return "grey"
    v = px[:, 2].mean()
    return "white" if v > 170 else "dark" if v < 90 else "grey"


def markers(frames: np.ndarray, present: np.ndarray, med_rgb: np.ndarray, region: np.ndarray, scale: float):
    d = ICON_REF_PX * scale
    lo, hi = 0.25 * d * d, 4.0 * d * d
    found: dict[str, list[tuple[np.ndarray, float, int]]] = {}
    for i in np.flatnonzero(present):
        f = frames[i]
        diff = np.abs(f.astype(np.int16) - med_rgb.astype(np.int16)).max(axis=2)
        m = ((diff > 45) & region).astype(np.uint8)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
        n, lab, stats, cents = cv2.connectedComponentsWithStats(m)
        for k in range(1, n):
            area = stats[k, cv2.CC_STAT_AREA]
            if not lo <= area <= hi:
                continue
            cx, cy = cents[k]
            r = round(d)
            x0, y0 = int(cx) - r, int(cy) - r
            if x0 < 0 or y0 < 0 or x0 + 2 * r > f.shape[1] or y0 + 2 * r > f.shape[0]:
                continue
            patch = f[y0:y0 + 2 * r, x0:x0 + 2 * r]
            blob = lab[y0:y0 + 2 * r, x0:x0 + 2 * r] == k
            found.setdefault(cluster_of(patch, blob), []).append((patch, float(area), int(i)))
    return found


def sheet(patches: list[np.ndarray], zoom: int, cols: int = 12) -> np.ndarray:
    tiles = [cv2.resize(p, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_NEAREST) for p in patches]
    h, w = tiles[0].shape[:2]
    while len(tiles) % cols:
        tiles.append(np.zeros((h, w, 3), np.uint8))
    rows = [np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)]
    return cv2.cvtColor(np.vstack(rows), cv2.COLOR_RGB2BGR)


def census(sample: Path, key: str, out: Path) -> dict:
    match = json.loads((sample / "match.json").read_text(encoding="utf-8-sig"))
    vod = match[key]
    info = probe(vod)
    w, h = info["width"], info["height"]
    s = h / REF_H
    corner = Rect(0, 0, round(420 * s), round(400 * s))
    times = sample_times(load_rounds(sample))
    frames, phases = grab(vod, corner, times)
    present = np.ones(len(frames), bool)
    for _ in range(3):
        mask, med = static_mask(frames, present)
        corr = presence(frames, mask, med)
        present = corr > PRESENT_EDGE_CORR
    ys, xs = np.nonzero(mask)
    bbox = [int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)]
    med_rgb = np.median(frames[present], axis=0).astype(np.uint8)
    half = len(frames) // 2
    first = np.median(frames[:half][present[:half]].mean(axis=3), axis=0)
    second = np.median(frames[half:][present[half:]].mean(axis=3), axis=0)
    rot, scl, dx, dy = ecc_affine(first, second, mask)
    region = cv2.dilate(mask.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    found = markers(frames, present, med_rgb, region, s)
    name = f"{sample.name}_{h}p"
    out.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out / f"{name}_median.png"), cv2.cvtColor(med_rgb, cv2.COLOR_RGB2BGR))
    zoom = 4 if h <= 720 else 3
    clusters = {}
    for cname, items in sorted(found.items(), key=lambda kv: -len(kv[1])):
        step = max(1, len(items) // 36)
        cv2.imwrite(str(out / f"{name}_{cname}.png"), sheet([p for p, _, _ in items[::step][:36]], zoom))
        clusters[cname] = {"count": len(items), "medianArea": float(np.median([a for _, a, _ in items])),
                           "framesWith": len({i for _, _, i in items})}
    by_phase = {ph: float(np.mean([p for p, q in zip(present, phases) if q == ph])) for ph in sorted(set(phases))}
    return {
        "vod": Path(vod).name, "size": [w, h], "frames": len(frames),
        "mapArtBboxPx": bbox, "mapArtBboxRef720": [round(v / s, 1) for v in bbox],
        "minimapPresentByPhase": by_phase,
        "halvesRegistration": {"rotationDeg": round(rot, 3), "scale": round(scl, 4), "dx": round(dx, 2),
                               "dy": round(dy, 2)},
        "clusters": clusters,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("samples", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, default=Path("census"))
    ap.add_argument("--keys", default="vod,vod1080p")
    args = ap.parse_args()
    report = []
    for sample in args.samples:
        for key in args.keys.split(","):
            r = census(sample, key, args.out)
            print(json.dumps(r), flush=True)
            report.append(r)
    (args.out / "census.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
