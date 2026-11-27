# Icarus Pango addition — Apache-2.0
"""Read the lobby from a sample VOD and print one line per slot.

Usage (from sidecar/): uv run python tools/read_roster.py samples/haven samples/sunset
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pango_sidecar.pipeline import assets, icons
from pango_sidecar.pipeline import rounds as R
from pango_sidecar.pipeline.frames import iter_crops
from pango_sidecar.pipeline.hud_layout import Rect, layout_for
from pango_sidecar.pipeline.ingest import probe
from pango_sidecar.pipeline.roster import read_roster


def _rounds(sample: Path) -> list[R.DetectedRound]:
    obs = R.obs_from_rows(json.loads((sample / "obs_2fps.json").read_text(encoding="utf-8-sig")))
    return R.assemble(obs, len(obs) * 500)[0]


def read_sample(sample: Path, key: str) -> list[dict]:
    match = json.loads((sample / "match.json").read_text(encoding="utf-8-sig"))
    info = probe(match[key])
    layout = layout_for(info["width"], info["height"])
    variant = icons.chosen_variant("roster")
    agents = assets.agents()
    templates = [assets.agent_icon(a["name"], variant) for a in agents]
    strip = Rect(0, 0, info["width"], round(70 * info["height"] / 720))
    frames = []
    for rnd in _rounds(sample)[::2]:
        t = (rnd.vodStartMs + 8000) / 1000
        for _, rgb in iter_crops(match[key], strip, 4.0, start_s=t, duration_s=0.3):
            frames.append(rgb)
            break
    slots = [(r.x, r.y, r.w, r.h) for r in layout.roster]
    found = read_roster(frames, slots, templates, [a["name"] for a in agents], [a["uuid"] for a in agents])
    return found


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("samples", nargs="+", type=Path)
    ap.add_argument("--key", default="vod")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    out = args.out or (assets.assets_root().parent / "calibration")
    out.mkdir(parents=True, exist_ok=True)
    for sample in args.samples:
        found = read_sample(sample, args.key)
        (out / f"{sample.name}_roster.json").write_text(json.dumps(found, indent=1), encoding="utf-8")
        print(sample.name, icons.chosen_variant("roster"))
        for slot in found:
            print(
                f"  {slot['team']:5} {slot['slot']} {slot['agent']:12} score {slot['score']:.2f} "
                f"margin {slot['margin']:.2f} votes {slot['votes']:.0%} conf {slot['confidence']:.2f}"
            )


if __name__ == "__main__":
    main()
