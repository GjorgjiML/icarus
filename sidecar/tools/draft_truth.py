# Icarus Pango addition — Apache-2.0
"""Draft ground truth for the golden set, for a person to correct.

For each samples/<match>/ with a match.json it runs the normal pipeline and writes, into the git-ignored truth/:

  rounds.draft.json       detector output in the truth format (number, vodStartMs, vodBuyEndMs, vodEndMs, winner)
  transcript.draft.json   corrected ASR text for a few rounds, to be fixed by ear
  strips/round_NN.png     the top bar around each detected start and end (2 fps, enlarged, with timestamps)

Copy a draft to rounds.json / transcript.json once it is checked; eval.py only reads the checked files.
Usage: uv run python tools/draft_truth.py [--set samples] [--rounds 2,9,14,21]
"""

from __future__ import annotations

import argparse
import io
import json
from pathlib import Path

import cv2
import numpy as np

from pango_sidecar.pipeline import ingest, run
from pango_sidecar.pipeline.frames import iter_crops
from pango_sidecar.pipeline.hud_layout import layout_for
from pango_sidecar.protocol import Channel, Context

SCALE = 3
AROUND_S = (-1.5, 1.0)  # seconds of top bar shown before and after each boundary


def _label(img: np.ndarray, text: str) -> np.ndarray:
    bar = np.zeros((22, img.shape[1], 3), np.uint8)
    cv2.putText(bar, text, (4, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    return np.vstack([bar, img])


def _mmss(ms: int) -> str:
    return f"{ms // 60000}:{ms // 1000 % 60:02d}.{ms % 1000 // 100}"


def strip(vod: str, info: dict, r: dict) -> np.ndarray:
    layout = layout_for(info["width"], info["height"])
    columns = []
    for name, t in (("start", r["vodStartMs"]), ("end", r["vodEndMs"])):
        tiles = []
        start_s = max(0.0, t / 1000 + AROUND_S[0])
        for ms, rgb in iter_crops(vod, layout.top_bar, 2.0, start_s=start_s, duration_s=AROUND_S[1] - AROUND_S[0]):
            big = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), None, fx=SCALE, fy=SCALE,
                             interpolation=cv2.INTER_NEAREST)
            mark = " <" if abs(ms - t) < 250 else ""
            tiles.append(_label(big, f"{name} {_mmss(ms)}{mark}"))
        if tiles:
            columns.append(np.vstack(tiles))
    height = max(c.shape[0] for c in columns)
    columns = [np.vstack([c, np.zeros((height - c.shape[0], c.shape[1], 3), np.uint8)]) for c in columns]
    title = f"round {r['number']}  {r['scoreBefore']['ally']}-{r['scoreBefore']['enemy']}  winner {r.get('winner')}"
    return _label(np.hstack(columns), title)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="samples", type=Path)
    ap.add_argument("--rounds", default="2,9,14,21", help="round numbers to draft transcripts for")
    ap.add_argument("--preset", default="accurate")
    args = ap.parse_args()
    numbers = [int(x) for x in args.rounds.split(",") if x]
    for d in sorted(p for p in args.set.iterdir() if (p / "match.json").is_file()):
        match = json.loads((d / "match.json").read_text(encoding="utf-8-sig"))
        ctx = Context("draft", Channel(io.StringIO()))
        result = run.analyze({"vodPath": match["vod"], "map": match["map"], "startingSide": match.get("startingSide"),
                              "options": {"asrPreset": args.preset}}, ctx)
        analysis = json.loads(Path(result["path"]).read_text(encoding="utf-8"))
        info = ingest.probe(match["vod"])
        truth = d / "truth"
        (truth / "strips").mkdir(parents=True, exist_ok=True)
        rounds = analysis["rounds"]
        keep = ("number", "vodStartMs", "vodBuyEndMs", "vodEndMs", "winner")
        (truth / "rounds.draft.json").write_text(json.dumps(
            {"rounds": [{k: r[k] for k in keep if k in r} for r in rounds]}, indent=1), encoding="utf-8")
        segs = (analysis.get("transcript") or {}).get("segments", [])
        drafts = []
        for r in rounds:
            if r["number"] not in numbers:
                continue
            lines = [s for s in segs if s["round"] == r["index"]]
            drafts.append({"number": r["number"], "vodStartMs": r["vodStartMs"], "vodEndMs": r["vodEndMs"],
                           "text": " ".join(s["text"] for s in lines),
                           "lines": [f"{_mmss(s['vodStartMs'])} {s['text']}" for s in lines]})
        (truth / "transcript.draft.json").write_text(json.dumps({"rounds": drafts}, indent=1, ensure_ascii=False),
                                                     encoding="utf-8")
        for r in rounds:
            cv2.imwrite(str(truth / "strips" / f"round_{r['number']:02d}.png"), strip(match["vod"], info, r))
        print(f"{d.name}: {len(rounds)} rounds, {len(drafts)} transcript drafts, {len(segs)} lines -> {truth}")


if __name__ == "__main__":
    main()
