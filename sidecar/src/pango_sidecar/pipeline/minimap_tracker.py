# Icarus Pango addition — Apache-2.0
"""Constant-velocity tracks for minimap detections.

Matching is Hungarian on the distance to the predicted point, gated so a detection cannot jump to a far track.
A track with no detection is reported at its prediction for up to 1.5 seconds, at half confidence, and then dropped.
"""

from __future__ import annotations

import numpy as np

FILL_S = 1.5


def hungarian(cost: np.ndarray) -> list[tuple[int, int]]:
    """Minimum-cost assignment. `cost` is rows by columns, rectangular is fine. Unused columns are left out."""
    if cost.size == 0:
        return []
    n, m = cost.shape
    dim = max(n, m)
    big = float(cost.max()) + 1 if cost.size else 0
    square = np.full((dim, dim), big, dtype=np.float64)
    square[:n, :m] = cost
    u = np.zeros(dim + 1)
    v = np.zeros(dim + 1)
    pair_v = np.full(dim + 1, 0)  # column -> row, 1-indexed, 0 is the slack column
    way = np.zeros(dim + 1, dtype=int)
    for row in range(1, dim + 1):
        pair_v[0] = row
        col = 0
        delta = np.full(dim + 1, np.inf)
        used = np.zeros(dim + 1, dtype=bool)
        while True:
            used[col] = True
            current = pair_v[col]
            gap = np.inf
            next_col = 0
            for cand in range(1, dim + 1):
                if used[cand]:
                    continue
                offer = square[current - 1, cand - 1] - u[current] - v[cand]
                if offer < delta[cand]:
                    delta[cand] = offer
                    way[cand] = col
                if delta[cand] < gap:
                    gap = delta[cand]
                    next_col = cand
            for cand in range(dim + 1):
                if used[cand]:
                    u[pair_v[cand]] += gap
                    v[cand] -= gap
                else:
                    delta[cand] -= gap
            col = next_col
            if pair_v[col] == 0:
                break
        while col:
            pair_v[col] = pair_v[way[col]]
            col = way[col]
    pairs = []
    for col in range(1, m + 1):
        row = pair_v[col]
        if 1 <= row <= n:
            pairs.append((row - 1, col - 1))
    return pairs


class Tracker:
    def __init__(self, gate_px: float = 28.0, fill_s: float = FILL_S):
        self.gate_px = gate_px
        self.fill_s = fill_s
        self._tracks: list[dict] = []
        self._next = 1

    def step(self, t_s: float, detections: list[dict]) -> list[dict]:
        predicted = []
        for track in self._tracks:
            dt = t_s - track["t"]
            predicted.append((track["x"] + track["vx"] * dt, track["y"] + track["vy"] * dt))
        cost = np.full((len(self._tracks), max(1, len(detections))), 1e6)
        if detections and self._tracks:
            for i, (px, py) in enumerate(predicted):
                for j, det in enumerate(detections):
                    dist = float(np.hypot(px - det["x"], py - det["y"]))
                    cost[i, j] = dist if dist <= self.gate_px else 1e6
        pairs = hungarian(cost) if self._tracks and detections else []
        pairs = [(i, j) for i, j in pairs if cost[i, j] < 1e5]
        used_tracks = {i for i, _ in pairs}
        used_dets = {j for _, j in pairs}
        for i, j in pairs:
            det = detections[j]
            track = self._tracks[i]
            dt = max(1e-3, t_s - track["t"])
            track["vx"] = 0.5 * track["vx"] + 0.5 * (det["x"] - track["x"]) / dt
            track["vy"] = 0.5 * track["vy"] + 0.5 * (det["y"] - track["y"]) / dt
            track.update(x=det["x"], y=det["y"], t=t_s, seen=t_s, confidence=det["confidence"],
                         agent=det.get("agent") or track.get("agent"), cls=det["class"])
        fresh = []
        for i, track in enumerate(self._tracks):
            if i in used_tracks:
                fresh.append(track)
                continue
            if t_s - track["seen"] <= self.fill_s:
                px, py = predicted[i]
                track.update(x=px, y=py, t=t_s)
                fresh.append(track)
        self._tracks = fresh
        for j, det in enumerate(detections):
            if j in used_dets:
                continue
            self._tracks.append({
                "id": self._next, "x": det["x"], "y": det["y"], "vx": 0.0, "vy": 0.0,
                "t": t_s, "seen": t_s, "confidence": det["confidence"], "agent": det.get("agent"),
                "cls": det["class"],
            })
            self._next += 1
        out = []
        for track in self._tracks:
            filled = track["seen"] != t_s
            out.append({
                "id": track["id"], "x": track["x"], "y": track["y"], "class": track["cls"],
                "agent": track["agent"], "confidence": track["confidence"] * (0.5 if filled else 1.0),
                "source": "cv", "filled": filled,
            })
        return out
