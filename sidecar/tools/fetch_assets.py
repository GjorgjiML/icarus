# Icarus Pango addition — Apache-2.0
"""Download agent icons and minimap art from valorant-api.com into the local assets cache.

The app does the same through the Downloads panel (`pango_sidecar.assets.game_assets`). This script is
for dev machines. Usage (from sidecar/): uv run python tools/fetch_assets.py [--root DIR]
"""

from __future__ import annotations

import argparse
from pathlib import Path

from pango_sidecar.assets.game_assets import fetch
from pango_sidecar.pipeline.assets import assets_root


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=None)
    args = ap.parse_args()
    out = fetch(args.root or assets_root())
    print(
        f"{out['agents']} agents, {len(out['maps'])} maps ({', '.join(out['maps'])}), {len(out['files'])} files, "
        f"game {out['gameVersion']}"
    )


if __name__ == "__main__":
    main()
