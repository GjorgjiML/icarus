# Icarus Pango addition — Apache-2.0
"""What this PC can run: the NVIDIA GPU from `nvidia-smi`, its VRAM tier, and free disk space."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

HIGH_MB = 6 * 1024
MID_MB = 3 * 1024


@dataclass(frozen=True)
class Gpu:
    name: str
    total_mb: int
    free_mb: int
    driver: str


def gpu() -> Gpu | None:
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


def tier_for(card: Gpu | None) -> str:
    """By total VRAM, so a busy desktop doesn't change which model is downloaded. Free VRAM is checked at load."""
    if card is None or card.total_mb < MID_MB:
        return "low"
    return "high" if card.total_mb >= HIGH_MB else "mid"


def free_bytes(path: Path) -> int:
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return shutil.disk_usage(probe).free


def describe(card: Gpu | None, storage: Path) -> dict:
    return {"gpu": asdict(card) if card else None, "tier": tier_for(card), "freeDiskBytes": free_bytes(storage),
            "storage": str(storage)}
