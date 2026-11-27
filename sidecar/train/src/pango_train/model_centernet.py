# Icarus Pango addition — Apache-2.0
"""A small CenterNet: one heatmap, a sub-cell offset, an agent head and a team head.

The team head is ally, enemy or dead. The agent head has one extra slot for a marker with no readable portrait.
Stride 4, so a 320 crop is an 80 by 80 grid. Built to land between 1 and 3 million parameters.
"""

from __future__ import annotations

import torch
from torch import nn

TEAMS = ("ally", "enemy", "dead")


class CenterNet(nn.Module):
    def __init__(self, agents: int, in_size: int = 320):
        super().__init__()
        if in_size % 4:
            raise ValueError("in_size must be a multiple of 4")
        self.agents = agents  # not counting the unknown slot
        self.in_size = in_size
        self.stride = 4
        channels = (64, 128, 192, 256)
        layers: list[nn.Module] = []
        prev = 3
        for i, width in enumerate(channels):
            layers += [
                nn.Conv2d(prev, width, 3, stride=2 if i in (1, 2) else 1, padding=1, bias=False),
                nn.BatchNorm2d(width),
                nn.ReLU(inplace=True),
                nn.Conv2d(width, width, 3, padding=1, bias=False),
                nn.BatchNorm2d(width),
                nn.ReLU(inplace=True),
            ]
            prev = width
        self.backbone = nn.Sequential(*layers)
        self.heatmap = nn.Conv2d(prev, 1, 1)
        self.offset = nn.Conv2d(prev, 2, 1)
        self.agent = nn.Conv2d(prev, agents + 1, 1)
        self.team = nn.Conv2d(prev, len(TEAMS), 1)
        nn.init.constant_(self.heatmap.bias, -2.0)  # start sparse, the way CenterNet does

    def forward(self, x: torch.Tensor) -> dict[str, torch.Tensor]:
        feat = self.backbone(x)
        return {
            "heatmap": self.heatmap(feat),
            "offset": self.offset(feat),
            "agent": self.agent(feat),
            "team": self.team(feat),
        }

    def parameter_count(self) -> int:
        return sum(p.numel() for p in self.parameters())
