# Icarus Pango addition — Apache-2.0
"""Pseudo-labels from the trained detector on rounds 1 to 16.

A point is kept when its track lasts at least 5 frames, stays under 15 m/s, and sits on the map art.
The agent name is kept only when that agent is alone on its team in the frame. Rounds 17 to 24 are not read.
"""

from __future__ import annotations

import itertools
import json
import os
from pathlib import Path

import cv2
import numpy as np
import torch
from pango_sidecar.pipeline import assets
from pango_sidecar.pipeline import rounds as R
from pango_sidecar.pipeline.frames import iter_crops
from pango_sidecar.pipeline.hud_layout import layout_for
from pango_sidecar.pipeline.icarus_projection import uv_to_cm
from pango_sidecar.pipeline.ingest import probe
from pango_sidecar.pipeline.minimap_calibration import Alignment
from pango_sidecar.pipeline.minimap_decode import decode_maps
from pango_sidecar.pipeline.minimap_tracker import Tracker

from pango_train.model_centernet import CenterNet
from pango_train.pseudo import MIN_FRAMES, SPEED_MAX_CM_S
from pango_train.synth import _sha256

CONF = 0.5


def _alignment(doc: dict) -> Alignment:
    h = np.array(doc["cropToArt"], dtype=np.float64).reshape(2, 3)
    full = np.eye(3)
    full[:2] = h
    inv = np.linalg.inv(full)
    return Alignment(
        rotation_cw=doc["rotationCw"],
        crop_to_art=h,
        art_to_crop=inv[:2],
        art_size=int(doc["artSize"]),
        edge_correlation=doc["edgeCorrelation"],
        residual_px=doc["residualPx"],
        feature_inliers=doc["featureInliers"],
        method=doc["method"],
    )


def _run(model: CenterNet, frame: np.ndarray, agents: list[str]) -> tuple[list[dict], np.ndarray]:
    resized = cv2.resize(frame, (model.in_size, model.in_size), interpolation=cv2.INTER_AREA)
    device = next(model.parameters()).device
    tensor = torch.from_numpy(resized.astype(np.float32) / 255).permute(2, 0, 1)[None].to(device)
    with torch.no_grad():
        pred = model(tensor)
    dets = decode_maps(
        pred["heatmap"][0].detach().float().cpu().numpy(),
        pred["offset"][0].detach().float().cpu().numpy(),
        pred["agent"][0].detach().float().cpu().numpy(),
        pred["team"][0].detach().float().cpu().numpy(),
        model.stride,
        agents,
        conf=CONF,
    )
    return dets, resized


def label_vod(sample: Path, key: str, model: CenterNet, agents: list[str], out_dir: Path, local: Path) -> int:
    match = json.loads((sample / "match.json").read_text(encoding="utf-8-sig"))
    vod = match[key]
    info = probe(vod)
    rect = layout_for(info["width"], info["height"]).minimap
    calib = json.loads(
        (local / "calibration" / f"{sample.name}_{info['height']}p.json").read_text(encoding="utf-8")
    )
    alignment = _alignment(calib)
    art = assets.map_art(match["map"])
    alpha = art[..., 3]
    transform = assets.map_info(match["map"])["transform"]
    order = calib["axisOrder"]
    roster_path = local / "calibration" / f"{sample.name}_roster.json"
    roster = set()
    if roster_path.is_file():
        roster = {
            row["agent"]
            for row in json.loads(roster_path.read_text(encoding="utf-8"))
            if row["confidence"] >= 0.4
        }
    obs = R.obs_from_rows(json.loads((sample / "obs_2fps.json").read_text(encoding="utf-8-sig")))
    rounds, _ = R.assemble(obs, len(obs) * 500)
    images = out_dir / "images"
    labels_dir = out_dir / "labels"
    images.mkdir(parents=True, exist_ok=True)
    labels_dir.mkdir(parents=True, exist_ok=True)
    files = []
    if (out_dir / "manifest.json").is_file():
        files = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))["files"]
    kept_rounds = 0
    for rnd in rounds:
        if rnd.index >= 16:
            break
        start = rnd.vodStartMs / 1000
        duration = max(0.5, (rnd.vodEndMs - rnd.vodStartMs) / 1000)
        tracker = Tracker(gate_px=36)
        frames = []
        for ms, rgb in iter_crops(vod, rect, 4.0, start_s=start, duration_s=duration):
            dets, resized = _run(model, rgb, agents)
            scale_x = rgb.shape[1] / model.in_size
            scale_y = rgb.shape[0] / model.in_size
            tracks = tracker.step(ms / 1000, dets)
            for track in tracks:
                track["crop_x"] = track["x"] * scale_x
                track["crop_y"] = track["y"] * scale_y
            frames.append((ms, resized, tracks))
        good = _good_tracks(frames, alignment, alpha, transform, order)
        n_saved = 0
        for ms, resized, tracks in frames:
            rows = []
            counts: dict[tuple[str, str], int] = {}
            for track in tracks:
                if track["id"] not in good or track["filled"]:
                    continue
                agent = track.get("agent")
                if agent and roster and agent not in roster:
                    agent = None
                if agent:
                    counts[(track["class"], agent)] = counts.get((track["class"], agent), 0) + 1
                rows.append((track, agent))
            saved = []
            for track, agent in rows:
                if agent and counts.get((track["class"], agent), 0) != 1:
                    agent = None
                saved.append(
                    {
                        "class": track["class"],
                        "team": "ally" if track["class"] != "enemy" else "enemy",
                        "agent": agent,
                        "x": round(track["x"], 2),
                        "y": round(track["y"], 2),
                        "source": "pseudo",
                        "confidence": round(track["confidence"], 3),
                    }
                )
            if not saved:
                continue
            name = f"{sample.name}-{info['height']}-{ms}"
            ok, buf = cv2.imencode(".png", cv2.cvtColor(resized, cv2.COLOR_RGB2BGR))
            if not ok:
                continue
            (images / f"{name}.png").write_bytes(buf.tobytes())
            (labels_dir / f"{name}.json").write_text(json.dumps(saved), encoding="utf-8")
            files.append(
                {"image": f"images/{name}.png", "sha256": _sha256(buf.tobytes()), "labels": len(saved)}
            )
            n_saved += 1
        kept_rounds += 1
        print(
            f"{sample.name} {info['height']} round {rnd.number} saved {n_saved} roster {sorted(roster)}",
            flush=True,
        )
    manifest = {
        "seed": None,
        "count": len(files),
        "size": model.in_size,
        "agents": agents,
        "files": files,
        "source": "pseudo",
        "rounds": "1-16",
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return len(files)


def _good_tracks(frames, alignment, alpha, transform, order) -> set[int]:
    series: dict[int, list[tuple[float, float, float]]] = {}
    for ms, _, tracks in frames:
        for track in tracks:
            if track["filled"]:
                continue
            series.setdefault(track["id"], []).append((ms / 1000, track["crop_x"], track["crop_y"]))
    good = set()
    for tid, points in series.items():
        if len(points) < MIN_FRAMES:
            continue
        ok = True
        for (t0, x0, y0), (t1, x1, y1) in itertools.pairwise(points):
            if not _on_art(x0, y0, alignment, alpha) or not _on_art(x1, y1, alignment, alpha):
                ok = False
                break
            c0 = uv_to_cm(transform, *alignment.uv(x0, y0), order)
            c1 = uv_to_cm(transform, *alignment.uv(x1, y1), order)
            speed = ((c0[0] - c1[0]) ** 2 + (c0[1] - c1[1]) ** 2) ** 0.5 / max(1e-3, t1 - t0)
            if speed > SPEED_MAX_CM_S:
                ok = False
                break
        if ok and _on_art(points[-1][1], points[-1][2], alignment, alpha):
            good.add(tid)
    return good


def _on_art(x: float, y: float, alignment: Alignment, alpha: np.ndarray) -> bool:
    ax, ay = alignment.art_point(x, y)
    ix, iy = round(ax), round(ay)
    if not (0 <= iy < alpha.shape[0] and 0 <= ix < alpha.shape[1]):
        return False
    return bool(alpha[iy, ix] > 16)


def main() -> None:
    import argparse

    local = Path(os.environ["LOCALAPPDATA"]) / "IcarusPango"
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--ckpt", type=Path, default=local / "models" / "minimap" / "centernet-0.1.0" / "model.pt"
    )
    ap.add_argument("--out", type=Path, default=local / "datasets" / "minimap" / "pseudo-r1")
    args = ap.parse_args()
    blob = torch.load(args.ckpt, map_location="cpu", weights_only=False)
    model = CenterNet(len(blob["agents"]), in_size=blob["inSize"])
    model.load_state_dict(blob["state"])
    model.to("cuda").eval()
    samples = Path(__file__).resolve().parents[3] / "samples"
    total = 0
    for name in ("haven", "sunset"):
        total = label_vod(samples / name, "vod", model, blob["agents"], args.out, local)
    print(f"pseudo frames {total}")


if __name__ == "__main__":
    main()
