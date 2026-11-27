# Icarus Pango addition — Apache-2.0
"""Tracker cases worked out by hand: a one-frame gap is filled, a long gap is dropped, and a crossing keeps its ids."""

import numpy as np

from pango_sidecar.pipeline.minimap_tracker import Tracker, hungarian


def test_hungarian_takes_the_cheap_diagonal():
    cost = np.array([[1.0, 9.0], [8.0, 1.0]])
    assert sorted(hungarian(cost)) == [(0, 0), (1, 1)]


def test_hungarian_takes_the_swap_when_it_is_cheaper():
    cost = np.array([[5.0, 1.0], [1.0, 5.0]])
    assert sorted(hungarian(cost)) == [(0, 1), (1, 0)]


def test_a_short_gap_is_filled_and_a_long_one_is_dropped():
    tracker = Tracker(fill_s=0.4)
    det = {"x": 10.0, "y": 10.0, "class": "ally", "agent": "viper", "confidence": 0.8}
    tracker.step(0.0, [det])
    filled = tracker.step(0.2, [])
    assert filled[0]["filled"] is True
    assert filled[0]["confidence"] == 0.4
    assert tracker.step(1.0, []) == []


def test_crossing_tracks_keep_their_ids():
    tracker = Tracker(gate_px=15)
    left = {"class": "ally", "agent": "viper", "confidence": 0.9}
    right = {"class": "enemy", "agent": "jett", "confidence": 0.9}
    frames = [
        (0.0, [{**left, "x": 0, "y": 0}, {**right, "x": 30, "y": 0}]),
        (0.1, [{**left, "x": 10, "y": 0}, {**right, "x": 20, "y": 0}]),
        (0.2, [{**left, "x": 20, "y": 0}, {**right, "x": 10, "y": 0}]),
        (0.3, [{**left, "x": 30, "y": 0}, {**right, "x": 0, "y": 0}]),
    ]
    last = []
    for t, dets in frames:
        last = tracker.step(t, dets)
    by_agent = {row["agent"]: row for row in last}
    assert by_agent["viper"]["x"] == 30
    assert by_agent["jett"]["x"] == 0
    assert by_agent["viper"]["id"] != by_agent["jett"]["id"]
