# Icarus Pango addition — Apache-2.0
"""Minimap stage: detections to Unreal centimetres, one track per person, written as pango.icrp.

A missed icon is left out. A name is the one the track said most often, and the share of frames that agreed
is the confidence. The sidecar runs the pinned ONNX model. There is no torch here.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import numpy as np

from ..protocol import SidecarError
from . import assets
from .frames import iter_crops
from .hud_layout import Rect, layout_for
from .icarus_projection import uv_to_cm
from .icrp_writer import write_icrp
from .ingest import StageCache
from .minimap_calibration import Alignment
from .minimap_model import PIN, detect, load, model_present
from .minimap_tracker import Tracker
from .side import apply_user_side, side_from_centroid

FPS = 10


def point_to_cm(x: float, y: float, alignment: Alignment, transform: dict, order: str) -> tuple[float, float]:
    """Crop pixel to Unreal centimetres through the calibrated axis order."""
    return uv_to_cm(transform, *alignment.uv(x, y), order)


def _alignment(doc: dict) -> Alignment:
    h = np.array(doc["cropToArt"], dtype=np.float64).reshape(2, 3)
    full = np.eye(3)
    full[:2] = h
    inv = np.linalg.inv(full)
    return Alignment(
        rotation_cw=int(doc["rotationCw"]),
        crop_to_art=h,
        art_to_crop=inv[:2],
        art_size=int(doc["artSize"]),
        edge_correlation=float(doc["edgeCorrelation"]),
        residual_px=float(doc["residualPx"]),
        feature_inliers=int(doc["featureInliers"]),
        method=str(doc["method"]),
    )


def _saved_calibration(vod_path: str, height: int) -> dict | None:
    root = Path(assets.assets_root()).parent / "calibration"
    name = Path(vod_path).name
    if not root.is_dir():
        return None
    for path in sorted(root.glob("*.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(doc, dict):
            continue
        if doc.get("vod") == name and int(doc.get("height", 0)) == height and doc.get("accepted"):
            return doc
    return None


def _on_art(x: float, y: float, alignment: Alignment, alpha: np.ndarray) -> bool:
    ax, ay = alignment.art_point(x, y)
    ix, iy = round(ax), round(ay)
    if not (0 <= iy < alpha.shape[0] and 0 <= ix < alpha.shape[1]):
        return False
    return bool(alpha[iy, ix] > 16)


def _spawns(map_name: str) -> tuple[tuple[float, float], tuple[float, float]] | None:
    info = assets.map_info(map_name)
    attacker = defender = None
    for callout in info["callouts"]:
        if "Attacker" in callout["name"] and "Spawn" in callout["name"]:
            attacker = (callout["x"], callout["y"])
        if "Defender" in callout["name"] and "Spawn" in callout["name"]:
            defender = (callout["x"], callout["y"])
    if attacker is None or defender is None:
        return None
    return attacker, defender


def collect(vod: str, rounds: list[dict], calib: dict, map_name: str, session, manifest: dict, ctx):
    """Movement samples and player rows. A sample is subject, ms, x, y in centimetres."""
    info = assets.map_info(map_name)
    alignment = _alignment(calib)
    alpha = assets.map_art(map_name)[..., 3]
    order = calib["axisOrder"]
    transform = info["transform"]
    uuids = {row["name"]: row["uuid"] for row in assets.agents()}
    box = calib.get("minimap")
    if box is None:
        rect = layout_for(int(calib["width"]), int(calib["height"])).minimap
    else:
        rect = Rect(int(box[0]), int(box[1]), int(box[2]), int(box[3]))
    tracker = Tracker()
    seen: dict[int, list[tuple]] = {}
    total = max(1, len(rounds))
    for i, rnd in enumerate(rounds):
        ctx.check_cancelled()
        ctx.progress("minimap", i / total, f"Reading the minimap, round {rnd.get('number', i + 1)}")
        start = rnd["vodStartMs"] / 1000
        duration = max(0.2, (rnd["vodEndMs"] - rnd["vodStartMs"]) / 1000)
        for ms, rgb in iter_crops(vod, rect, FPS, ctx, start_s=start, duration_s=duration):
            dets = [
                d
                for d in detect(session, rgb, manifest, conf=0.4)
                if _on_art(d["x"], d["y"], alignment, alpha)
            ]
            for track in tracker.step(ms / 1000, dets):
                if track["filled"]:
                    continue
                cm = point_to_cm(track["x"], track["y"], alignment, transform, order)
                seen.setdefault(track["id"], []).append(
                    (ms, cm[0], cm[1], track["class"], track.get("agent"))
                )
    samples, players = [], []
    for tid, rows in seen.items():
        if len(rows) < 5:
            continue
        names = [row[4] for row in rows if row[4]]
        classes = [row[3] for row in rows if row[3] in ("ally", "enemy")]
        name = Counter(names).most_common(1)[0][0] if names else None
        share = names.count(name) / len(rows) if name else 0.0
        team = Counter(classes).most_common(1)[0][0] if classes else None
        subject = f"pango:{tid}"
        players.append(
            {
                "subject": subject,
                "agentId": uuids.get(name) if name else None,
                "agent": name,
                "team": {"ally": "Blue", "enemy": "Red"}.get(team),
                "confidence": round(share, 3),
                "source": "cv",
            }
        )
        samples.extend({"subject": subject, "ms": int(row[0]), "x": row[1], "y": row[2]} for row in rows)
    return samples, players, alignment


def apply_sides(rounds: list[dict], samples: list[dict], players: list[dict], map_name: str) -> None:
    """Fill a round's side from the allies at the barrier when the user did not set one."""
    pair = _spawns(map_name)
    if pair is None:
        return
    attacker, defender = pair
    allies = {p["subject"] for p in players if p.get("team") == "Blue"}
    for rnd in rounds:
        if rnd.get("sideSource") == "user":
            continue
        barrier = rnd.get("vodBuyEndMs") or rnd["vodStartMs"] + 30000
        pts = [(s["x"], s["y"]) for s in samples if s["subject"] in allies and abs(s["ms"] - barrier) <= 400]
        point = None
        if len(pts) >= 3:
            point = (float(np.median([p[0] for p in pts])), float(np.median([p[1] for p in pts])))
        inferred, conf = side_from_centroid(point, attacker, defender)
        side, source, confidence = apply_user_side(None, inferred, conf)
        if side is None:
            continue
        rnd["side"] = side
        rnd["sideSource"] = source
        rnd["confidence"] = confidence


def run_stage(
    vod: str, info: dict, rounds: list[dict], map_name: str, cache: Path, ctx, user_side: str | None
):
    """Writes pango.icrp when the model and a calibration exist. Returns (positions or None, players, warnings)."""
    warnings: list[str] = []
    if not model_present():
        warnings.append("No minimap model is installed, so positions were not read.")
        return None, [], warnings
    if not assets.available():
        warnings.append("Map art is not cached, so positions were not read.")
        return None, [], warnings
    calib = _saved_calibration(vod, int(info["height"]))
    if calib is None:
        warnings.append("This video has no accepted minimap calibration, so positions were not read.")
        return None, [], warnings
    stages = StageCache(cache)
    params = {
        "vod": info["id"],
        "model": PIN["sha256"],
        "height": info["height"],
        "fps": FPS,
        "calibration": calib.get("cropToArt"),
        "stage": 2,
    }
    meta_path = cache / "positions.json"
    icrp_path = cache / "pango.icrp"
    if stages.done("minimap", params) and icrp_path.is_file() and meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        _restore_sides(rounds, meta.get("sides") or [])
        return meta["positions"], meta["players"], warnings
    try:
        session, manifest = load()
        samples, players, alignment = collect(vod, rounds, calib, map_name, session, manifest, ctx)
    except SidecarError as err:
        warnings.append(err.user_message)
        return None, [], warnings
    if user_side is None:
        apply_sides(rounds, samples, players, map_name)
    document = {
        "decoder": {"name": "pango", "version": PIN["version"]},
        "match": {
            "id": info["id"],
            "mapPath": assets.map_info(map_name)["mapUrl"],
            "build": "pango",
            "durationMs": int(info["durationMs"]),
        },
        "players": [
            {"subject": p["subject"], "agentId": p["agentId"], "team": p["team"], "name": p["agent"]}
            for p in players
            if p.get("agentId") and p.get("team")
        ],
        "rounds": [
            {
                "index": r["index"],
                "startMs": r["vodStartMs"],
                "combatStartMs": r.get("vodBuyEndMs"),
                "endMs": r["vodEndMs"],
                "attackingTeam": "Blue"
                if r.get("side") == "attack"
                else "Red"
                if r.get("side") == "defense"
                else None,
            }
            for r in rounds
        ],
        "quality": {"transformVerified": False, "decodeErrors": 0},
    }
    # Drop null attackingTeam so the replay reader treats it as absent rather than the wrong type.
    for rnd in document["rounds"]:
        if rnd["attackingTeam"] is None:
            del rnd["attackingTeam"]
        if rnd["combatStartMs"] is None:
            del rnd["combatStartMs"]
    drawn = {p["subject"] for p in document["players"]}
    write_icrp(icrp_path, document, [s for s in samples if s["subject"] in drawn])
    positions = {
        "file": "pango.icrp",
        "format": "icrp1",
        "source": "minimap",
        "timeBase": "vod",
        "detector": f"{PIN['name']}-{PIN['version']}",
        "calibration": {
            "map": map_name,
            "residualPx": round(alignment.residual_px, 2),
            "axisOrder": calib["axisOrder"],
            "edgeCorrelation": round(alignment.edge_correlation, 3),
        },
    }
    meta_path.write_text(
        json.dumps(
            {
                "positions": positions,
                "players": players,
                "sides": [
                    {"index": r["index"], "side": r.get("side"), "sideSource": r.get("sideSource")}
                    for r in rounds
                ],
            }
        ),
        encoding="utf-8",
    )
    stages.mark("minimap", params)
    ctx.progress("minimap", 1.0, f"Placed {len(document['players'])} players")
    return positions, players, warnings


def _restore_sides(rounds: list[dict], sides: list[dict]) -> None:
    by_index = {row["index"]: row for row in sides}
    for rnd in rounds:
        if rnd.get("sideSource") == "user":
            continue
        saved = by_index.get(rnd["index"])
        if saved and saved.get("side") and saved.get("sideSource") == "cv":
            rnd["side"] = saved["side"]
            rnd["sideSource"] = "cv"
