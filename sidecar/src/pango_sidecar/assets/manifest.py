# Icarus Pango addition — Apache-2.0
"""`assets/manifest.json`: every file Pango downloads, with its url, size, sha256, licence and GPU tier.

The app bundles the file and passes its path in `PANGO_MANIFEST`; a dev run reads it from the repo.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MANIFEST_ENV = "PANGO_MANIFEST"
TIERS = ("high", "mid", "low")


@dataclass(frozen=True)
class AssetFile:
    name: str
    url: str | None
    size: int
    sha256: str | None


@dataclass(frozen=True)
class Asset:
    id: str
    title: str
    kind: str
    priority: int
    licence: str
    required_for: tuple[str, ...]
    gpu_tier: tuple[str, ...]
    dir: str | None
    files: tuple[AssetFile, ...] = ()
    family: str | None = None
    revision: str | None = None
    auth: str | None = None
    note: str | None = None
    source: str | None = None
    exes: tuple[str, ...] = ()
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files)

    @property
    def downloadable(self) -> bool:
        return bool(self.files) and all(f.url for f in self.files)


def manifest_path() -> Path:
    env = os.environ.get(MANIFEST_ENV)
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[4] / "assets" / "manifest.json"


_KNOWN = {"id", "title", "kind", "priority", "licence", "required_for", "gpu_tier", "dir", "files", "family",
          "revision", "auth", "note", "source", "exes"}
ALTERNATIVE_KINDS = ("whisper", "llm")


def parse(data: dict[str, Any]) -> list[Asset]:
    assets = []
    for row in data["assets"]:
        assets.append(Asset(
            id=row["id"], title=row["title"], kind=row["kind"], priority=int(row["priority"]),
            licence=row["licence"], required_for=tuple(row["required_for"]), gpu_tier=tuple(row["gpu_tier"]),
            dir=row.get("dir"),
            files=tuple(AssetFile(f["name"], f.get("url"), int(f["size"]), f.get("sha256")) for f in row["files"]),
            family=row.get("family"), revision=row.get("revision"), auth=row.get("auth"), note=row.get("note"),
            source=row.get("source"), exes=tuple(row.get("exes", ())), extra={k: v for k, v in row.items() if k not in _KNOWN},
        ))
    return sorted(assets, key=lambda a: a.priority)


def load(path: Path | None = None) -> list[Asset]:
    return parse(json.loads((path or manifest_path()).read_text(encoding="utf-8")))


def by_id(assets: list[Asset], asset_id: str) -> Asset:
    for asset in assets:
        if asset.id == asset_id:
            return asset
    raise KeyError(asset_id)
