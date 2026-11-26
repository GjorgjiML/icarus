"""Regenerate vocab/valorant.yaml from valorant-api.com (dev-time only; the app never calls the network).

Preserves every hand-maintained section of an existing file (`aliases:`, `homophones:`, `slang:`, ...).
Usage: uv run python tools/build_vocab.py
"""

from __future__ import annotations

import datetime as dt
import json
import urllib.request
from pathlib import Path

import yaml

API = "https://valorant-api.com/v1"
OUT = Path(__file__).resolve().parents[1] / "vocab" / "valorant.yaml"


def get(path: str):
    with urllib.request.urlopen(f"{API}/{path}", timeout=30) as r:
        return json.load(r)["data"]


def main() -> None:
    old = yaml.safe_load(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    agents = {}
    for a in get("agents?isPlayableCharacter=true"):
        agents[a["displayName"]] = {
            "role": (a.get("role") or {}).get("displayName"),
            "abilities": [ab["displayName"] for ab in a["abilities"] if ab.get("displayName")],
        }
    weapons = sorted({w["displayName"] for w in get("weapons")})
    maps = {}
    for m in get("maps"):
        callouts = m.get("callouts") or []
        if not callouts:
            continue
        names = sorted({f"{c['superRegionName']} {c['regionName']}".strip() for c in callouts})
        maps[m["displayName"]] = {
            "uuid": m["uuid"],
            "transform": {k: m[k] for k in ("xMultiplier", "yMultiplier", "xScalarToAdd", "yScalarToAdd")},
            "callouts": names,
        }
    doc = {
        "generated": {
            "source": API,
            "at": dt.date.today().isoformat(),
            "agents": dict(sorted(agents.items())),
            "weapons": weapons,
            "maps": dict(sorted(maps.items())),
        },
        "aliases": old.get("aliases", {}),
        "slang": old.get("slang", []),
        **{k: v for k, v in old.items() if k not in ("generated", "aliases", "slang")},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=120), encoding="utf-8")
    print(f"wrote {OUT}: {len(agents)} agents, {len(weapons)} weapons, {len(maps)} maps")


if __name__ == "__main__":
    main()
