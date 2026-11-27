# Icarus Pango addition — Apache-2.0
"""Real-video proxy checks on rounds 17 to 24. These are not a position error.

They say whether tracks stay on the map, move at a possible speed, and agree between the 720p and 1080p
copy of the same match. They cannot say that a position is right, or that a repeated wrong name is wrong.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import torch
from pango_sidecar.pipeline import assets
from pango_sidecar.pipeline import rounds as R
from pango_sidecar.pipeline.frames import iter_crops
from pango_sidecar.pipeline.hud_layout import layout_for
from pango_sidecar.pipeline.icarus_projection import uv_to_cm
from pango_sidecar.pipeline.ingest import probe
from pango_sidecar.pipeline.minimap_calibration import spawn_verdict
from pango_sidecar.pipeline.minimap_tracker import Tracker

from pango_train.label_vod import _alignment, _on_art, _run
from pango_train.model_centernet import CenterNet
from pango_train.pseudo import SPEED_MAX_CM_S


def _rounds(sample: Path) -> list:
    obs = R.obs_from_rows(json.loads((sample / "obs_2fps.json").read_text(encoding="utf-8-sig")))
    rounds, _ = R.assemble(obs, len(obs) * 500)
    return [rnd for rnd in rounds if rnd.index >= 16]


def _pass(model, vod: str, rect, rounds, alignment, alpha, transform, order, agents) -> dict:
    jumps = checked = off = points = 0
    ally_counts = []
    names_changed = tracks_n = 0
    for rnd in rounds:
        start = rnd.vodStartMs / 1000
        duration = max(0.5, (rnd.vodEndMs - rnd.vodStartMs) / 1000)
        tracker = Tracker(gate_px=36)
        last: dict[int, tuple[float, float, float, str | None]] = {}
        for ms, rgb in iter_crops(vod, rect, 4.0, start_s=start, duration_s=duration):
            dets, _ = _run(model, rgb, agents)
            scale_x = rgb.shape[1] / model.in_size
            scale_y = rgb.shape[0] / model.in_size
            tracks = tracker.step(ms / 1000, dets)
            allies = 0
            for track in tracks:
                if track["filled"]:
                    continue
                cx, cy = track["x"] * scale_x, track["y"] * scale_y
                on = _on_art(cx, cy, alignment, alpha)
                points += 1
                off += not on
                if track["class"] == "ally":
                    allies += 1
                prev = last.get(track["id"])
                if prev is not None:
                    checked += 1
                    c0 = uv_to_cm(transform, *alignment.uv(prev[1], prev[2]), order)
                    c1 = uv_to_cm(transform, *alignment.uv(cx, cy), order)
                    speed = ((c0[0] - c1[0]) ** 2 + (c0[1] - c1[1]) ** 2) ** 0.5 / max(
                        1e-3, ms / 1000 - prev[0]
                    )
                    jumps += speed > SPEED_MAX_CM_S
                    if prev[3] and track.get("agent") and prev[3] != track["agent"]:
                        names_changed += 1
                last[track["id"]] = (ms / 1000, cx, cy, track.get("agent"))
            ally_counts.append(min(allies, 5) / 5)
        tracks_n += len(last)
    return {
        "points": points,
        "offMap": round(off / points, 4) if points else None,
        "jumpShare": round(jumps / checked, 4) if checked else None,
        "allyCoverage": round(float(np.mean(ally_counts)), 4) if ally_counts else None,
        "nameChanges": names_changed,
        "tracks": tracks_n,
    }


def run(ckpt: Path) -> dict:
    local = Path(os.environ["LOCALAPPDATA"]) / "IcarusPango"
    blob = torch.load(ckpt, map_location="cpu", weights_only=False)
    model = CenterNet(len(blob["agents"]), in_size=blob["inSize"])
    model.load_state_dict(blob["state"])
    model.to("cuda").eval()
    samples = Path(__file__).resolve().parents[3] / "samples"
    out = {}
    cms = {}
    for name in ("haven", "sunset"):
        match = json.loads((samples / name / "match.json").read_text(encoding="utf-8-sig"))
        info_map = assets.map_info(match["map"])
        spawns = [(c["x"], c["y"]) for c in info_map["callouts"] if "Spawn" in c["name"]]
        rounds = _rounds(samples / name)
        art = assets.map_art(match["map"])
        for key in ("vod", "vod1080p"):
            info = probe(match[key])
            rect = layout_for(info["width"], info["height"]).minimap
            calib = json.loads(
                (local / "calibration" / f"{name}_{info['height']}p.json").read_text(encoding="utf-8")
            )
            alignment = _alignment(calib)
            row = _pass(
                model,
                match[key],
                rect,
                rounds,
                alignment,
                art[..., 3],
                info_map["transform"],
                calib["axisOrder"],
                blob["agents"],
            )
            out[f"{name}-{info['height']}"] = row
            cms[(name, info["height"])] = _ally_cm(
                model,
                match[key],
                rect,
                rounds,
                alignment,
                info_map["transform"],
                calib["axisOrder"],
                blob["agents"],
                spawns,
                row,
            )
    for name in ("haven", "sunset"):
        a, b = cms.get((name, 720)), cms.get((name, 1080))
        if not a or not b:
            continue
        gaps = []
        for key in set(a) & set(b):
            gaps.append(float(np.hypot(a[key][0] - b[key][0], a[key][1] - b[key][1])))
        out[f"{name}-agreementCm"] = None if not gaps else round(float(np.median(gaps)), 1)
    return out


def _ally_cm(model, vod, rect, rounds, alignment, transform, order, agents, spawns, row) -> dict:
    """Median ally centimetres at each round's buy sample, and a corrected spawn hit on `row`."""
    found = {}
    hits = 0
    for rnd in rounds:
        t = rnd.vodStartMs / 1000 + 18
        pts = []
        for ms, rgb in iter_crops(vod, rect, 4.0, start_s=t, duration_s=0.3):
            dets, _ = _run(model, rgb, agents)
            scale_x = rgb.shape[1] / model.in_size
            scale_y = rgb.shape[0] / model.in_size
            for det in dets:
                if det["class"] != "ally":
                    continue
                pts.append(uv_to_cm(transform, *alignment.uv(det["x"] * scale_x, det["y"] * scale_y), order))
            break
        if len(pts) < 3:
            continue
        med = tuple(float(v) for v in np.median(np.array(pts), axis=0))
        found[rnd.index] = med
        hits += spawn_verdict(med, spawns) == "hit"
    row["spawnHits"] = hits
    row["spawnChecked"] = len(found)
    row["spawnHitRate"] = None if not found else round(hits / len(found), 3)
    return found


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ckpt", type=Path, required=True)
    args = ap.parse_args()
    print(json.dumps(run(args.ckpt), indent=1))
