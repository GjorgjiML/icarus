# Golden test set (not committed)

Put test VODs here (git-ignored) or point `PANGO_SAMPLES` at a folder. Per match create:

```
<match-name>/
  vod.mp4                  # 1080p+ recording, ideally with comms on a separate audio track
  match.vrf                # optional: the same match's replay (mode A ground truth)
  truth/rounds.json        # hand-checked round boundaries + numbers (VOD ms)
  truth/transcript.json    # hand-corrected comms for a few rounds
```

Target set (SPEC.md §10): ≥6 VODs, ≥4 maps, both halves + OT, ≥3 with .vrf, ≥2 with separate comms track.
