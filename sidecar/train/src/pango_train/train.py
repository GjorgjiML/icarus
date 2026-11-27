# Icarus Pango addition — Apache-2.0
"""Train the CenterNet on a synthetic dataset directory.

The directory is what pango_train.synth.generate writes. The last tenth of a single directory is the
validation split when no --val dir is given. A separate directory of held-out maps is the one that counts.

Usage (from sidecar/train): uv run python -m pango_train.train --data <train dir> --val <test dir>
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn.functional as F

from pango_train.metrics import summarise
from pango_train.model_centernet import TEAMS, CenterNet

SIGMA = 2.0


def _collate(batch):
    images, labels = zip(*batch, strict=True)
    return list(images), list(labels)


def _gaussian(heat: np.ndarray, ix: int, iy: int) -> None:
    h, w = heat.shape
    radius = int(SIGMA * 3)
    y0, y1 = max(0, iy - radius), min(h, iy + radius + 1)
    x0, x1 = max(0, ix - radius), min(w, ix + radius + 1)
    yy, xx = np.ogrid[y0:y1, x0:x1]
    blob = np.exp(-((yy - iy) ** 2 + (xx - ix) ** 2) / (2 * SIGMA**2))
    heat[y0:y1, x0:x1] = np.maximum(heat[y0:y1, x0:x1], blob)


class Crops(torch.utils.data.Dataset):
    def __init__(self, root: Path):
        self.root = root
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        self.files = manifest["files"]
        self.agents = manifest["agents"]
        self.agent_index = {name: i for i, name in enumerate(self.agents)}

    def __len__(self) -> int:
        return len(self.files)

    def __getitem__(self, i: int):
        entry = self.files[i]
        bgr = cv2.imread(str(self.root / entry["image"]), cv2.IMREAD_COLOR)
        image = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).astype(np.float32) / 255
        labels = json.loads(
            (self.root / "labels" / f"{Path(entry['image']).stem}.json").read_text(encoding="utf-8")
        )
        return torch.from_numpy(image).permute(2, 0, 1), labels


def targets(labels: list[dict], agents: dict[str, int], grid: int, stride: int):
    heat = np.zeros((grid, grid), np.float32)
    offset = np.zeros((2, grid, grid), np.float32)
    agent = np.full((grid, grid), len(agents), np.int64)
    team = np.zeros((grid, grid), np.int64)
    mask = np.zeros((grid, grid), np.float32)
    agent_mask = np.zeros((grid, grid), np.float32)
    for label in labels:
        gx, gy = label["x"] / stride, label["y"] / stride
        ix, iy = int(gx), int(gy)
        if not (0 <= ix < grid and 0 <= iy < grid):
            continue
        _gaussian(heat, ix, iy)
        heat[iy, ix] = 1.0
        offset[:, iy, ix] = (gx - ix, gy - iy)
        agent[iy, ix] = agents.get(label.get("agent") or "", len(agents))
        team[iy, ix] = TEAMS.index("dead" if label["class"] == "dead" else label["team"])
        mask[iy, ix] = 1.0
        # A pseudo-label with no name must not teach the agent head that this portrait is unknown.
        if not (label.get("source") == "pseudo" and not label.get("agent")):
            agent_mask[iy, ix] = 1.0
    return heat, offset, agent, team, mask, agent_mask


def focal_loss(logits: torch.Tensor, gt: torch.Tensor) -> torch.Tensor:
    p = torch.sigmoid(logits)
    pos = gt.eq(1).float()
    neg = (1 - gt).pow(4) * (1 - pos)
    pos_loss = -((1 - p).pow(2) * torch.log(p.clamp(min=1e-6))) * pos
    neg_loss = -(p.pow(2) * torch.log((1 - p).clamp(min=1e-6))) * neg
    return (pos_loss.sum() + neg_loss.sum()) / pos.sum().clamp(min=1)


def batch_loss(model: CenterNet, images: torch.Tensor, label_batch: list[list[dict]], agents: dict[str, int]):
    out = model(images)
    grid = out["heatmap"].shape[-1]
    packs = [targets(labels, agents, grid, model.stride) for labels in label_batch]
    heat = torch.from_numpy(np.stack([p[0] for p in packs])).to(images.device)
    offset = torch.from_numpy(np.stack([p[1] for p in packs])).to(images.device)
    agent = torch.from_numpy(np.stack([p[2] for p in packs])).to(images.device)
    team = torch.from_numpy(np.stack([p[3] for p in packs])).to(images.device)
    mask = torch.from_numpy(np.stack([p[4] for p in packs])).to(images.device)
    agent_mask = torch.from_numpy(np.stack([p[5] for p in packs])).to(images.device)
    loss_h = focal_loss(out["heatmap"][:, 0], heat)
    weight = mask.unsqueeze(1)
    denom = weight.sum().clamp(min=1)
    loss_o = ((out["offset"] - offset).abs() * weight).sum() / denom
    loss_a = (F.cross_entropy(out["agent"], agent, reduction="none") * agent_mask).sum() / agent_mask.sum().clamp(min=1)
    loss_t = (F.cross_entropy(out["team"], team, reduction="none") * mask).sum() / denom
    return loss_h + loss_o + 0.5 * loss_a + 0.5 * loss_t, {
        "heat": float(loss_h.detach()),
        "offset": float(loss_o.detach()),
    }


@torch.no_grad()
def decode(model: CenterNet, images: torch.Tensor, agents: list[str], conf: float = 0.3) -> list[list[dict]]:
    out = model(images)
    heat = torch.sigmoid(out["heatmap"][:, 0])
    peak = F.max_pool2d(heat.unsqueeze(1), 3, stride=1, padding=1).squeeze(1)
    found = []
    for b in range(images.shape[0]):
        ys, xs = torch.where((heat[b] == peak[b]) & (heat[b] >= conf))
        dets = []
        for y, x in zip(ys.tolist(), xs.tolist(), strict=True):
            off = out["offset"][b, :, y, x]
            agent_i = int(out["agent"][b, :, y, x].argmax())
            team_i = int(out["team"][b, :, y, x].argmax())
            dets.append(
                {
                    "x": (x + float(off[0])) * model.stride,
                    "y": (y + float(off[1])) * model.stride,
                    "class": TEAMS[team_i],
                    "agent": None if agent_i >= len(agents) else agents[agent_i],
                    "confidence": float(heat[b, y, x]),
                    "source": "cv",
                }
            )
        found.append(dets)
    return found


def evaluate(model: CenterNet, data: Crops, device: torch.device, size: int) -> dict:
    model.eval()
    frames = []
    loader = torch.utils.data.DataLoader(data, batch_size=16, shuffle=False, collate_fn=_collate)
    for images, labels in loader:
        batch = torch.stack(images).to(device)
        preds = decode(model, batch, data.agents)
        frames.extend(zip(preds, labels, strict=True))
    return summarise(frames, tol_px=0.02 * size)


def fit(
    train_dir: Path, val_dir: Path, out: Path, epochs: int, seed: int, batch: int,
    resume: Path | None = None, extra_dir: Path | None = None,
) -> dict:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if device.type == "cuda":
        # Leave headroom on an 8 GB card. The reference budget is 6 GB.
        torch.cuda.set_per_process_memory_fraction(0.72)
    train_data, val_data = Crops(train_dir), Crops(val_dir)
    extra = Crops(extra_dir) if extra_dir is not None else None
    model = CenterNet(len(train_data.agents)).to(device)
    if resume is not None:
        blob = torch.load(resume, map_location="cpu", weights_only=False)
        model.load_state_dict(blob["state"])
    opt = torch.optim.AdamW(model.parameters(), lr=5e-4 if resume else 2e-3, weight_decay=1e-4)
    scaler = torch.amp.GradScaler(device.type, enabled=device.type == "cuda")
    half = batch // 2 if extra is not None else batch
    loader = torch.utils.data.DataLoader(
        train_data, batch_size=half, shuffle=True, num_workers=0, collate_fn=_collate,
    )
    extra_loader = (
        torch.utils.data.DataLoader(
            extra, batch_size=batch - half, shuffle=True, num_workers=0, collate_fn=_collate,
        )
        if extra is not None else None
    )
    best, best_ap, wait = None, -1.0, 0
    history = []
    for epoch in range(epochs):
        model.train()
        total = 0.0
        extra_iter = iter(extra_loader) if extra_loader is not None else None
        seen = 0
        for images, labels in loader:
            if extra_iter is not None:
                try:
                    extra_images, extra_labels = next(extra_iter)
                except StopIteration:
                    extra_iter = iter(extra_loader)
                    extra_images, extra_labels = next(extra_iter)
                images = images + extra_images
                labels = list(labels) + list(extra_labels)
            seen += len(images)
            batch_images = torch.stack(images).to(device)
            opt.zero_grad(set_to_none=True)
            with torch.autocast(device.type, enabled=device.type == "cuda"):
                loss, _ = batch_loss(model, batch_images, list(labels), train_data.agent_index)
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            total += float(loss.detach()) * len(images)
        metrics = evaluate(model, val_data, device, model.in_size)
        metrics["epoch"] = epoch
        metrics["trainLoss"] = round(total / max(1, seen), 4)
        history.append(metrics)
        print(
            f"epoch {epoch} loss {metrics['trainLoss']} ap {metrics['ap']} pos {metrics['positionPx']}px "
            f"id {metrics['idAccuracy']}",
            flush=True,
        )
        # Detection and identity both have to move. Average precision alone peaks early, while the agent
        # head is still learning the portraits.
        score = metrics["ap"] + 0.5 * (metrics["idAccuracy"] or 0.0)
        metrics["score"] = round(score, 4)
        if score > best_ap:
            best_ap, wait = score, 0
            best = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
        else:
            wait += 1
            if wait >= 5:
                break
    if best is not None:
        model.load_state_dict(best)
    out.mkdir(parents=True, exist_ok=True)
    torch.save(
        {"state": model.state_dict(), "agents": train_data.agents, "inSize": model.in_size}, out / "model.pt"
    )
    report = {
        "parameters": model.parameter_count(),
        "device": device.type,
        "history": history,
        "bestScore": best_ap,
        "agents": train_data.agents,
    }
    (out / "train.json").write_text(json.dumps(report), encoding="utf-8")
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--val", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--resume", type=Path, default=None)
    ap.add_argument("--extra", type=Path, default=None, help="pseudo-label directory mixed into each batch")
    args = ap.parse_args()
    fit(args.data, args.val, args.out, args.epochs, args.seed, args.batch, args.resume, args.extra)


if __name__ == "__main__":
    main()
