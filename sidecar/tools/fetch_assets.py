# Icarus Pango addition — Apache-2.0
"""Dev-time download of agent icons and minimap art from valorant-api.com into the local assets cache.

Network is used only here, only when a developer runs it, and only to read public game assets. Nothing is
uploaded. The cache lives outside git (see pango_sidecar.pipeline.assets); VALORANT assets remain Riot's.

Usage (from sidecar/): uv run python tools/fetch_assets.py [--root DIR]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
import urllib.request
from pathlib import Path

from pango_sidecar.pipeline.assets import ICON_VARIANTS, assets_root, icarus_agent_name

API = "https://valorant-api.com/v1"
HEADERS = {"User-Agent": "icarus-pango-dev (local asset cache)"}
# Icarus MapValue names for the maps it ships (lib/const/maps.dart).
ICARUS_MAPS = {
    "Ascent",
    "Bind",
    "Haven",
    "Split",
    "Icebox",
    "Breeze",
    "Fracture",
    "Pearl",
    "Lotus",
    "Sunset",
    "Abyss",
    "Corrode",
    "Summit",
}


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def _save(url: str, path: Path, manifest: dict) -> None:
    data = _get(url)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    manifest[str(path.relative_to(manifest["_root"]).as_posix())] = {
        "url": url,
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
    }


def fetch(root: Path) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    manifest: dict = {"_root": root}
    version = json.loads(_get(f"{API}/version"))["data"]
    agents = json.loads(_get(f"{API}/agents?isPlayableCharacter=true"))["data"]
    listed = []
    for a in sorted(agents, key=lambda a: a["displayName"]):
        name = icarus_agent_name(a["displayName"])
        listed.append(
            {
                "name": name,
                "displayName": a["displayName"],
                "uuid": a["uuid"].lower(),
                "role": (a.get("role") or {}).get("displayName"),
            }
        )
        for variant in ICON_VARIANTS:
            if a.get(variant):
                _save(a[variant], root / "agents" / name / f"{variant}.png", manifest)
    (root / "agents" / "agents.json").write_text(json.dumps(listed, indent=1), encoding="utf-8")
    maps = json.loads(_get(f"{API}/maps"))["data"]
    kept = []
    for m in maps:
        if m["displayName"] not in ICARUS_MAPS or not m.get("displayIcon"):
            continue
        name = m["displayName"].lower()
        info = {
            "name": name,
            "displayName": m["displayName"],
            "uuid": m["uuid"],
            "codename": m["mapUrl"].rstrip("/").split("/")[-1],
            "mapUrl": m["mapUrl"],
            "transform": {k: m[k] for k in ("xMultiplier", "yMultiplier", "xScalarToAdd", "yScalarToAdd")},
            "callouts": [
                {
                    "name": f"{c['superRegionName']} {c['regionName']}",
                    "x": c["location"]["x"],
                    "y": c["location"]["y"],
                }
                for c in (m.get("callouts") or [])
            ],
        }
        d = root / "maps" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "map.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
        _save(m["displayIcon"], d / "displayIcon.png", manifest)
        kept.append(name)
    manifest.pop("_root")
    out = {
        "source": API,
        "gameVersion": version.get("riotClientVersion"),
        "fetchedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "agents": len(listed),
        "maps": kept,
        "files": manifest,
    }
    (root / "manifest.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=None)
    args = ap.parse_args()
    out = fetch(args.root or assets_root())
    print(
        f"{out['agents']} agents, {len(out['maps'])} maps ({', '.join(out['maps'])}), {len(out['files'])} files, "
        f"game {out['gameVersion']}"
    )


if __name__ == "__main__":
    main()
