# Icarus Pango addition — Apache-2.0
"""Pango's own settings, shared with the app: `%LOCALAPPDATA%/IcarusPango/settings.json`.

`storageDir` moves downloaded models and tools; analyses, voices and the token stay in the local folder.
`autoDownload` lets the asset manager start on launch. It stays off until the user says yes: the installer task
"Download AI models now", or the Download button on the app's pill. `llmFamily` is "qwen" (default) or "llama".
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {"storageDir": None, "autoDownload": False, "llmFamily": "qwen"}
LLM_FAMILIES = ("qwen", "llama")


def local_root() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "IcarusPango"
    base = os.environ.get("HOME") or os.environ.get("USERPROFILE") or "."
    return Path(base) / ".local" / "share" / "IcarusPango"


def settings_path() -> Path:
    return local_root() / "settings.json"


def _raw() -> dict[str, Any]:
    path = settings_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, json.JSONDecodeError):
        data = {}
    return data if isinstance(data, dict) else {}


def load() -> dict[str, Any]:
    merged = {**DEFAULTS, **_raw()}
    if merged["llmFamily"] not in LLM_FAMILIES:
        merged["llmFamily"] = DEFAULTS["llmFamily"]
    return merged


def save(changes: dict[str, Any]) -> dict[str, Any]:
    """Keys the app keeps for itself (such as the dashboard threshold) are left as they are."""
    merged = {**_raw(), **{k: v for k, v in changes.items() if k in DEFAULTS}}
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.partial")
    tmp.write_text(json.dumps(merged, indent=1), encoding="utf-8")
    tmp.replace(path)
    return load()


def storage_root() -> Path:
    """Where models and tools live: the chosen folder, or the local folder."""
    chosen = load().get("storageDir")
    return Path(chosen) if chosen else local_root()
