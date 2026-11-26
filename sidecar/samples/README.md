# Golden test set (not committed)

Put test VODs here (git-ignored) or point `PANGO_SAMPLES` at a folder. Per match create:

```
<match-name>/
  match.json               # {"vod": "D:/vods/scrim.mp4", "map": "haven", "startingSide": "attack"}  (side optional)
  match.vrf                # optional: the same match's replay (mode A ground truth)
  truth/rounds.json        # hand-checked round boundaries + numbers (VOD ms)
  truth/transcript.json    # hand-corrected comms for a few rounds
```

`map` is the Icarus map value (`haven`, `sunset`, ...). Truth formats:

```jsonc
// truth/rounds.json: start = first frame of the buy-phase timer, end = first frame showing the new score
{"rounds": [{"number": 1, "vodStartMs": 53500, "vodBuyEndMs": 97500, "vodEndMs": 151500, "winner": "enemy"}]}
// truth/transcript.json: everything said in the round (buy start to next buy start), as heard
{"rounds": [{"number": 2, "text": "Two A, two A. Phoenix CT ..."}]}
```

`uv run python tools/draft_truth.py` writes `rounds.draft.json`, `transcript.draft.json` and per-round boundary
strips (`truth/strips/round_NN.png`) from the current detector, as a starting point. Correct a draft, then save it as
`rounds.json` / `transcript.json`; `uv run python -m pango_sidecar.eval rounds|asr --set samples` reads only those.

M1 golden set: two 720p60 scrim VODs with mixed game + voice audio, `haven` (Haven) and `sunset` (Sunset).

Target set (SPEC.md §10): ≥6 VODs, ≥4 maps, both halves + OT, ≥3 with .vrf, ≥2 with separate comms track.
