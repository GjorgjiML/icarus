# Icarus Pango addition — Apache-2.0
"""Digit reader on top-bar crops (white channel) from the two golden VODs, labelled by eye. The 1080p crops are the
same frames as the 720p ones, cut from the 1080p recording of each match."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from pango_sidecar.pipeline import hud_layout
from pango_sidecar.pipeline.digits import (
    ASSETS,
    DigitReader,
    cut,
    load_templates,
    template_set_for,
    templates_version,
)
from pango_sidecar.pipeline.hud_layout import layout_for

FIXTURES = {720: Path(__file__).parent / "fixtures" / "topbar", 1080: Path(__file__).parent / "fixtures" / "topbar1080"}
NO_OVERRIDES = Path(__file__).parent / "fixtures" / "no_overrides.json"

# file: (ally, enemy, timer seconds); None = not readable on that frame
CASES = {
    "haven_100.png": (0, 0, 97),
    "haven_1080.png": (2, 7, 93),
    "haven_140.png": (None, 0, None),  # spike icon; ally score washed out by the sky
    "haven_1520.png": (None, 10, 93),  # ally "3" too faint to trust
    "haven_2470.png": (8, 15, 94),
    "sunset_1300.png": (2, 9, 26),
    "sunset_2430.png": (10, 11, 20),
    "sunset_2690.png": (10, 13, 87),
    "sunset_2715.png": (None, None, None),  # match end screen
    "sunset_5.png": (0, 0, 10),
}


READERS = {h: DigitReader(layout_for(round(h * 16 / 9), h, NO_OVERRIDES)) for h in FIXTURES}


@pytest.mark.parametrize("height", sorted(FIXTURES))
@pytest.mark.parametrize("name", sorted(CASES))
def test_reads_golden_crops(name: str, height: int):
    reader = READERS[height]
    img = cv2.imread(str(FIXTURES[height] / name), cv2.IMREAD_GRAYSCALE)
    top = reader.layout.top_bar
    assert img is not None and img.shape == (top.h, top.w)
    ally, enemy, timer = CASES[name]
    got = (reader.read_score(img, "ally"), reader.read_score(img, "enemy"), reader.read_timer(img))
    assert tuple(r.value for r in got) == (ally, enemy, timer)
    for r in got:
        assert 0.0 <= r.confidence <= 1.0
        if r.value is not None:
            assert r.confidence >= 0.6


def test_templates_are_complete_and_scale():
    for kind, size in (("timer", hud_layout.TIMER_DIGIT), ("score", hud_layout.SCORE_DIGIT)):
        tpl = load_templates(kind)
        assert sorted(tpl) == list(range(10))
        assert all(abs(t.shape[1] - size[0]) <= 2 and abs(t.shape[0] - size[1]) <= 2 for t in tpl.values())
        big = load_templates(kind, 1.5)
        assert big[0].shape[0] == round(tpl[0].shape[0] * 1.5)
        native = load_templates(kind, 1.0, ASSETS / "1080p")
        assert sorted(native) == list(range(10))
        assert all(abs(t.shape[1] - size[0] * 1.5) <= 2 and abs(t.shape[0] - size[1] * 1.5) <= 2
                   for t in native.values())


def test_each_height_uses_the_nearest_template_set():
    assert template_set_for(720) == (720, ASSETS)
    assert template_set_for(480)[0] == 720
    assert template_set_for(1080) == (1080, ASSETS / "1080p")
    assert template_set_for(1440)[0] == 1080
    assert template_set_for(2160)[0] == 1080
    assert READERS[1080].template_height == 1080
    assert templates_version(720) != templates_version(1080)


def test_cut_pads_at_the_border():
    img = np.arange(100, dtype=np.uint8).reshape(10, 10)
    box = cut(img, 0, 0, (4, 4), pad=1)
    assert box.shape == (6, 6)
    assert box[-1, -1] == img[2, 2]


def test_layout_scales_from_720p():
    lay = layout_for(2560, 1440, NO_OVERRIDES)
    assert lay.scale == 2.0
    assert lay.timer.w == 2 * hud_layout.REF_ROIS["timer"][2]
    assert lay.x(hud_layout.SCORE_CENTER_X["ally"]) == 2 * (549.0 - 516)
    wide = layout_for(3440, 1440, NO_OVERRIDES)  # 21:9 keeps the HUD centred
    assert wide.top_bar.x == round(3440 / 2 + (hud_layout.REF_ROIS["top_bar"][0] - 640) * 2)


def test_minimap_is_left_anchored_and_roster_is_centred():
    lay = layout_for(1920, 1080, NO_OVERRIDES)
    assert lay.minimap == hud_layout.Rect(12, 24, 480, 480)
    wide = layout_for(3440, 1440, NO_OVERRIDES)
    assert (wide.minimap.x, wide.minimap.w) == (16, 640)  # stays at the left edge on 21:9
    assert len(lay.roster) == 10
    centres = [r.x + r.w / 2 for r in layout_for(1280, 720, NO_OVERRIDES).roster]
    assert all(abs((640 - a) - (b - 640)) <= 2 for a, b in zip(centres[:5], reversed(centres[5:])))  # px rounding
    assert wide.roster[0].x == round(3440 / 2 + (hud_layout.ROSTER_X[0] - 13 - 640) * 2)


def test_roi_override_file(tmp_path: Path):
    f = tmp_path / "roi_overrides.json"
    f.write_text('{"1280x720": {"top_bar": [520, 14, 248, 36]}}', encoding="utf-8")
    lay = layout_for(1280, 720, f)
    assert (lay.top_bar.x, lay.top_bar.y) == (520, 14)
    assert lay.source == "override"
    assert layout_for(1920, 1080, f).source != "override"
