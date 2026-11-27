# Icarus Pango addition — Apache-2.0
"""Speaker labels. Without a token, and without an agreed download, every line stays unlabelled.

The assignment function is here so a later model can fill turns and the same rule applies.
The largest overlap wins. A line with no overlap keeps a null speaker.
"""

from __future__ import annotations

import os

SKIP_NO_TOKEN = (
    "Speaker labels were skipped. Diarization needs a Hugging Face token and an agreement "
    "to download the model. Neither is set, so lines stay unlabelled."
)
SKIP_NO_MODEL = (
    "A Hugging Face token is set, but the diarization model has not been downloaded. Lines stay unlabelled."
)


def token_present() -> bool:
    for key in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"):
        value = os.environ.get(key)
        if value and value.strip():
            return True
    return False


def assign_speakers(segments: list, turns: list[dict]) -> list:
    """Set speaker from the turn with the largest overlap. Turns use startMs, endMs, speaker."""
    for segment in segments:
        best = None
        best_overlap = 0
        start = segment.vodStartMs
        end = segment.vodEndMs
        for turn in turns:
            overlap = min(end, int(turn["endMs"])) - max(start, int(turn["startMs"]))
            if overlap > best_overlap:
                best = str(turn["speaker"])
                best_overlap = overlap
        segment.speaker = best
    return segments


def label(segments: list) -> tuple[list, str | None, dict]:
    """Returns the segments, a warning or None, and a small status dict for the transcript."""
    if not token_present():
        return segments, SKIP_NO_TOKEN, {"status": "skipped", "reason": "no-token"}
    return segments, SKIP_NO_MODEL, {"status": "skipped", "reason": "no-model"}
