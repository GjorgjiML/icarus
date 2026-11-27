# Icarus Pango addition — Apache-2.0
"""Synthetic minimap crops. The labels are exact because the markers are drawn here.

A sample is one square crop: a map background, ally rings, enemy rings or triangles, dead crosses, and the
clutter the detector has to ignore (cones, pings, callout text, a circular fade). JPEG recompression stands in
for H.264. The same seed writes the same pixels.

Usage (from sidecar/train, after uv sync): uv run python -m pango_train.synth --n 2000 --seed 1
Images and the manifest go to %LOCALAPPDATA%/IcarusPango/datasets/minimap/v1, outside git.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

CLASSES = ("ally", "enemy", "dead")
# Icon diameter in the crop, from the census: about 11 px at 720p and 17 at 1080p.
DIAMETERS = (11, 17)


def _disk(size: int, radius: float) -> np.ndarray:
    yy, xx = np.ogrid[:size, :size]
    return (xx - (size - 1) / 2) ** 2 + (yy - (size - 1) / 2) ** 2 <= radius**2


def render_background(art_rgba: np.ndarray, size: int, rng: np.random.Generator) -> np.ndarray:
    """Map art, turned a quarter-turn, fitted into a circle on a flat surround. `rng` picks the turn and the tint."""
    k = int(rng.integers(0, 4))
    art = np.rot90(art_rgba, -k)
    alpha = (art[..., 3:] > 16).astype(np.float32)
    comp = art[..., :3].astype(np.float32) * alpha + 46 * (1 - alpha)
    fitted = cv2.resize(comp, (size, size), interpolation=cv2.INTER_AREA)
    tint = rng.uniform(0.85, 1.15, size=3).astype(np.float32)
    fitted = np.clip(fitted * tint, 0, 255)
    fade = _disk(size, size * 0.46).astype(np.float32)
    fade = cv2.GaussianBlur(fade, (0, 0), size * 0.01)
    surround = np.full((size, size, 3), rng.integers(18, 40), np.float32)
    return (fitted * fade[..., None] + surround * (1 - fade[..., None])).astype(np.uint8)


def _sprite(
    icon_rgba: np.ndarray, diameter: int, angle: float, ring: tuple[int, int, int] | None
) -> np.ndarray:
    """RGBA sprite of `diameter` px with an optional ring. `angle` is degrees."""
    side = diameter + 6
    icon = cv2.resize(icon_rgba, (diameter, diameter), interpolation=cv2.INTER_AREA)
    canvas = np.zeros((side, side, 4), np.uint8)
    o = (side - diameter) // 2
    canvas[o : o + diameter, o : o + diameter] = icon
    if ring is not None:
        cv2.circle(canvas, (side // 2, side // 2), diameter // 2, (*ring, 255), 1, lineType=cv2.LINE_AA)
    matrix = cv2.getRotationMatrix2D((side / 2, side / 2), angle, 1.0)
    return cv2.warpAffine(canvas, matrix, (side, side))


def _triangle(diameter: int, color: tuple[int, int, int]) -> np.ndarray:
    side = diameter + 4
    canvas = np.zeros((side, side, 4), np.uint8)
    c, r = side // 2, max(2, diameter // 2)
    pts = np.array([[c, c - r], [c - r, c + r // 2], [c + r, c + r // 2]], np.int32)
    cv2.fillConvexPoly(canvas, pts, (*color, 255))
    return canvas


def _cross(diameter: int, color: tuple[int, int, int]) -> np.ndarray:
    side = diameter + 4
    canvas = np.zeros((side, side, 4), np.uint8)
    c = side // 2
    cv2.line(canvas, (c - diameter // 3, c), (c + diameter // 3, c), (*color, 255), 1, lineType=cv2.LINE_AA)
    cv2.line(canvas, (c, c - diameter // 3), (c, c + diameter // 3), (*color, 255), 1, lineType=cv2.LINE_AA)
    return canvas


def _paste(image: np.ndarray, sprite: np.ndarray, x: float, y: float) -> bool:
    """Alpha-paste `sprite` so its centre is (x, y). False when it falls fully outside."""
    h, w = sprite.shape[:2]
    x0, y0 = round(x - w / 2), round(y - h / 2)
    sx0, sy0 = max(0, -x0), max(0, -y0)
    dx0, dy0 = max(0, x0), max(0, y0)
    tw, th = min(w - sx0, image.shape[1] - dx0), min(h - sy0, image.shape[0] - dy0)
    if tw <= 0 or th <= 0:
        return False
    cut = sprite[sy0 : sy0 + th, sx0 : sx0 + tw]
    alpha = cut[..., 3:4].astype(np.float32) / 255
    dest = image[dy0 : dy0 + th, dx0 : dx0 + tw]
    dest[:] = (cut[..., :3].astype(np.float32) * alpha + dest.astype(np.float32) * (1 - alpha)).astype(
        np.uint8
    )
    return True


def _clutter(image: np.ndarray, rng: np.random.Generator) -> None:
    size = image.shape[0]
    for _ in range(int(rng.integers(0, 4))):
        x, y = int(rng.integers(0, size)), int(rng.integers(0, size))
        color = tuple(int(v) for v in rng.integers(40, 230, size=3))
        if rng.random() < 0.5:
            cv2.circle(image, (x, y), int(rng.integers(4, 14)), color, 1, lineType=cv2.LINE_AA)
        else:
            tip = (x + int(rng.integers(-20, 21)), y + int(rng.integers(-30, 5)))
            cv2.line(image, (x, y), tip, color, 1, lineType=cv2.LINE_AA)
    if rng.random() < 0.7:
        text = rng.choice(["A", "B", "C", "MID", "CT"])
        org = (int(rng.integers(8, size - 30)), int(rng.integers(16, size - 8)))
        cv2.putText(image, str(text), org, cv2.FONT_HERSHEY_SIMPLEX, 0.35, (230, 230, 230), 1, cv2.LINE_AA)


def _degrade(image: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    out = image.astype(np.float32)
    gamma = float(rng.uniform(0.7, 1.4))
    out = 255 * (np.clip(out, 0, 255) / 255) ** gamma
    out *= rng.uniform(0.85, 1.15, size=3).astype(np.float32)
    out += rng.normal(0, rng.uniform(0, 6), out.shape)
    out = np.clip(out, 0, 255).astype(np.uint8)
    if rng.random() < 0.8:
        quality = int(rng.integers(25, 80))
        ok, buf = cv2.imencode(
            ".jpg", cv2.cvtColor(out, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, quality]
        )
        if ok:
            out = cv2.cvtColor(cv2.imdecode(buf, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
    if rng.random() < 0.5:
        k = int(rng.choice([3, 5]))
        out = cv2.GaussianBlur(out, (k, k), 0)
    return out


def make_sample(
    art_rgba: np.ndarray, icons: dict[str, np.ndarray], rng: np.random.Generator, size: int = 320
) -> tuple[np.ndarray, list[dict]]:
    """One crop and its labels. `icons` maps an agent name to an RGBA portrait."""
    image = render_background(art_rgba, size, rng)
    names = list(icons)
    labels = []
    diameter = int(rng.choice(DIAMETERS))
    n = int(rng.integers(4, 11))
    ally = (40, 190, 170)
    enemy = (50, 50, 210)
    for _ in range(n):
        kind = str(rng.choice(CLASSES, p=[0.55, 0.3, 0.15]))
        agent = str(rng.choice(names)) if kind == "ally" or (kind == "enemy" and rng.random() < 0.4) else None
        x, y = float(rng.uniform(size * 0.12, size * 0.88)), float(rng.uniform(size * 0.12, size * 0.88))
        angle = float(rng.uniform(-25, 25))
        if kind == "dead":
            team = "ally" if rng.random() < 0.5 else "enemy"
            sprite = _cross(diameter, ally if team == "ally" else enemy)
        elif kind == "enemy" and agent is None:
            team = "enemy"
            sprite = _triangle(diameter, enemy)
        else:
            team = "ally" if kind == "ally" else "enemy"
            sprite = _sprite(icons[agent], diameter, angle, ally if team == "ally" else enemy)
        if _paste(image, sprite, x, y):
            labels.append(
                {
                    "class": kind,
                    "team": team,
                    "agent": agent,
                    "x": round(x, 2),
                    "y": round(y, 2),
                    "diameter": diameter,
                    "source": "synthetic",
                    "confidence": 1.0,
                }
            )
    _clutter(image, rng)
    return _degrade(image, rng), labels


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def generate(
    out_dir: Path, n: int, seed: int, arts: list[np.ndarray], icons: dict[str, np.ndarray], size: int = 320
) -> dict:
    """Write `n` crops. The manifest records the seed and the hash of every image."""
    out_dir.mkdir(parents=True, exist_ok=True)
    images = out_dir / "images"
    labels = out_dir / "labels"
    images.mkdir(exist_ok=True)
    labels.mkdir(exist_ok=True)
    rng = np.random.default_rng(seed)
    files = []
    for i in range(n):
        art = arts[int(rng.integers(0, len(arts)))]
        image, found = make_sample(art, icons, rng, size)
        name = f"{i:06d}"
        ok, buf = cv2.imencode(".png", cv2.cvtColor(image, cv2.COLOR_RGB2BGR))
        if not ok:
            raise RuntimeError(f"could not encode {name}")
        (images / f"{name}.png").write_bytes(buf.tobytes())
        (labels / f"{name}.json").write_text(json.dumps(found), encoding="utf-8")
        files.append({"image": f"images/{name}.png", "sha256": _sha256(buf.tobytes()), "labels": len(found)})
        if i and i % 500 == 0:
            print(f"{i}/{n}", flush=True)
    manifest = {
        "seed": seed,
        "count": n,
        "size": size,
        "classes": list(CLASSES),
        "agents": sorted(icons),
        "files": files,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return manifest


def main() -> None:
    import os

    from pango_sidecar.pipeline import assets, icons

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--size", type=int, default=320)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--exclude", default="", help="comma-separated map names to leave out, for a held-out test")
    ap.add_argument("--only", default="", help="comma-separated map names to use, for the held-out test")
    ap.add_argument("--extra-bg", type=Path, default=None, help="directory of real median crops to mix in as backgrounds")
    args = ap.parse_args()
    root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    out = args.out or root / "IcarusPango" / "datasets" / "minimap" / "v1"
    variant = icons.chosen_variant("minimap")
    icon_set = {a["name"]: assets.agent_icon(a["name"], variant) for a in assets.agents()}
    excluded = {n.strip().lower() for n in args.exclude.split(",") if n.strip()}
    only = {n.strip().lower() for n in args.only.split(",") if n.strip()}
    names = [n for n in assets.map_names() if (not only or n in only) and n not in excluded]
    if not names:
        raise SystemExit("no maps left after --only and --exclude")
    arts = [assets.map_art(name) for name in names]
    if args.extra_bg is not None:
        for path in sorted(args.extra_bg.glob("*_median.png")):
            bgr = cv2.imread(str(path), cv2.IMREAD_COLOR)
            if bgr is None:
                continue
            rgba = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGBA)
            rgba[..., 3] = 255
            arts.append(rgba)
    manifest = generate(out, args.n, args.seed, arts, icon_set, args.size)
    print(f"wrote {manifest['count']} crops to {out} seed {args.seed} variant {variant} maps {','.join(names)}")


if __name__ == "__main__":
    main()
