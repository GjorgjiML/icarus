# Icarus Pango addition — Apache-2.0
"""Riot game assets fetched at dev time from valorant-api.com (agent icons, minimap art, map transforms and
callouts) into a local cache outside git. VALORANT assets remain Riot's; they are never committed or redistributed.

Layout under `%LOCALAPPDATA%/IcarusPango/assets_cache/` (or `PANGO_ASSETS_DIR`):
`agents/<agent>/<variant>.png`, `agents/agents.json`, `maps/<map>/displayIcon.png`, `maps/<map>/map.json`,
`manifest.json` (url, sha256, bytes of every file).
"""

from __future__ import annotations

import json
import os
from functools import cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ASSETS_DIR_ENV = "PANGO_ASSETS_DIR"
ICON_VARIANTS = ("displayIcon", "displayIconSmall", "killfeedPortrait", "minimapPortrait")

# valorant-api display names -> Icarus AgentType names (lib/const/agents.dart), which spell Phoenix "pheonix".
_ICARUS_NAME = {"KAY/O": "kayo", "Phoenix": "pheonix"}


def icarus_agent_name(display_name: str) -> str:
    return _ICARUS_NAME.get(display_name, display_name.lower().replace("/", "").replace(" ", ""))


def assets_root() -> Path:
    env = os.environ.get(ASSETS_DIR_ENV)
    if env:
        return Path(env)
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "IcarusPango" / "assets_cache"


def available(root: Path | None = None) -> bool:
    r = root or assets_root()
    return (r / "agents" / "agents.json").is_file() and (r / "maps").is_dir()


@cache
def agents(root: Path | None = None) -> list[dict[str, Any]]:
    """[{name (Icarus), displayName, uuid}] for every playable agent."""
    return json.loads(((root or assets_root()) / "agents" / "agents.json").read_text(encoding="utf-8"))


def agent_icon(name: str, variant: str = "displayIcon", root: Path | None = None) -> np.ndarray:
    """RGBA uint8."""
    path = (root or assets_root()) / "agents" / name / f"{variant}.png"
    img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise FileNotFoundError(path)
    if img.shape[2] == 3:
        img = np.dstack([img, np.full(img.shape[:2], 255, np.uint8)])
    return cv2.cvtColor(img, cv2.COLOR_BGRA2RGBA)


@cache
def map_info(name: str, root: Path | None = None) -> dict[str, Any]:
    """uuid, codename, transform {xMultiplier, yMultiplier, xScalarToAdd, yScalarToAdd}, callouts [{name, x, y}]."""
    return json.loads(((root or assets_root()) / "maps" / name / "map.json").read_text(encoding="utf-8"))


def map_art(name: str, root: Path | None = None) -> np.ndarray:
    """The minimap image (valorant-api displayIcon), RGBA uint8, square."""
    path = (root or assets_root()) / "maps" / name / "displayIcon.png"
    img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise FileNotFoundError(path)
    return cv2.cvtColor(img, cv2.COLOR_BGRA2RGBA)


def map_names(root: Path | None = None) -> list[str]:
    r = (root or assets_root()) / "maps"
    return sorted(p.name for p in r.iterdir() if (p / "map.json").is_file()) if r.is_dir() else []
