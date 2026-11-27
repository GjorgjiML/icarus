# Icarus Pango addition — Apache-2.0
"""The synthetic generator is a pure function of its seed, and every label is a drawn marker."""

from __future__ import annotations

import json

import cv2
import numpy as np

from pango_train.synth import CLASSES, generate, make_sample


def _art() -> np.ndarray:
    art = np.zeros((48, 48, 4), np.uint8)
    cv2.rectangle(art, (6, 8), (42, 40), (170, 170, 170, 255), -1)
    cv2.line(art, (8, 10), (40, 36), (255, 255, 255, 255), 1)
    return art


def _icons() -> dict[str, np.ndarray]:
    out = {}
    for i, name in enumerate(("viper", "jett")):
        icon = np.zeros((16, 16, 4), np.uint8)
        cv2.circle(icon, (8, 8), 6, (40 + 80 * i, 80, 200 - 60 * i, 255), -1)
        out[name] = icon
    return out


def test_same_seed_writes_the_same_bytes(tmp_path):
    first = generate(tmp_path / "a", 3, 7, [_art()], _icons(), size=64)
    second = generate(tmp_path / "b", 3, 7, [_art()], _icons(), size=64)
    assert first["files"] == second["files"]
    assert (tmp_path / "a" / "images" / "000000.png").read_bytes() == (
        tmp_path / "b" / "images" / "000000.png"
    ).read_bytes()
    other = generate(tmp_path / "c", 3, 8, [_art()], _icons(), size=64)
    assert other["files"][0]["sha256"] != first["files"][0]["sha256"]


def test_labels_are_inside_the_crop_and_carry_source():
    image, labels = make_sample(_art(), _icons(), np.random.default_rng(3), size=64)
    assert image.shape == (64, 64, 3)
    assert labels
    for label in labels:
        assert label["class"] in CLASSES
        assert label["team"] in ("ally", "enemy")
        assert 0 <= label["x"] <= 64 and 0 <= label["y"] <= 64
        assert label["source"] == "synthetic" and label["confidence"] == 1.0
        if label["class"] == "ally":
            assert label["agent"] in _icons()
    text = json.dumps(labels)
    assert "NaN" not in text
