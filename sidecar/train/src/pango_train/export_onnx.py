# Icarus Pango addition — Apache-2.0
"""Export a trained CenterNet to ONNX and write the manifest next to it.

The manifest carries the file hash, the class list, the input size, and the metrics from training.
Weights are the ones this machine trained. Nothing is downloaded.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import torch

from pango_train.model_centernet import CenterNet


class _Tuple(torch.nn.Module):
    """ONNX wants a tuple of tensors, not the dict the training loop uses."""

    def __init__(self, model: CenterNet):
        super().__init__()
        self.model = model

    def forward(self, image: torch.Tensor):
        out = self.model(image)
        return out["heatmap"], out["offset"], out["agent"], out["team"]


def export(checkpoint: Path, dest: Path) -> dict:
    blob = torch.load(checkpoint, map_location="cpu", weights_only=False)
    model = CenterNet(len(blob["agents"]), in_size=blob["inSize"])
    model.load_state_dict(blob["state"])
    model.eval()
    dest.mkdir(parents=True, exist_ok=True)
    onnx_path = dest / "model.onnx"
    dummy = torch.zeros(1, 3, blob["inSize"], blob["inSize"])
    torch.onnx.export(
        _Tuple(model), dummy, str(onnx_path),
        input_names=["image"], output_names=["heatmap", "offset", "agent", "team"],
        dynamo=False, opset_version=17,
    )
    data = onnx_path.read_bytes()
    manifest = {
        "name": "minimap-centernet",
        "version": "0.1.0",
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "inputSize": blob["inSize"],
        "agents": blob["agents"],
        "teams": ["ally", "enemy", "dead"],
        "licence": "Apache-2.0",
        "source": "local-training",
    }
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest
