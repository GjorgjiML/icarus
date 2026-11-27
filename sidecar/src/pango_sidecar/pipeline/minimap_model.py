# Icarus Pango addition — Apache-2.0
"""The minimap detector. ONNX Runtime, weights pinned the same way the ASR models are.

The file lives in %LOCALAPPDATA%/IcarusPango/models/minimap/<name>-<version>/. It is the network trained
on this machine. If the hash does not match the pin, the stage refuses to run it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from ..protocol import SidecarError
from .asr import models_root
from .minimap_decode import decode_maps

PIN = {
    "name": "minimap-centernet",
    "version": "0.1.1",
    "sha256": "53985c8de9a8fc83ff290b631808697c559fa7bf8c4a6ed2969b38097ba44fdd",
    "inputSize": 320,
    "stride": 4,
}


def model_dir(root: Path | None = None) -> Path:
    return (root or models_root()) / "minimap" / f"{PIN['name']}-{PIN['version']}"


def model_present(root: Path | None = None) -> bool:
    directory = model_dir(root)
    return (directory / "model.onnx").is_file() and (directory / "manifest.json").is_file()


def load(root: Path | None = None):
    """Returns (session, manifest). Raises SidecarError when the file is missing or the hash does not match."""
    import onnxruntime as ort

    directory = model_dir(root)
    path = directory / "model.onnx"
    manifest_path = directory / "manifest.json"
    if not path.is_file() or not manifest_path.is_file():
        raise SidecarError(
            "NO_MODEL",
            "minimap model is not installed",
            "The minimap model has not been trained on this machine yet.",
        )
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if digest != PIN["sha256"] or digest != manifest.get("sha256"):
        raise SidecarError(
            "MODEL_HASH",
            f"minimap model hash {digest[:12]} does not match the pin",
            "The minimap model file does not match the one this version of Pango expects.",
        )
    providers = ["CPUExecutionProvider"]
    available = ort.get_available_providers()
    if "CUDAExecutionProvider" in available:
        providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
    session = ort.InferenceSession(str(path), providers=providers)
    return session, manifest


def detect(
    session, crop_rgb: np.ndarray, manifest: dict, roster: set[str] | None = None, conf: float = 0.4
) -> list[dict]:
    """Detections in the crop's own pixels. Coordinates are scaled back from the network's input size."""
    size = int(manifest.get("inputSize", PIN["inputSize"]))
    import cv2

    resized = cv2.resize(crop_rgb, (size, size), interpolation=cv2.INTER_AREA)
    image = resized.astype(np.float32).transpose(2, 0, 1)[None] / 255
    heat, offset, agent, team = session.run(None, {"image": image})
    found = decode_maps(
        heat, offset, agent, team, int(PIN["stride"]), list(manifest["agents"]), conf=conf, roster=roster
    )
    scale_x = crop_rgb.shape[1] / size
    scale_y = crop_rgb.shape[0] / size
    for det in found:
        det["x"] *= scale_x
        det["y"] *= scale_y
    return found
