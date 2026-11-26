"""Stage 2: resolution-normalised HUD regions of interest (top bar, minimap, killfeed, scoreboard)."""

from __future__ import annotations

# Fractions of frame width/height for a 16:9 frame with default HUD scale. Calibrate on golden VODs (M1)
# and allow a per-resolution manual override stored next to the analysis cache.
DEFAULT_ROIS_16x9: dict[str, tuple[float, float, float, float]] = {
    # name: (x, y, w, h) — PLACEHOLDERS, must be measured on real 1080p/1440p frames before use.
    "top_bar": (0.38, 0.0, 0.24, 0.08),
    "minimap": (0.01, 0.02, 0.24, 0.42),
}
