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

The synthetic score is optimistic. Combat frames still miss icons. A snapshot keeps the confidence and leaves a missed icon missing. Names on a real VOD still change along a track.

## M2b, full videos on the GPU

The driver reports CUDA 13.1. `onnxruntime-gpu` 1.32 looks for `cublasLt64_13.dll`, which is not in the CUDA 12 wheels used by speech recognition. The `gpu` extra installs that library, and `preload_dlls` loads it before the session starts. A 320 px crop then runs on `CUDAExecutionProvider` in 4.9 ms, after a short warmup. The same crop was 78 ms on CPU. TensorRT is listed by the package and is not selected.

Each video was read at 10 fps from round start to round end. Tracks shorter than 5 frames were dropped. A new track starts after a gap, so a person who leaves the minimap and comes back is a new player. That is why the player lists are long.

| | Minimap stage | Tracks kept | Drawn |
|---|---|---|---|
| Haven 720 | 156.8 s | 1077 | 966 |
| Sunset 720 | 177.1 s | 1408 | 1257 |
| Haven 1080 | 193.4 s | 1149 | 1033 |
| Sunset 1080 | 274.4 s | 1401 | 1234 |

Reading the scoreboard on the 1080p files took 93.4 s on Haven and 96.5 s on Sunset. Those reads were not cached. The minimap stage itself stayed under the 5 minute budget on all four. Sunset 1080 was the slow one, at 4.6 minutes.

On the 2.5 s grid, an icon is shown when its latest sample is at most 500 ms old. That is the gap the replay reader will draw.

| | Steps | Agents per step, mean | Median | Empty steps | Steps faster than 15 m/s |
|---|---|---|---|---|---|
| Haven 720 | 614 | 2.78 | 3 | 40 | 2 of 1115 |
| Sunset 720 | 734 | 3.18 | 3 | 27 | 1 of 1587 |
| Haven 1080 | 614 | 2.99 | 3 | 33 | 0 of 1192 |
| Sunset 1080 | 734 | 3.46 | 3 | 25 | 0 of 1776 |

A typical step shows about 3 icons. Haven round 1 at 720p built 23 pages in 45 ms. The counts on those pages were 3, 2, 3, 3, 2, 2, 3, 9, 4, 3, 3, 4, 5, 5, 3, 4, 3, 3, 3, 2, 2, 3, 3. A synthetic 100 s round, 41 pages of 10 agents, built in 22 ms. The budget is 2 s.

The drive scripts opened both cached 720p reviews. Each exported round 1, imported that `.ica`, opened it in the editor, and added one agent. Both runs were clean, with no Flutter errors. Haven opened as Attack. Sunset opened as Defense, which is the side read at the barrier. The open from the snapshots button took 1.1 s on Haven and 1.0 s on Sunset, and that time includes building the pages. A hand-made Haven strategy of 23 pages, opened from the library the way a player does, painted in 276 ms median and 449 ms at worst, over 5 runs. A 5 second interval is not needed.

720p and 1080p were compared at the same time after the barrier, nearest icon to nearest icon. A pair farther than 80 Icarus units was left unmatched. Haven matched 1520 icons across 567 steps, median 3.04 units, 90th percentile 9.25, with 114 left unmatched. Sunset matched 2131 across 704 steps, median 1.72, 90th percentile 6.55, with 127 unmatched. This says the two resolutions put icons in similar places. It does not say the icon is the same player.

A side is inferred only when at least 3 allies sit within 400 ms of the barrier. Haven 720 read attack on rounds 1, 2 and 7 through 12, and defense on round 14. Round 13 did not have 3 allies, so the swap is the first known side after round 12, not a reading of round 13 itself. Most of the second half had no side. Haven 1080 agreed through round 23 and then read attack on round 24. Sunset, at both heights, read defense through round 12 where a side existed, attack from round 16 or 17, and defense again on round 24. The asked check was one swap, between rounds 12 and 13. None of the four videos produced that pair. The first half and the second half do point opposite ways when a side exists, and round 24 on Sunset and on Haven 1080 points back the wrong way.

## M2c, speakers

The account accepted the gated model, and the pinned `speaker-diarization-community-1` revision `3533c8cf` is on disk with the size and SHA-256 checks passed. The download stays a separate step. The worker runs on CUDA, telemetry forced off, and reads the WAV itself because torchcodec 0.7 cannot load this machine's FFmpeg 8. Haven took 107 s at 720p and 106 s at 1080p. Sunset took 88 s and 84 s.

Haven produced 8 clusters. Sunset produced 6. A team is 5, so the extra clusters stay in the result. The labels are Speaker 1 through Speaker N. Haven labelled 895 of 907 lines. Sunset labelled 776 of 791. The rest had no overlapping speech. Speech time on Haven: Speaker 6 563.9 s, Speaker 4 270.2 s, Speaker 5 212.2 s, Speaker 7 198.1 s, Speaker 2 118.7 s, Speaker 3 114.9 s, Speaker 8 28.5 s, Speaker 1 11.4 s. On Sunset: Speaker 18 446.3 s, Speaker 19 375.6 s, Speaker 17 374.8 s, Speaker 20 149.9 s, Speaker 22 36.7 s, Speaker 21 31.8 s.

Same-cluster crops were scored against that cluster's centroid. Six Haven clusters had a median of 0.746 to 0.868. Two clusters did not: medians 0.23 and 0.08, so they were left out of the threshold. The closest two different Haven centroids scored 0.608. The threshold is the midpoint, 0.677. Nobody labelled the speakers by hand, so the numbers above are the score: cluster count, speech time, and the cross-resolution cosine.

The 1080p audio of each match matched every 720p cluster at cosine 1.0, and the speech durations matched to 0.1 s, so the two heights are the same comms track. The best wrong Haven pair was 0.608, the best wrong Sunset pair 0.549, and the best Haven-to-Sunset pair 0.448. With the 0.677 threshold, all 8 Haven clusters and all 6 Sunset clusters kept their 720p labels. Profiles for the duplicates were merged. They live in `%LOCALAPPDATA%\IcarusPango\voices` and Forget voices still deletes that folder. No on-screen name was attached.

Eight frames from the Haven 720 video, spread from about 1:38 to 38:20, were looked at during comms. The bottom left names the watched player, MunZi or Grotz, with SWITCH PLAYER under it. One buy-phase frame also shows a broadcast chat line. No frame showed a talking-name chip, so no on-screen name was attached to a speaker.

Sunset was transcribed twice with large-v3, at 21:20Z and 22:19Z on 26 Nov, same round boundaries. The runs have 791 and 790 lines. 584 lines match within 400 ms. 128 share that window and differ in text. About 78 lines exist on only one side. The pairs are punctuation, "three" against "3", and a line that swallows the next phrase or drops it. The call is beam size 5, a VAD filter, and no conditioning on the previous text. That is the spread. It is not a wrong round boundary.
