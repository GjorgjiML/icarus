# Icarus Pango addition — Apache-2.0
"""The CenterNet is the size the spec asks for, and a labelled point produces a loss that backpropagates."""

import torch

from pango_train.model_centernet import CenterNet
from pango_train.train import batch_loss


def test_parameter_count_and_grid():
    model = CenterNet(30)
    count = model.parameter_count()
    assert 1_000_000 <= count <= 3_000_000, count
    out = model(torch.zeros(2, 3, 320, 320))
    assert out["heatmap"].shape == (2, 1, 80, 80)
    assert out["offset"].shape == (2, 2, 80, 80)
    assert out["agent"].shape[1] == 31
    assert out["team"].shape[1] == 3


def test_loss_backpropagates():
    model = CenterNet(2, in_size=64)
    image = torch.rand(1, 3, 64, 64)
    labels = [[{"class": "ally", "team": "ally", "agent": "a", "x": 20.0, "y": 30.0, "confidence": 1.0}]]
    loss, _ = batch_loss(model, image, labels, {"a": 0, "b": 1})
    loss.backward()
    assert torch.isfinite(loss)
    assert any(p.grad is not None and p.grad.abs().sum() > 0 for p in model.parameters())
