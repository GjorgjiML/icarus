# Icarus Pango addition — Apache-2.0
"""One GPU job at a time in this sidecar: Whisper, the speaker model and the comms model never share VRAM."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

_LOCK = threading.Lock()


@contextmanager
def exclusive(ctx: Any | None = None, stage: str = "asr", message: str = "Waiting for the GPU") -> Iterator[None]:
    """Waits for the GPU, staying cancellable and telling the app why it waits."""
    told = 0.0
    while not _LOCK.acquire(timeout=0.5):
        if ctx is not None:
            ctx.check_cancelled()
            if time.monotonic() - told > 5:
                told = time.monotonic()
                ctx.progress(stage, 0.0, message)
    try:
        yield
    finally:
        _LOCK.release()


def busy() -> bool:
    return _LOCK.locked()
