# Icarus Pango addition — Apache-2.0
"""Agent icons, minimap art and callouts from valorant-api.com, into the local assets cache.

Only public game files are read and nothing is uploaded. The API serves the current patch, so the files can't
be pinned ahead of time; each one's SHA-256 is recorded in `<cache>/manifest.json` as it arrives. The art stays
Riot's and is never redistributed.
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from ..pipeline.assets import ICON_VARIANTS, icarus_agent_name
from .fetch import Paused

API = "https://valorant-api.com/v1"
HEADERS = {"User-Agent": "icarus-pango (local asset cache)"}
# Icarus MapValue names for the maps it ships (lib/const/maps.dart).
ICARUS_MAPS = {"Ascent", "Bind", "Haven", "Split", "Icebox", "Breeze", "Fracture", "Pearl", "Lotus", "Sunset",
               "Abyss", "Corrode", "Summit"}


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def fetch(root: Path, on_file: Callable[[int, int], None] = lambda _d, _t: None,
          should_stop: Callable[[], bool] = lambda: False) -> dict:
    """Writes the cache under `root`; `manifest.json` goes last, so a stopped fetch leaves no manifest."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "manifest.json").unlink(missing_ok=True)
    version = json.loads(_get(f"{API}/version"))["data"]
    agents = json.loads(_get(f"{API}/agents?isPlayableCharacter=true"))["data"]
    maps = [m for m in json.loads(_get(f"{API}/maps"))["data"]
            if m["displayName"] in ICARUS_MAPS and m.get("displayIcon")]
    jobs: list[tuple[str, Path]] = []
    listed = []
    for a in sorted(agents, key=lambda a: a["displayName"]):
        name = icarus_agent_name(a["displayName"])
        listed.append({"name": name, "displayName": a["displayName"], "uuid": a["uuid"].lower(),
                       "role": (a.get("role") or {}).get("displayName")})
        jobs += [(a[v], root / "agents" / name / f"{v}.png") for v in ICON_VARIANTS if a.get(v)]
    kept = []
    for m in maps:
        name = m["displayName"].lower()
        info = {
            "name": name, "displayName": m["displayName"], "uuid": m["uuid"],
            "codename": m["mapUrl"].rstrip("/").split("/")[-1], "mapUrl": m["mapUrl"],
            "transform": {k: m[k] for k in ("xMultiplier", "yMultiplier", "xScalarToAdd", "yScalarToAdd")},
            "callouts": [{"name": f"{c['superRegionName']} {c['regionName']}", "x": c["location"]["x"],
                          "y": c["location"]["y"]} for c in (m.get("callouts") or [])],
        }
        d = root / "maps" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "map.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
        jobs.append((m["displayIcon"], d / "displayIcon.png"))
        kept.append(name)
    files = {}
    for done, (url, path) in enumerate(jobs):
        if should_stop():
            raise Paused()
        data = _get(url)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        files[path.relative_to(root).as_posix()] = {"url": url, "sha256": hashlib.sha256(data).hexdigest(),
                                                   "bytes": len(data)}
        on_file(done + 1, len(jobs))
    (root / "agents" / "agents.json").write_text(json.dumps(listed, indent=1), encoding="utf-8")
    out = {"source": API, "gameVersion": version.get("riotClientVersion"),
           "fetchedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "agents": len(listed), "maps": kept,
           "files": files}
    (root / "manifest.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out
