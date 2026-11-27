# Icarus Pango addition — Apache-2.0
"""Turn CenterNet head maps into detections. NumPy only, so the sidecar never imports torch.

`heatmap`, `offset`, `agent` and `team` are the raw logits for one crop: heatmap is (1, H, W) or (H, W),
offset is (2, H, W), agent is (classes, H, W), team is (3, H, W). A roster, when given, limits the agent
head to those names plus the unknown class.
"""

from __future__ import annotations

import numpy as np

TEAMS = ("ally", "enemy", "dead")


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -40, 40)))


def _local_max(heat: np.ndarray) -> np.ndarray:
    padded = np.pad(heat, 1, constant_values=-1.0)
    keep = np.ones(heat.shape, dtype=bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            keep &= heat >= padded[1 + dy : 1 + dy + heat.shape[0], 1 + dx : 1 + dx + heat.shape[1]]
    return keep


def decode_maps(
    heatmap: np.ndarray,
    offset: np.ndarray,
    agent: np.ndarray,
    team: np.ndarray,
    stride: int,
    agents: list[str],
    conf: float = 0.3,
    roster: set[str] | None = None,
) -> list[dict]:
    heat = _sigmoid(np.asarray(heatmap, np.float32).reshape(-1, heatmap.shape[-2], heatmap.shape[-1])[0])
    off = np.asarray(offset, np.float32).reshape(2, heat.shape[0], heat.shape[1])
    agent_l = np.asarray(agent, np.float32).reshape(-1, heat.shape[0], heat.shape[1])
    team_l = np.asarray(team, np.float32).reshape(3, heat.shape[0], heat.shape[1])
    if roster is not None:
        allowed = np.full(agent_l.shape[0], -1e9, np.float32)
        allowed[-1] = 0.0
        for i, name in enumerate(agents):
            if name in roster:
                allowed[i] = 0.0
        agent_l = agent_l + allowed[:, None, None]
    ys, xs = np.nonzero((heat >= conf) & _local_max(heat))
    found = []
    for y, x in zip(ys.tolist(), xs.tolist(), strict=True):
        agent_i = int(agent_l[:, y, x].argmax())
        team_i = int(team_l[:, y, x].argmax())
        found.append(
            {
                "x": (x + float(off[0, y, x])) * stride,
                "y": (y + float(off[1, y, x])) * stride,
                "class": TEAMS[team_i],
                "agent": None if agent_i >= len(agents) else agents[agent_i],
                "confidence": float(heat[y, x]),
                "source": "cv",
            }
        )
    found.sort(key=lambda row: -row["confidence"])
    return found
