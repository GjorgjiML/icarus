# M2a report

The detector is a CenterNet with 1,856,997 parameters. It was trained here, exported to ONNX, and pinned as `minimap-centernet` 0.1.1. The file is 7.4 MB at `%LOCALAPPDATA%\IcarusPango\models\minimap\minimap-centernet-0.1.1\`. Torch stays in `sidecar/train` and does not ship.

## Synthetic held-out test

This is the only absolute measure. The training maps were every Icarus map except Abyss and Summit, 4,000 crops, seed 1, plus the four real minimap medians as extra backgrounds. The test is 400 crops of Abyss and Summit only, seed 99. A match is the right class and a centre within 2% of the crop width.

| | Result | MVP target |
|---|---|---|
| Average precision | 0.9739 | 0.90 |
| Position error, median | 0.50 px, 0.16% of the crop width | 4% of map width |
| Same error in Icarus units | 1.6, if the 320 px crop stands in for a map height of 1000 | 25 |
| Agent name, raw | 0.9439 | 0.90 on tracks |
| Agent name, roster-conditioned | 0.9668 | 0.95 |

The Icarus-unit figure is that scale assumption. It is not a measurement on a real VOD.

Speed on the reference 3070, same network: 4.0 ms per crop on the GPU in PyTorch, batch 16, about 5.2 GB of VRAM. ONNX Runtime on CPU is 78 ms per crop. The CPU budget was 25 ms, so a full VOD on CPU would miss the 5 minute pass. The GPU time fits. Torch and ONNX outputs differ by at most 0.000021.

## Real video, rounds 17 to 24

These rounds were not used for pseudo-labels. Sampled at 4 fps. This is a proxy. It does not measure position error, and it does not prove a name.

| | Haven 720 | Haven 1080 | Sunset 720 | Sunset 1080 |
|---|---|---|---|---|
| Detections | 3795 | 4379 | 3624 | 4471 |
| Share off the map art | 0.036 | 0.043 | 0.046 | 0.018 |
| Share of steps faster than 15 m/s | 0.017 | 0.025 | 0.027 | 0.031 |
| Ally icons per frame, as a share of 5 | 0.11 | 0.13 | 0.14 | 0.17 |
| Agent-name changes along a track | 446 | 563 | 568 | 866 |
| Tracks | 460 | 481 | 489 | 507 |

About one detection in thirty is off the map, and about one step in forty is an impossible jump. That part is fine. The rest is not. The ally share means the model is drawing well under one ally icon per frame, not five. Names change about once per track, so a name on real video is not stable. The spawn check never got three ally points on a buy frame in these rounds, so it scored nothing. The 720p versus 1080p agreement was not computed for the same reason.

Haven round 17, looked at by eye. At 18 seconds the five teammates are stacked in C Garage. The model circled two of them and also the portrait in the corner of the HUD. Mid-round it circled two icons and missed the red triangle, the dot on the right, and the player arrow. Early-round buy frames, where the icons are large and stacked, look much better. Combat icons are the failure.

What this cannot prove: the position of an icon it did find, and whether a name would be right if it stopped changing.

## How it was trained

Calibration, accepted on all four videos. Edge correlation 0.59 to 0.72, residual 0.95 px. Haven is the API art turned 90 degrees clockwise. Sunset is unturned. The axis order is the valorant-api order on all four. Spawn hits were 12 of 23 and 12 of 24 on Haven, 10 of 20 on both Sunset videos, with one miss on Sunset 720. Hit rate among the conclusive rounds stayed at or above 0.9.

The lobby portraits are weak. Circle-masked matching is confident for Viper on Haven and for Cypher, Iso and Reyna on Sunset. The other slots are not used as a hard constraint. A wrong roster would delete the right names.

Self-training ran twice and then stopped. Round 1, pseudo-labels from rounds 1 to 16 of the two 720p VODs, raised the held-out average precision from 0.970 to 0.974 and the raw name score from 0.934 to 0.944. Round 2 did not beat that, so there was no third round. A pseudo-label with no name does not teach the agent head. The filters still apply: at least 5 frames, under 15 m/s, on the map art, and a named agent only when it is alone on its team.

## Bake-off

YOLOX-tiny did not install. The PyPI package requires onnxruntime 1.8.0, which has no Python 3.12 wheel. RF-DETR was not installed either. Its package would replace the CUDA torch in this environment with torch 2.15 and pull Hugging Face. CenterNet is the model that was trained.

## What is still approximate

The synthetic score is optimistic. The combat frames show it. CPU inference is slower than the budget. Names on a real VOD are not reliable, so a snapshot keeps the confidence and leaves a missed icon missing.

## M2b, one Haven round on CPU

`onnxruntime-gpu` 1.32.0 listed a CUDA provider and then failed to load `cublasLt64_13.dll`. It wants CUDA 13. This PC has CUDA 12. The package was uninstalled. The stage uses the CPU provider. A later check of the CPU wheel reported only `CPUExecutionProvider`.

Haven round 1, 720p, from 53.5 s to 151.5 s, 10 fps. The stage took 79.8 s and wrote a 53,816 byte `pango.icrp`. The ally centroid at the barrier was nearer the attacker spawn, so the inferred side was attack, source `cv`. That is one round, not the halftime check. The swap between rounds 12 and 13 was not measured.

Dropping tracks shorter than 5 frames left 45 tracks, 43 of them with an agent and a team. Twelve of those were named Tejo. The median confidence, the share of frames that agreed on the name, was 0.636. A name is still the majority vote of one short track. The map draws a low share faint.

The snapshot grid, the cone-to-plain conversion, and the page builder have unit tests. Building three pages is instant. The time to build a 100 s round from a real icrp, and the time to open it beside a hand-made strategy of that size, were not measured. The driver script is `tool/drive/scripts/pango/round-snapshots.json`. It was not run, so a real `.ica` was not exported, re-imported and edited in this pass.

720p versus 1080p snapshot agreement in Icarus units was not measured. Late rounds still do not produce three ally points on a buy frame, which is why that comparison stayed empty in M2a.

## M2c, speakers

Diarization did not run. There is no agreed download of the pyannote model, and the stage refuses to fetch one. With no Hugging Face token the analysis records `diarization.status` as `skipped` and `reason` as `no-token`, and adds a warning. A token in the environment still does not download the model. The warning then says the model is missing. Lines keep a null speaker.

`assign_speakers` is tested. The largest overlapping turn would name a line, and a line with no overlap stays blank. Nothing in this pass produced turns, so that rule was not applied to a VOD.

No full-frame sample in the repo shows VALORANT's talking-name chip. The census notes describe SWITCH PLAYER and a broadcast chat tag. On-screen names were not read. Voice profiles are a folder at `%LOCALAPPDATA%\IcarusPango\voices`. Forget voices deletes it. The folder was empty because no profile was written.

M1 already ran Sunset three times and got 776, 790 and 791 lines, with the rounds unchanged. This pass did not spend another hour on that. The transcribe call uses beam size 5, a VAD filter, and no conditioning on the previous text. That is the call. It is not a measured cause of the spread.
