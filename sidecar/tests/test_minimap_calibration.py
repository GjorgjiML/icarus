# Icarus Pango addition — Apache-2.0
"""Minimap alignment recovers a known placement, and the spawn check picks the axis order that puts players in spawn."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from pango_sidecar.pipeline import assets
from pango_sidecar.pipeline import icarus_projection as P
from pango_sidecar.pipeline import minimap_calibration as C

FIXTURE = Path(__file__).parent / "fixtures" / "projection_parity.json"


def _art() -> np.ndarray:
    art = np.zeros((128, 128, 4), np.uint8)
    cv2.rectangle(art, (8, 16), (118, 110), (190, 190, 190, 255), -1)
    cv2.rectangle(art, (18, 28), (48, 70), (30, 30, 30, 255), -1)
    cv2.line(art, (12, 24), (100, 96), (255, 255, 255, 255), 3)
    cv2.circle(art, (96, 36), 10, (120, 120, 120, 255), -1)
    return art


def _paint(
    art: np.ndarray, k: int, dst: tuple[int, int, int, int], canvas: int = 220
) -> tuple[np.ndarray, np.ndarray]:
    alpha = art[..., 3] > 16
    comp = (art[..., :3].astype(np.float32) * alpha[..., None] + 40 * (1 - alpha[..., None])).astype(np.uint8)
    rotated = np.rot90(comp, -k)
    rot_alpha = np.rot90(alpha, -k)
    box = C.content_bbox(rot_alpha)
    assert box is not None
    placement = C._bbox_affine(tuple(float(v) for v in box), tuple(float(v) for v in dst))
    image = cv2.warpAffine(rotated, placement.astype(np.float32), (canvas, canvas), borderValue=40)
    truth, _ = C._compose_crop_to_art(placement, k, art.shape[0])
    return image, truth


@pytest.mark.parametrize("k", [0, 1, 2, 3])
def test_alignment_recovers_a_known_placement(k: int):
    art = _art()
    dst = (36, 28, 100, 84)
    image, truth = _paint(art, k, dst)
    found = C.align_art(image, art, dst)
    assert found.rotation_cw == k
    assert found.edge_correlation > 0.5
    assert found.residual_px < 3
    for x, y in ((dst[0] + 10, dst[1] + 12), (dst[0] + 70, dst[1] + 40), (dst[0] + 40, dst[1] + 60)):
        got = found.art_point(x, y)
        exp = (
            truth[0, 0] * x + truth[0, 1] * y + truth[0, 2],
            truth[1, 0] * x + truth[1, 1] * y + truth[1, 2],
        )
        assert abs(got[0] - exp[0]) < 2.5 and abs(got[1] - exp[1]) < 2.5


def test_static_bbox_is_the_part_that_does_not_move():
    frames = []
    for i in range(8):
        frame = np.full((48, 48, 3), (i * 30) % 255, np.uint8)
        frame[12:34, 9:31] = (160, 160, 160)
        frame[18:20, 12:28] = (255, 255, 255)
        frames.append(frame)
    _, box, present = C.static_bbox(np.stack(frames))
    assert present.all()
    assert abs(box[0] - 9) <= 2 and abs(box[1] - 12) <= 2
    assert abs(box[2] - 22) <= 4 and abs(box[3] - 22) <= 4


def test_spawn_check_picks_the_axis_order():
    transform = {
        "xMultiplier": 7.5e-05,
        "yMultiplier": -7.5e-05,
        "xScalarToAdd": 1.09345,
        "yScalarToAdd": 0.642728,
    }
    spawns = [(0.0, 0.0), (10000.0, 0.0)]
    assert C.spawn_verdict((2000.0, 0.0), spawns) == "hit"
    assert C.spawn_verdict((5000.0, 0.0), spawns) == "inconclusive"
    assert C.spawn_verdict((0.0, 8000.0), spawns) == "miss"
    real = [(1741.0, -2642.0), (2946.0, -12714.0)]
    for order in ("api", "swapped"):
        spots = [
            (x + dx, y + dy)
            for x, y in real
            for dx, dy in ((400, -300), (-200, 500), (800, 100), (100, -800))
        ]
        uvs = [P.cm_to_uv(transform, x, y, order) for x, y in spots]
        chosen, rate, hits, misses = C.choose_axis_order(uvs, transform, real)
        assert chosen == order
        assert hits == 8 and misses == 0 and rate == 1.0


def test_a_spawn_projected_off_the_map_rejects_that_axis_order():
    ident = np.eye(2, 3)
    alignment = C.Alignment(0, ident, ident.copy(), 100, 1.0, 0.0, 0, "bbox")
    transform = {"xMultiplier": 0.01, "yMultiplier": -0.01, "xScalarToAdd": 0.0, "yScalarToAdd": 0.0}
    # api maps (x, y) cm to pixel (y*0.01*100 - 0.5, x*-0.01*100 - 0.5).
    inside = [(-50.5, 50.5), (-40.5, 40.5)]
    outside = [(-50.5, 50.5), (-400.0, 40.5)]
    box = (10, 10, 80, 80)
    assert C.spawns_on_map(alignment, transform, inside, box, "api")
    assert not C.spawns_on_map(alignment, transform, outside, box, "api")


def test_ally_cluster_uses_rings_inside_the_map_and_ignores_grey():
    rgb = np.full((80, 80, 3), 140, np.uint8)
    for x, y in ((20, 30), (28, 34), (24, 40)):
        rgb[y : y + 4, x : x + 4] = (20, 180, 170)  # saturated teal, OpenCV hue ~85
    rgb[2:6, 70:74] = (20, 180, 170)  # outside the map box
    got = C.ally_cluster(rgb, (10, 10, 50, 50), 1.0)
    assert got is not None
    assert abs(got[0] - 25.5) < 2 and abs(got[1] - 35.5) < 2
    assert C.ally_cluster(np.full((80, 80, 3), 140, np.uint8), (10, 10, 50, 50), 1.0) is None


def test_projection_fixture_matches_this_code():
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for case in data["cases"]:
        world = P.cm_to_world(case["map"], *case["cm"])
        uv_world = P.uv_to_world(case["map"], *case["uv"])
        assert world == pytest.approx(case["world"], abs=1e-6)
        assert uv_world == pytest.approx(case["uvWorld"], abs=1e-6)


@pytest.mark.skipif(not assets.available(), reason="asset cache not fetched")
def test_callouts_agree_between_the_two_icarus_projections():
    for name in assets.map_names():
        info = assets.map_info(name)
        for callout in info["callouts"]:
            direct = P.cm_to_world(name, callout["x"], callout["y"])
            via_uv = P.uv_to_world(name, *P.cm_to_uv(info["transform"], callout["x"], callout["y"]))
            assert direct == pytest.approx(via_uv, abs=1e-6)


def test_icon_variant_scores_the_portrait_it_was_cut_from():
    from pango_sidecar.pipeline.icons import best_variant, score_variants

    face = np.zeros((32, 32, 4), np.uint8)
    cv2.circle(face, (16, 16), 12, (220, 180, 40, 255), -1)
    cv2.rectangle(face, (10, 8), (14, 12), (20, 20, 20, 255), -1)
    other = np.zeros((32, 32, 4), np.uint8)
    cv2.rectangle(other, (4, 4), (28, 28), (20, 20, 20, 255), -1)
    crop = cv2.resize(face[..., :3], (18, 18), interpolation=cv2.INTER_AREA)
    scores = score_variants([crop], {"kept": [face], "other": [other]})
    assert best_variant(scores) == "kept"
    assert scores["kept"] > scores["other"]
