# Icarus Pango addition â€” Apache-2.0
"""Builds the HUD digit templates in `sidecar/assets/digits/` from a golden VOD (dev-time tool).

  uv run python tools/label_digits.py extract samples/haven       # top-bar frames at 1 fps -> topbar.npz
  uv run python tools/label_digits.py sheets samples/haven        # clusters slot crops -> digits/*.png sheets
  # look at the sheets, write samples/haven/digits/labels.json: {"timer": {"3": 7, ...}, "score": {...}}
  uv run python tools/label_digits.py build samples/haven samples/sunset   # medians per digit -> assets

Cluster ids not in labels.json (junk, spike icon, two-digit scores) are ignored.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pango_sidecar.pipeline import digits
from pango_sidecar.pipeline.frames import iter_crops, white
from pango_sidecar.pipeline.hud_layout import (
    SCORE_CENTER_X,
    SCORE_DIGIT,
    SCORE_Y,
    TIMER_DIGIT,
    TIMER_SLOT_X,
    TIMER_Y,
    layout_for,
)

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "digits"
K = 24


def _match(d: Path) -> dict:
    return json.loads((d / "match.json").read_text(encoding="utf-8-sig"))


def extract(d: Path) -> None:
    m = _match(d)
    layout = layout_for(1280, 720)
    frames, times = [], []
    for t, rgb in iter_crops(m["vod"], layout.top_bar, 1.0):
        frames.append(white(rgb))
        times.append(t)
    np.savez_compressed(d / "topbar.npz", frames=np.stack(frames), times=np.array(times))
    print(f"{len(frames)} frames -> {d / 'topbar.npz'}")


def _crops(d: Path) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    data = np.load(d / "topbar.npz")
    frames, times = data["frames"], data["times"]
    layout = layout_for(1280, 720)
    out: dict[str, list] = {"timer": [], "score": []}
    tags: dict[str, list] = {"timer": [], "score": []}
    for i, f in enumerate(frames):
        for slot, x in enumerate(TIMER_SLOT_X):
            out["timer"].append(digits.cut(f, layout.x(x), layout.y(TIMER_Y), TIMER_DIGIT))
            tags["timer"].append((int(times[i]), slot))
        for side, x in SCORE_CENTER_X.items():
            out["score"].append(digits.cut(f, layout.x(x), layout.y(SCORE_Y), SCORE_DIGIT))
            tags["score"].append((int(times[i]), 0 if side == "ally" else 1))
    return {k: (np.stack(v), np.array(tags[k])) for k, v in out.items()}


def _normalise(crops: np.ndarray) -> np.ndarray:
    flat = crops.reshape(len(crops), -1).astype(np.float32)
    flat -= flat.mean(axis=1, keepdims=True)
    flat /= flat.std(axis=1, keepdims=True) + 1e-3
    return flat


def sheets(d: Path) -> None:
    out_dir = d / "digits"
    out_dir.mkdir(exist_ok=True)
    rng = np.random.default_rng(0)
    for kind, (crops, tags) in _crops(d).items():
        flat = _normalise(crops)
        _, labels, _ = cv2.kmeans(flat, K, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 0.1),
                                  4, cv2.KMEANS_PP_CENTERS)
        labels = labels.ravel()
        np.save(out_dir / f"{kind}_clusters.npy", labels)
        rows = []
        h, w = crops.shape[1:]
        for c in range(K):
            idx = np.flatnonzero(labels == c)
            pick = rng.choice(idx, size=min(16, len(idx)), replace=False) if len(idx) else []
            tiles = [cv2.resize(crops[i], (w * 3, h * 3), interpolation=cv2.INTER_NEAREST) for i in pick]
            tiles += [np.zeros((h * 3, w * 3), np.uint8)] * (16 - len(tiles))
            label = np.zeros((h * 3, 90), np.uint8)
            cv2.putText(label, f"{c}:{len(idx)}", (2, h * 2), cv2.FONT_HERSHEY_SIMPLEX, 0.5, 255, 1)
            rows.append(np.hstack([label, *tiles]))
        cv2.imwrite(str(out_dir / f"{kind}_sheet.png"), np.vstack(rows))
        print(f"{kind}: {len(crops)} crops -> {out_dir / f'{kind}_sheet.png'}")


def build(dirs: list[Path]) -> None:
    per_digit: dict[str, dict[int, list[np.ndarray]]] = {"timer": {}, "score": {}}
    for d in dirs:
        labels = json.loads((d / "digits" / "labels.json").read_text(encoding="utf-8-sig"))
        for kind, (crops, _) in _crops(d).items():
            clusters = np.load(d / "digits" / f"{kind}_clusters.npy")
            for cluster, digit in labels.get(kind, {}).items():
                per_digit[kind].setdefault(int(digit), []).extend(crops[clusters == int(cluster)])
    for kind, groups in per_digit.items():
        target = ASSETS / kind
        target.mkdir(parents=True, exist_ok=True)
        for digit, crops in sorted(groups.items()):
            cv2.imwrite(str(target / f"{digit}.png"), np.median(np.stack(crops), axis=0).astype(np.uint8))
            print(f"{kind} {digit}: {len(crops)} crops")
        missing = sorted(set(range(10)) - set(groups))
        if missing:
            print(f"{kind}: no examples for {missing}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["extract", "sheets", "build"])
    p.add_argument("dirs", nargs="+", type=Path)
    a = p.parse_args()
    if a.command == "build":
        build(a.dirs)
        return
    for d in a.dirs:
        extract(d) if a.command == "extract" else sheets(d)


if __name__ == "__main__":
    main()
