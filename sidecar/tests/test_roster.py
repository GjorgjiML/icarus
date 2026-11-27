# Icarus Pango addition — Apache-2.0
"""Roster assignment from portrait crops: unique agents, and a vote across frames."""

from __future__ import annotations

import cv2
import numpy as np

from pango_sidecar.pipeline.roster import assign_unique, read_roster


def _icon(seed: int, size: int = 32) -> np.ndarray:
    rng = np.random.default_rng(seed)
    art = np.zeros((size, size, 4), np.uint8)
    color = rng.integers(40, 230, size=3).tolist()
    cv2.circle(art, (size // 2, size // 2), size // 2 - 2, [*color, 255], -1)
    cv2.rectangle(
        art,
        (rng.integers(6, 12), rng.integers(6, 12)),
        (rng.integers(18, 26), rng.integers(18, 26)),
        [int(c) for c in rng.integers(0, 255, size=3)] + [255],
        -1,
    )
    return art


def test_assignment_is_unique_and_prefers_the_better_total():
    # Slot 0 wants agent 0 strongly. Slot 1 wants agent 0 a little and agent 1 a lot.
    scores = np.array([[0.9, 0.2], [0.5, 0.8]], np.float32)
    assert assign_unique(scores) == [0, 1]
    # Greedy takes slot 0's 0.9 first and leaves slot 1 its 0.1. The swap reaches the better total.
    swapped = np.array([[0.9, 0.8], [0.85, 0.1]], np.float32)
    assert assign_unique(swapped) == [1, 0]


def test_roster_reads_pasted_icons_and_outvotes_one_bad_frame():
    icons = [_icon(i) for i in range(6)]
    names = [f"a{i}" for i in range(6)]
    uuids = [f"u{i}" for i in range(6)]
    order = [2, 0, 4, 1, 5, 3]
    slots = [(8 + i * 20, 6, 16, 16) for i in range(6)]

    def paint(perm: list[int], noise: int) -> np.ndarray:
        frame = np.full((40, 140, 3), 30, np.uint8)
        rng = np.random.default_rng(noise)
        for (x, y, w, h), agent in zip(slots, perm):
            chip = cv2.resize(icons[agent][..., :3], (w, h), interpolation=cv2.INTER_AREA)
            frame[y : y + h, x : x + w] = np.clip(
                chip.astype(np.int16) + rng.integers(-8, 9, chip.shape), 0, 255
            )
        return frame

    frames = [paint(order, i) for i in range(4)]
    frames.append(paint(order[::-1], 9))
    got = read_roster(frames, slots, icons, names, uuids)
    assert [s["agent"] for s in got] == [names[i] for i in order]
    assert [s["team"] for s in got] == ["ally"] * 5 + ["enemy"]
    assert {s["agent"] for s in got} == set(names)
    # Four frames of the five agree, so the vote is 0.8, and a thin margin lowers confidence.
    assert all(s["votes"] == 0.8 for s in got)
    assert all(0 < s["confidence"] <= 0.8 for s in got)
