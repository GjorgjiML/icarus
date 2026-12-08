# Icarus Pango addition — Apache-2.0
"""What this PC can run: an NVIDIA GPU from `nvidia-smi`, otherwise a Vulkan graphics chip, plus free disk."""

from __future__ import annotations

import ctypes
import json
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

HIGH_MB = 6 * 1024
MID_MB = 3 * 1024
_SKIP = ("microsoft", "basic display", "remote display", "indirect display")


@dataclass(frozen=True)
class Gpu:
    name: str
    total_mb: int
    free_mb: int
    driver: str
    kind: str = "nvidia"


def gpu() -> Gpu | None:
    card = _nvidia()
    if card is not None:
        return card
    if vulkan_loader():
        found = pick_adapter(display_adapters())
        name, total = found if found else ("Vulkan graphics", 0)
        return Gpu(name, total, total, "vulkan", kind="vulkan")
    return None


def _nvidia() -> Gpu | None:
    exe = shutil.which("nvidia-smi")
    if exe is None:
        return None
    try:
        out = subprocess.run(
            [exe, "--query-gpu=name,memory.total,memory.free,driver_version", "--format=csv,noheader,nounits"],
            check=True, capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    rows = [r.split(",") for r in out.strip().splitlines() if r.count(",") >= 3]
    if not rows:
        return None
    name, total, free, driver = (c.strip() for c in max(rows, key=lambda r: int(r[1])))
    return Gpu(name, int(total), int(free), driver)


def vulkan_loader() -> bool:
    """True when the driver installed a Vulkan loader. Ryzen graphics ship one with the AMD driver."""
    if sys.platform == "win32":
        try:
            ctypes.WinDLL("vulkan-1.dll")
            return True
        except OSError:
            return False
    return any(Path(p).is_file() for p in ("/usr/lib/libvulkan.so.1", "/usr/lib64/libvulkan.so.1"))


def display_adapters() -> list[dict]:
    if sys.platform != "win32":
        return []
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_VideoController | Select-Object Name, AdapterRAM | ConvertTo-Json -Compress"],
            check=False, capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    try:
        data = json.loads(out) if out.strip() else []
    except json.JSONDecodeError:
        return []
    if isinstance(data, dict):
        return [data]
    return data if isinstance(data, list) else []


def pick_adapter(rows: list[dict]) -> tuple[str, int] | None:
    """The first real graphics chip, skipping Windows' own display adapters. Memory is dedicated RAM in MiB."""
    for row in rows:
        name = str(row.get("Name") or row.get("name") or "").strip()
        if not name or any(part in name.lower() for part in _SKIP):
            continue
        return name, _adapter_mb(row.get("AdapterRAM", row.get("adapterRAM")))
    return None


def _adapter_mb(raw: object) -> int:
    try:
        n = int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
    if n < 256 * 1024 * 1024 or n > 16 * 1024 ** 3:
        return 0
    return n // (1024 * 1024)


def tier_for(card: Gpu | None) -> str:
    """By total VRAM, so a busy desktop doesn't change which model is downloaded. Free VRAM is checked at load.

    A graphics chip that is not NVIDIA stays on the small models. Its reported memory is shared with the
    processor and is a poor guide to what fits.
    """
    if card is None or card.kind != "nvidia" or card.total_mb < MID_MB:
        return "low"
    return "high" if card.total_mb >= HIGH_MB else "mid"


def free_bytes(path: Path) -> int:
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return shutil.disk_usage(probe).free


def describe(card: Gpu | None, storage: Path) -> dict:
    return {"gpu": asdict(card) if card else None, "tier": tier_for(card),
            "backend": "cpu" if card is None else card.kind,
            "freeDiskBytes": free_bytes(storage), "storage": str(storage)}
