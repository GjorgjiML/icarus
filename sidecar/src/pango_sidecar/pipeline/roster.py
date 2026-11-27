# Icarus Pango addition — Apache-2.0
"""Read the ten lobby agents from the top-bar portraits.

Each slot is scored against every cached agent icon (masked normalized correlation inside the portrait circle).
Scores are averaged over the frames given, then assigned so that an agent appears on a team at most once.
Slot 0-4 are the allies, left of the score, and 5-9 the enemies. Confidence is the share of frames that
already ranked that agent first, scaled down when the score is close to the next agent.
"""

from __future__ import annotations

import cv2
import numpy as np

from .icons import _ncc


def score_frame(
    frame: np.ndarray, slots: list[tuple[int, int, int, int]], templates: list[np.ndarray]
) -> np.ndarray:
    """slots x agents. A slot that falls outside the frame scores 0."""
    out = np.zeros((len(slots), len(templates)), np.float32)
    h, w = frame.shape[:2]
    for s, (x, y, sw, sh) in enumerate(slots):
        if x < 0 or y < 0 or x + sw > w or y + sh > h or sw < 4 or sh < 4:
            continue
        crop = frame[y : y + sh, x : x + sw]
        gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY) if crop.ndim == 3 else crop
        for a, icon in enumerate(templates):
            out[s, a] = _ncc(gray, icon, circle=True)
    return out


def assign_unique(scores: np.ndarray) -> list[int]:
    """One agent per slot. Greedy by score, then swaps that raise the total."""
    n_slots, n_agents = scores.shape
    order = sorted(((scores[s, a], s, a) for s in range(n_slots) for a in range(n_agents)), reverse=True)
    chosen = [-1] * n_slots
    used: set[int] = set()
    for _, s, a in order:
        if chosen[s] >= 0 or a in used:
            continue
        chosen[s] = a
        used.add(a)
        if len(used) == n_slots:
            break
    improved = True
    while improved:
        improved = False
        for i in range(n_slots):
            for j in range(i + 1, n_slots):
                ai, aj = chosen[i], chosen[j]
                if scores[i, aj] + scores[j, ai] > scores[i, ai] + scores[j, aj] + 1e-9:
                    chosen[i], chosen[j] = aj, ai
                    improved = True
    return chosen


def read_roster(
    frames: list[np.ndarray],
    slots: list[tuple[int, int, int, int]],
    templates: list[np.ndarray],
    names: list[str],
    uuids: list[str],
) -> list[dict]:
    per_frame = [score_frame(frame, slots, templates) for frame in frames]
    mean = np.mean(per_frame, axis=0) if per_frame else np.zeros((len(slots), len(templates)))
    assigned = assign_unique(mean)
    slots_out = []
    n_frames = max(1, len(per_frame))
    for s, agent in enumerate(assigned):
        votes = sum(int(np.argmax(frame[s])) == agent for frame in per_frame) / n_frames if per_frame else 0.0
        others = [mean[s, a] for a in range(len(templates)) if a != agent]
        margin = float(mean[s, agent] - max(others)) if others else float(mean[s, agent])
        confidence = round(float(votes * min(1.0, max(0.0, margin / 0.12))), 4)
        slots_out.append(
            {
                "slot": s,
                "team": "ally" if s < 5 else "enemy",
                "agent": names[agent],
                "uuid": uuids[agent],
                "score": round(float(mean[s, agent]), 4),
                "margin": round(margin, 4),
                "votes": round(votes, 4),
                "confidence": confidence,
                "source": "cv",
            }
        )
    return slots_out
