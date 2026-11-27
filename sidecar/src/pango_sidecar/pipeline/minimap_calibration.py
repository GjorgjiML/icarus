# Icarus Pango addition — Apache-2.0
"""Fit a VOD's minimap crop to valorant-api map art, then to game centimetres.

The map art and the in-game minimap share an outline but not a palette, and Haven's art is turned 90 degrees
relative to the minimap. Alignment tries all four quarter turns, places the art's opaque box on the static map
box (the part of the crop that does not move across frames), and keeps an ORB or ECC adjustment only when it
raises the edge correlation and leaves the scale near 1. This OpenCV build has no AKAZE.

Game centimetres use the valorant-api minimap transform. The axis order is the one where the buy-phase ally
cluster is within 50 m of one spawn and clearly nearer it than the other. `accepted` is true only when that
holds for at least 90% of conclusive rounds, at least 8 rounds are conclusive hits, and the art edges sit on
the minimap edges. A round with no cluster, or one parked between the two spawns, is inconclusive.

Coordinates: `crop_to_art` maps a pixel of the minimap crop (hud_layout.minimap) to a pixel of the square map art.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from .icarus_projection import AxisOrder, cm_to_uv, uv_to_cm

SPAWN_NEAR_CM = 5000.0  # 50 m: the spawn room out to the barrier, where a buy-phase cluster stands
SPAWN_GAP_CM = 2000.0  # the cluster has to be clearly nearer one spawn than the other
MIN_HIT_RATE = 0.9
MIN_HITS = 8
MIN_EDGE_CORR = 0.2
MAX_RESIDUAL_PX_AT_720 = 12.0


@dataclass
class Alignment:
    """Crop pixel -> original map-art pixel."""

    rotation_cw: int
    crop_to_art: np.ndarray  # 2x3 float64
    art_to_crop: np.ndarray  # 2x3, the inverse
    art_size: int
    edge_correlation: float
    residual_px: float
    feature_inliers: int
    method: str

    def art_point(self, x: float, y: float) -> tuple[float, float]:
        h = self.crop_to_art
        return float(h[0, 0] * x + h[0, 1] * y + h[0, 2]), float(h[1, 0] * x + h[1, 1] * y + h[1, 2])

    def crop_point(self, art_x: float, art_y: float) -> tuple[float, float]:
        h = self.art_to_crop
        return (
            float(h[0, 0] * art_x + h[0, 1] * art_y + h[0, 2]),
            float(h[1, 0] * art_x + h[1, 1] * art_y + h[1, 2]),
        )

    def uv(self, x: float, y: float) -> tuple[float, float]:
        ax, ay = self.art_point(x, y)
        return (ax + 0.5) / self.art_size, (ay + 0.5) / self.art_size


def _as3(h: np.ndarray) -> np.ndarray:
    m = np.eye(3)
    m[:2] = h
    return m


def _rot_ccw(k: int, n: int) -> np.ndarray:
    """Maps a pixel of the art rotated k quarter-turns clockwise back to the original art."""
    step = np.array([[0.0, 1.0, 0.0], [-1.0, 0.0, n - 1.0], [0.0, 0.0, 1.0]])
    m = np.eye(3)
    for _ in range(k % 4):
        m = step @ m
    return m


def _compose_crop_to_art(placement: np.ndarray, k: int, n: int) -> tuple[np.ndarray, np.ndarray]:
    """placement maps rotated-art pixels onto the crop. Returns crop->art and art->crop, each 2x3."""
    crop_from_rot = _as3(placement)
    art_from_rot = _rot_ccw(k, n)
    crop_to_art = (art_from_rot @ np.linalg.inv(crop_from_rot))[:2]
    art_to_crop = cv2.invertAffineTransform(crop_to_art.astype(np.float64))
    return crop_to_art, art_to_crop


def content_bbox(mask: np.ndarray) -> tuple[int, int, int, int] | None:
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)


def _bbox_affine(
    src: tuple[float, float, float, float], dst: tuple[float, float, float, float]
) -> np.ndarray:
    sx, sy, sw, sh = src
    dx, dy, dw, dh = dst
    return np.array([[dw / sw, 0.0, dx - sx * dw / sw], [0.0, dh / sh, dy - sy * dh / sh]], np.float64)


def _canny(gray: np.ndarray) -> np.ndarray:
    return cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), 30, 100)


def _edges(gray: np.ndarray) -> np.ndarray:
    return cv2.dilate(_canny(gray), np.ones((3, 3), np.uint8))


def _corr(a: np.ndarray, b: np.ndarray, mask: np.ndarray) -> float:
    m = mask.astype(bool)
    if int(m.sum()) < 20:
        return 0.0
    aa = a[m].astype(np.float32)
    bb = b[m].astype(np.float32)
    aa -= aa.mean()
    bb -= bb.mean()
    denom = float(np.linalg.norm(aa) * np.linalg.norm(bb))
    return float((aa * bb).sum() / denom) if denom > 1e-3 else 0.0


def _residual_px(game_edges: np.ndarray, art_edges: np.ndarray, mask: np.ndarray) -> float:
    inside = (mask > 0) & (game_edges > 0)
    if int(inside.sum()) < 20:
        return float("inf")
    dist = cv2.distanceTransform(255 - art_edges, cv2.DIST_L2, 3)
    return float(np.median(dist[inside]))


def _sane(h: np.ndarray) -> bool:
    det = float(np.linalg.det(h[:2, :2]))
    shift = math.hypot(float(h[0, 2]), float(h[1, 2]))
    return 0.85 <= det <= 1.18 and shift <= 24


def _feature_adjust(
    placed_edges: np.ndarray, game_edges: np.ndarray, mask: np.ndarray
) -> tuple[np.ndarray, int] | None:
    """Affine mapping placed-art pixels to game pixels. ORB only: this OpenCV build has no AKAZE."""
    best: tuple[np.ndarray, int] | None = None
    detectors: list[tuple[Any, int]] = [(cv2.ORB_create(2000), cv2.NORM_HAMMING)]
    region = mask.astype(np.uint8) * 255
    for detector, norm in detectors:
        keys_a, desc_a = detector.detectAndCompute(placed_edges, region)
        keys_b, desc_b = detector.detectAndCompute(game_edges, region)
        if desc_a is None or desc_b is None or len(keys_a) < 8 or len(keys_b) < 8:
            continue
        try:
            pairs = cv2.BFMatcher(norm, crossCheck=True).match(desc_a, desc_b)
        except cv2.error:
            continue
        if len(pairs) < 12:
            continue
        pairs = sorted(pairs, key=lambda m: m.distance)[:250]
        src = np.float32([keys_a[m.queryIdx].pt for m in pairs])
        dst = np.float32([keys_b[m.trainIdx].pt for m in pairs])
        affine, inliers = cv2.estimateAffine2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=3.0)
        if affine is None or inliers is None:
            continue
        count = int(inliers.sum())
        if count < 12 or not _sane(affine):
            continue
        if best is None or count > best[1]:
            best = (affine.astype(np.float64), count)
        if count >= 30:
            break
    return best


def align_art(median_rgb: np.ndarray, art_rgba: np.ndarray, bbox: tuple[int, int, int, int]) -> Alignment:
    """Place `art_rgba` onto `median_rgb`. `bbox` is the static map in crop pixels (x, y, w, h)."""
    if art_rgba.shape[0] != art_rgba.shape[1]:
        raise ValueError(f"map art must be square, got {art_rgba.shape}")
    n = int(art_rgba.shape[0])
    gray = cv2.cvtColor(median_rgb, cv2.COLOR_RGB2GRAY) if median_rgb.ndim == 3 else median_rgb
    alpha = art_rgba[..., 3] > 16
    flat = art_rgba[..., :3].astype(np.float32)
    cover = (alpha[..., None]).astype(np.float32)
    comp = (flat * cover + 40.0 * (1.0 - cover)).astype(np.uint8)
    comp_gray = cv2.cvtColor(comp, cv2.COLOR_RGB2GRAY)
    game_edges = _edges(gray)
    best: Alignment | None = None
    for k in range(4):
        rotated = np.rot90(comp_gray, -k)
        rot_alpha = np.rot90(alpha, -k)
        box = content_bbox(rot_alpha)
        if box is None:
            continue
        placement = _bbox_affine(tuple(float(v) for v in box), tuple(float(v) for v in bbox))
        placed = cv2.warpAffine(
            rotated,
            placement.astype(np.float32),
            (gray.shape[1], gray.shape[0]),
            flags=cv2.INTER_LINEAR,
            borderValue=40,
        )
        placed_mask = cv2.warpAffine(
            rot_alpha.astype(np.uint8),
            placement.astype(np.float32),
            (gray.shape[1], gray.shape[0]),
            flags=cv2.INTER_NEAREST,
        )
        placed_edges = _edges(placed)
        region = placed_mask > 0
        corr = _corr(game_edges, placed_edges, region)
        residual = _residual_px(_canny(gray), _canny(placed), placed_mask)
        method = "bbox"
        inliers = 0
        used = placement
        adjust = _feature_adjust(placed_edges, game_edges, placed_mask)
        if adjust is not None:
            feature, count = adjust
            trial = cv2.warpAffine(
                placed, feature.astype(np.float32), (gray.shape[1], gray.shape[0]), borderValue=40
            )
            trial_edges = _edges(trial)
            trial_mask = cv2.warpAffine(
                placed_mask,
                feature.astype(np.float32),
                (gray.shape[1], gray.shape[0]),
                flags=cv2.INTER_NEAREST,
            )
            trial_corr = _corr(game_edges, trial_edges, trial_mask > 0)
            if trial_corr >= corr and count >= 20:
                used = (_as3(feature) @ _as3(placement))[:2]
                corr, residual = trial_corr, _residual_px(_canny(gray), _canny(trial), trial_mask)
                method, inliers = "bbox+features", count
        warp = np.eye(2, 3, dtype=np.float32)
        try:
            _, warp = cv2.findTransformECC(
                _edges(gray).astype(np.float32),
                _edges(
                    cv2.warpAffine(
                        rotated, used.astype(np.float32), (gray.shape[1], gray.shape[0]), borderValue=40
                    )
                ).astype(np.float32),
                warp,
                cv2.MOTION_AFFINE,
                (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-5),
                None,
                5,
            )
        except cv2.error:
            warp = np.eye(2, 3, dtype=np.float32)
        if _sane(warp):
            placed_now = cv2.warpAffine(
                rotated, used.astype(np.float32), (gray.shape[1], gray.shape[0]), borderValue=40
            )
            trial = cv2.warpAffine(placed_now, warp, (gray.shape[1], gray.shape[0]), borderValue=40)
            trial_edges = _edges(trial)
            trial_mask = cv2.warpAffine(
                rot_alpha.astype(np.uint8),
                (_as3(warp) @ _as3(used))[:2].astype(np.float32),
                (gray.shape[1], gray.shape[0]),
                flags=cv2.INTER_NEAREST,
            )
            trial_corr = _corr(game_edges, trial_edges, trial_mask > 0)
            if trial_corr > corr + 0.01:
                used = (_as3(warp.astype(np.float64)) @ _as3(used))[:2]
                corr, residual = trial_corr, _residual_px(_canny(gray), _canny(trial), trial_mask)
                method = method + "+ecc"
        crop_to_art, art_to_crop = _compose_crop_to_art(used, k, n)
        cand = Alignment(k, crop_to_art, art_to_crop, n, corr, residual, inliers, method)
        if best is None or cand.edge_correlation > best.edge_correlation:
            best = cand
    if best is None:
        raise ValueError("map art has no opaque pixels")
    return best


def static_bbox(frames: np.ndarray) -> tuple[np.ndarray, tuple[int, int, int, int], np.ndarray]:
    """Median RGB, the static map box, and the present-frame mask. `frames` is N x H x W x 3 RGB."""
    present = np.ones(len(frames), bool)
    mask = np.zeros(frames.shape[1:3], bool)
    med_gray = np.zeros(frames.shape[1:3], np.float32)
    for _ in range(3):
        gray = frames[present].astype(np.int16).mean(axis=3)
        med_gray = np.median(gray, axis=0)
        mad = np.median(np.abs(gray - med_gray), axis=0)
        raw = (mad < 6).astype(np.uint8)
        raw = cv2.morphologyEx(raw, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        count, labels, stats, _ = cv2.connectedComponentsWithStats(raw)
        if count <= 1:
            break
        biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        mask = labels == biggest
        ref = _edges(med_gray.astype(np.uint8))[mask]
        ref = ref.astype(np.float32) - ref.mean()
        norm = float(np.linalg.norm(ref)) + 1e-6
        scores = []
        for frame in frames:
            edges = _edges(cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY))[mask].astype(np.float32)
            edges -= edges.mean()
            denom = float(np.linalg.norm(edges) * norm)
            scores.append(float((edges * ref).sum() / denom) if denom > 1e-3 else 0.0)
        present = np.array(scores) > 0.5
        if int(present.sum()) < 3:
            present = np.ones(len(frames), bool)
            break
    median = np.median(frames[present], axis=0).astype(np.uint8)
    box = content_bbox(mask)
    if box is None:
        raise ValueError("no static map art in these frames")
    return median, box, present


def art_gray_placed(art_rgba: np.ndarray, alignment: Alignment, shape: tuple[int, int]) -> np.ndarray:
    """The art warped into a crop of size shape (h, w), for overlays."""
    alpha = (art_rgba[..., 3:] > 16).astype(np.float32)
    comp = (art_rgba[..., :3].astype(np.float32) * alpha + 40.0 * (1.0 - alpha)).astype(np.uint8)
    original = cv2.cvtColor(comp, cv2.COLOR_RGB2GRAY)
    return cv2.warpAffine(
        original, alignment.art_to_crop.astype(np.float32), (shape[1], shape[0]), borderValue=40
    )


def ally_cluster(
    rgb: np.ndarray, bbox: tuple[int, int, int, int], scale: float
) -> tuple[float, float] | None:
    """Median of the icon-sized teal blobs inside the map box. None with fewer than three, so a vision cone
    or the portrait outside the map cannot move the cluster."""
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    teal = (
        (hsv[:, :, 0] >= 70) & (hsv[:, :, 0] <= 105) & (hsv[:, :, 1] >= 80) & (hsv[:, :, 2] >= 100)
    ).astype(np.uint8)
    teal = cv2.morphologyEx(teal, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    count, _, stats, cents = cv2.connectedComponentsWithStats(teal)
    lo, hi = 10 * scale * scale, 180 * scale * scale
    x0, y0, w, h = bbox
    pts = []
    for i in range(1, count):
        if not lo <= stats[i, cv2.CC_STAT_AREA] <= hi:
            continue
        cx, cy = float(cents[i][0]), float(cents[i][1])
        if x0 <= cx <= x0 + w and y0 <= cy <= y0 + h:
            pts.append((cx, cy))
    if len(pts) < 3:
        return None
    return float(np.median([p[0] for p in pts])), float(np.median([p[1] for p in pts]))


def spawn_verdict(point: tuple[float, float], spawns_cm: list[tuple[float, float]]) -> str:
    """`hit` when the point is within 50 m of one spawn and at least 20 m nearer it than the other.
    `inconclusive` when the two spawns are about equally close. Otherwise `miss`."""
    if len(spawns_cm) < 2:
        return "inconclusive"
    near, far = sorted(math.hypot(point[0] - sx, point[1] - sy) for sx, sy in spawns_cm)[:2]
    if far - near < SPAWN_GAP_CM:
        return "inconclusive"
    return "hit" if near <= SPAWN_NEAR_CM else "miss"


def choose_axis_order(
    uvs: list[tuple[float, float]],
    transform: dict,
    spawns_cm: list[tuple[float, float]],
    orders: tuple[AxisOrder, ...] = ("api", "swapped"),
) -> tuple[AxisOrder, float, int, int]:
    """The axis order with more spawn hits. Equal hits keep the earlier order, and `api` is first.
    Returns order, hit rate, hits, misses."""
    best: tuple[int, float, AxisOrder, int] | None = None
    for order in orders:
        verdicts = [spawn_verdict(uv_to_cm(transform, u, v, order), spawns_cm) for u, v in uvs]
        hits, misses = verdicts.count("hit"), verdicts.count("miss")
        conclusive = hits + misses
        rate = hits / conclusive if conclusive else 0.0
        if best is None or hits > best[0]:
            best = (hits, rate, order, misses)
    assert best is not None
    return best[2], best[1], best[0], best[3]


def spawns_on_map(
    alignment: Alignment,
    transform: dict,
    spawns_cm: list[tuple[float, float]],
    bbox: tuple[int, int, int, int],
    order: AxisOrder,
    margin: float = 2,
) -> bool:
    """Both spawn callouts project inside the drawn map. An order that puts one off the art is the wrong one."""
    x, y, w, h = bbox
    for sx, sy in spawns_cm:
        u, v = cm_to_uv(transform, sx, sy, order)
        px, py = alignment.crop_point(u * alignment.art_size - 0.5, v * alignment.art_size - 0.5)
        if not (x - margin <= px <= x + w + margin and y - margin <= py <= y + h + margin):
            return False
    return True


def region_mask(shape: tuple[int, int], bbox: tuple[int, int, int, int]) -> np.ndarray:
    mask = np.zeros(shape, bool)
    x, y, w, h = bbox
    mask[max(0, y) : y + h, max(0, x) : x + w] = True
    return mask


def calibrate_frames(
    frames: np.ndarray,
    art_rgba: np.ndarray,
    transform: dict,
    spawns_cm: list[tuple[float, float]],
    barrier: np.ndarray,
    scale: float = 1.0,
) -> dict[str, Any]:
    """`barrier` marks the buy-phase frames the spawn check uses. Every frame feeds the median."""
    median, bbox, present = static_bbox(frames)
    alignment = align_art(median, art_rgba, bbox)
    uvs = []
    for frame in frames[barrier & present]:
        cluster = ally_cluster(frame, bbox, scale)
        if cluster is not None:
            uvs.append(alignment.uv(*cluster))
    on_map = tuple(
        order for order in ("api", "swapped") if spawns_on_map(alignment, transform, spawns_cm, bbox, order)
    )
    if uvs:
        order, rate, hits, misses = choose_axis_order(uvs, transform, spawns_cm, on_map or ("api", "swapped"))
    else:
        order, rate, hits, misses = (on_map[0] if on_map else "api"), 0.0, 0, 0
    residual_limit = MAX_RESIDUAL_PX_AT_720 * scale
    accepted = (
        rate >= MIN_HIT_RATE
        and hits >= MIN_HITS
        and alignment.edge_correlation >= MIN_EDGE_CORR
        and alignment.residual_px <= residual_limit
    )
    return {
        "rotationCw": alignment.rotation_cw,
        "cropToArt": [float(v) for v in alignment.crop_to_art.reshape(-1)],
        "artSize": alignment.art_size,
        "mapBbox": list(bbox),
        "edgeCorrelation": round(alignment.edge_correlation, 4),
        "residualPx": None if math.isinf(alignment.residual_px) else round(alignment.residual_px, 2),
        "featureInliers": alignment.feature_inliers,
        "method": alignment.method,
        "axisOrder": order,
        "spawn": {
            "nearCm": SPAWN_NEAR_CM,
            "gapCm": SPAWN_GAP_CM,
            "checked": len(uvs),
            "hits": hits,
            "misses": misses,
            "hitRate": round(rate, 4),
        },
        "frames": len(frames),
        "framesUsed": int(present.sum()),
        "accepted": bool(accepted),
        "source": "cv",
        "confidence": round(rate if uvs else alignment.edge_correlation, 4),
        "_alignment": alignment,
        "_median": median,
    }
