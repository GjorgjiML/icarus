# Icarus Pango addition — Apache-2.0
"""Measure the saved CenterNet: held-out scores, speed, ONNX parity, and a few real minimap frames.

The real frames are a look, not a score. The numbers that count are the held-out synthetic ones.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import cv2
import numpy as np
import torch
from pango_sidecar.pipeline.minimap_decode import decode_maps

from pango_train.export_onnx import export
from pango_train.metrics import summarise
from pango_train.model_centernet import CenterNet
from pango_train.train import Crops


def _roster_scores(model: CenterNet, data: Crops, device: torch.device) -> dict:
    model.eval()
    frames = []
    loader = torch.utils.data.DataLoader(data, batch_size=16, shuffle=False, collate_fn=_collate)
    with torch.no_grad():
        for images, labels in loader:
            batch = torch.stack(images).to(device)
            out = model(batch)
            for b, labs in enumerate(labels):
                roster = {lab["agent"] for lab in labs if lab.get("agent")}
                preds = decode_maps(
                    out["heatmap"][b].detach().float().cpu().numpy(),
                    out["offset"][b].detach().float().cpu().numpy(),
                    out["agent"][b].detach().float().cpu().numpy(),
                    out["team"][b].detach().float().cpu().numpy(),
                    model.stride, data.agents, roster=roster,
                )
                frames.append((preds, labs))
    return summarise(frames, tol_px=0.02 * model.in_size)


def _collate(batch):
    images, labels = zip(*batch, strict=True)
    return list(images), list(labels)


def _speed(model: CenterNet, device: torch.device, batch: int, runs: int) -> float:
    model.to(device).eval()
    images = torch.rand(batch, 3, model.in_size, model.in_size, device=device)
    with torch.no_grad():
        for _ in range(5):
            model(images)
        if device.type == "cuda":
            torch.cuda.synchronize()
        start = time.perf_counter()
        for _ in range(runs):
            model(images)
        if device.type == "cuda":
            torch.cuda.synchronize()
    return (time.perf_counter() - start) / runs / batch * 1000


def _parity(model: CenterNet, onnx_path: Path) -> float:
    import onnxruntime as ort

    image = torch.rand(1, 3, model.in_size, model.in_size)
    with torch.no_grad():
        heat, off, agent, team = model.cpu().eval()(image).values()
    session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    got = session.run(None, {"image": image.numpy()})
    return max(float(np.max(np.abs(a.numpy() - b))) for a, b in zip((heat, off, agent, team), got, strict=True))


def main() -> None:
    import os

    local = Path(os.environ["LOCALAPPDATA"]) / "IcarusPango"
    ckpt = local / "models" / "minimap" / "centernet-0.1.0"
    data = Crops(local / "datasets" / "minimap" / "v1-holdout")
    blob = torch.load(ckpt / "model.pt", map_location="cpu", weights_only=False)
    model = CenterNet(len(blob["agents"]), in_size=blob["inSize"])
    model.load_state_dict(blob["state"])
    device = torch.device("cuda")
    model.to(device)
    roster = _roster_scores(model, data, device)
    gpu_ms = _speed(model, device, batch=16, runs=30)
    cpu_ms = _speed(model, torch.device("cpu"), batch=1, runs=20)
    manifest = export(ckpt / "model.pt", ckpt)
    gap = _parity(model, ckpt / "model.onnx")
    report = {
        "heldOutRoster": roster,
        "msPerCropGpu": round(gpu_ms, 3),
        "msPerCropCpu": round(cpu_ms, 3),
        "onnxBytes": manifest["bytes"],
        "onnxSha256": manifest["sha256"],
        "torchOnnxMaxAbs": gap,
        "parameters": model.parameter_count(),
    }
    (ckpt / "measure.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    _probe(model.cpu(), data.agents, local)


def _probe(model: CenterNet, agents: list[str], local: Path) -> None:
    from pango_sidecar.pipeline import rounds as R
    from pango_sidecar.pipeline.frames import iter_crops
    from pango_sidecar.pipeline.hud_layout import layout_for
    from pango_sidecar.pipeline.ingest import probe

    model.eval()
    samples = Path(__file__).resolve().parents[3] / "samples"
    out = local / "calibration"
    for name in ("haven", "sunset"):
        match = json.loads((samples / name / "match.json").read_text(encoding="utf-8-sig"))
        obs = R.obs_from_rows(json.loads((samples / name / "obs_2fps.json").read_text(encoding="utf-8-sig")))
        rounds, _ = R.assemble(obs, len(obs) * 500)
        t = rounds[0].vodStartMs / 1000 + 18
        for key in ("vod", "vod1080p"):
            info = probe(match[key])
            rect = layout_for(info["width"], info["height"]).minimap
            frame = next(iter_crops(match[key], rect, 4.0, start_s=t, duration_s=0.3))[1]
            resized = cv2.resize(frame, (320, 320), interpolation=cv2.INTER_AREA)
            tensor = torch.from_numpy(resized.astype(np.float32) / 255).permute(2, 0, 1)[None]
            with torch.no_grad():
                pred = model(tensor)
            dets = decode_maps(
                pred["heatmap"][0].numpy(), pred["offset"][0].numpy(),
                pred["agent"][0].numpy(), pred["team"][0].numpy(), 4, agents, conf=0.4,
            )
            scale = frame.shape[1] / 320
            vis = frame.copy()
            for det in dets:
                color = {"ally": (40, 220, 180), "enemy": (220, 60, 60), "dead": (180, 180, 255)}[det["class"]]
                cv2.circle(vis, (round(det["x"] * scale), round(det["y"] * scale)), 8, color, 1)
            path = out / f"probe_{name}_{info['height']}.jpg"
            cv2.imwrite(str(path), cv2.cvtColor(vis, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 85])
            print(f"probe {name} {info['height']} dets {len(dets)} -> {path}")


if __name__ == "__main__":
    main()
