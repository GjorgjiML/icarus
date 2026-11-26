# M1 report: VOD timeline MVP

Branch `pango/m1-vod-timeline`, 2026-11-26, reference PC (Ryzen 7 5800X, RTX 3070 8 GB, Windows 11). Nothing pushed.

M1 works end to end in a running build. Pick a VOD on the Replays tab and choose the map. The rounds appear in about a
minute, and the comms fill in round by round while you watch. A VOD analysed before reopens from its cache without
starting the sidecar. What M1 can't claim yet is accuracy: round boundaries and transcripts haven't been scored
against corrected truth, because the truth files are still drafts waiting for a human pass (see the last section).

## Golden VODs

| VOD | Map | Length | Video | Audio |
|---|---|---|---|---|
| `scrim the one haven 30.06.2026 - Gjorgji` | Haven | 43.6 min | 1280x720, 60 fps, h264 | 1 stereo AAC track, game and voice mixed |
| `[SCRIM] ... Aether Esports (1113) - Youki` | Sunset | 45.3 min | 1280x720, 60 fps, h264 | 1 stereo AAC track, game and voice mixed |

Both are player-POV scrims that play all 24 rounds. Neither has a `.vrf`.

## Round detection

Measured with `pango-sidecar analyze`, cache cleared:

| | Haven | Sunset |
|---|---|---|
| Rounds found | 24 | 24 |
| Score path | 0-0 to 9-15, one point per round, no jumps | 0-0 to 11-13, one point per round, no jumps |
| Rounds stage time | 87 s (about 30x realtime) | 95 s (about 29x realtime) |
| Rounds flagged below 80 % | 13, 14 | 1, 16, 17, 24 |

Why the flags. Rounds at 0.67 had a score change that read cleanly in only 4 of the 6 frames after it. Sunset round 1
is at 0.5 because the recording starts in the middle of the first buy phase, so the start is the first readable
score, not the real buy start. The detector gave the same boundaries in all three runs on Sunset.

Not measured yet: boundary error against truth and the share of boundaries within 1 s. `eval rounds` needs the
corrected `truth/rounds.json`.

A round end is now dated to the first frame that shows the new score, even if the other side is unreadable in that
frame. At 720p this moved one boundary: Sunset round 9 now ends 0.5 s earlier, on the frame where the enemy 7
first appears.

## 1080p

Both matches also exist as 1080p recordings on the same timeline, so the 720p pass can label the 1080p frames.
`tools/label_digits.py paired` takes frames where the 720p score is settled (at least 3 s from a change, read at
confidence 0.75 or higher) and timer reads at 0.8 or higher. It aligns each 1080p crop and takes the median per
digit, which gives native templates in `sidecar/assets/digits/1080p/` (timer digits about 18x28 px, score digits
about 15x24 px). These numbers compare the 1080p reads with the 720p reads, not with truth.

| Templates | VOD | Frames where the two reads differ (ally / enemy / timer) | Median confidence | Rounds with identical boundaries |
|---|---|---|---|---|
| 720p scaled up (before) | Haven | 23 / 21 / 4 | 0.92 | 23 of 24 |
| 720p scaled up (before) | Sunset | 12 / 17 / 1 | 0.89 | 24 of 24 |
| 1080p trained on Sunset only | Haven | 19 / 12 / 4 | 0.93 to 0.95 | 24 of 24 |
| 1080p trained on Haven only | Sunset | 13 / 11 / 1 | 0.93 to 0.95 | 24 of 24 |
| 1080p trained on both (shipped) | Haven | 21 / 16 / 5 | 0.94 to 0.96 | 23 of 24 |
| 1080p trained on both (shipped) | Sunset | 11 / 11 / 2 | 0.95 to 0.96 | 24 of 24 |

Out of about 4,700 score reads and 3,600 timer reads per side on Haven, and 5,300 and 4,500 on Sunset. The rows
trained on one match and tested on the other are the honest ones. The shipped set has seen both VODs.

- All 48 rounds get the same number and winner at both sizes.
- The one Haven difference is round 18's start, 0.5 s later at 1080p. The timer fades in over one frame, and at
  1080p that frame reads just under the 0.6 confidence minimum.
- Rounds flagged at 0.67 on 720p (Haven 13 and 14, Sunset 16 and 17) score 0.83 to 1.0 at 1080p. The bigger digits
  read more cleanly through the end-of-round screen.
- The scaled 720p templates read Sunset's opening enemy 0 as 1. The native set reads it as 0, but only at 0.68.
- Scanning the top bar takes about 180 s per 1080p VOD (about 15x realtime), against about 90 s at 720p.
- 10 golden 1080p crops, the same frames as the 720p fixtures, all read correctly in the tests.
- A cached 1080p analysis made with the old templates rescans, because the template hash is part of the cache key.

## Comms

faster-whisper large-v3, float16 on CUDA, per-round windows, on the mixed game audio as recorded:

| | Value |
|---|---|
| Transcription speed | 9.0x realtime |
| Peak VRAM | 6559 MiB total, about 4.3 GB above the 2.2 GB the desktop already used |
| Model load | 4.5 s |
| Model download | 30 s for 3.1 GB, size and SHA-256 checked |
| Audio extraction to 16 kHz WAV | 2.2 s for a 45 min VOD |
| Lines | Haven 907, Sunset 776 to 791 depending on the run |
| Lines under 50 % confidence (dimmed in the UI) | Haven 200 (22 %), Sunset 156 (20 %) |
| Vocab corrections applied | Haven 37, Sunset 16 |

Transcripts are not reproducible run to run. Three runs on Sunset with the same code and input gave 776, 790 and 791
lines while the rounds stayed identical. I haven't looked into the cause.

Not measured yet: WER and VALORANT-term recall. `eval asr` needs the corrected `truth/transcript.json`. Expect WER
above the SPEC's 20 % target. The audio is game sound with voice mixed in, and separation is off.

## In the app

Measured with the drive harness on a debug build, model already downloaded, fresh analysis cache:

- Sunset (45.3 min): the review screen opens 58 s after Analyze, with all 24 rounds listed. The whole analysis
  finishes in 363 s, about 7.5x realtime end to end.
- Both VODs through the command line, including the truth drafts and frame strips: 689 s in total.
- Reopening an analysed VOD skips the sidecar entirely. The drive run found the review on its first check.

| Drive script | Steps | Result |
|---|---|---|
| `tool/drive/scripts/pango/review-cached.json` (rounds, seek, transcript follow, keys) | 28 | clean, 0 Flutter errors |
| `tool/drive/scripts/pango/review-live.json` (setup, live analysis, comms arriving) | 29 | clean, 0 Flutter errors |
| `tool/drive/scripts/pango/icarus-regression.json` (new strategy, 2 agents, `.ica` export and import) | 18 | clean, 0 Flutter errors |

Run them with `tool\drive\run.ps1 -Exe build\windows\x64\runner\Debug -Script <script> -Out <new folder>`. Set
`PANGO_ANALYSES_DIR`, `PANGO_MODELS_DIR` and `UV_CACHE_DIR` to real paths first, because `run.ps1` points
`LOCALAPPDATA` at its output folder.

The replay viewer is only checked as far as the Replays tab opening. There's no `.vrf` on this PC.

## Exit checks

| Check | Result |
|---|---|
| `uv run pytest` | 134 passed |
| `uv run ruff check .` | clean |
| `fvm flutter test test/pango` | 44 passed |
| `fvm flutter test` (all) | 5028 passed, 33 skipped, 0 failed (baseline 4984 passed, plus the 44 Pango tests), 5.8 min |
| `fvm flutter analyze` | 0 errors, 0 warnings. 86 infos, all in upstream test files; `lib/pango` and `test/pango` have none |
| `eval rounds` / `eval asr` | blocked on corrected truth |

## Bugs found while verifying

The first two showed up in the live drive run, the third when running eval. The unit tests missed all three. Each
one now has a test that fails without its fix.

1. The sidecar hung on its first real request. The app keeps the sidecar's stdin open, so the main thread sits in a
   blocking read on that pipe. On Windows, other calls touching the same handle then wait too, including the
   standard-handle checks native libraries make while they load. `probe_vod` imports numpy on a worker thread and
   never got past it. The sidecar now reads a private copy of stdin and points fd 0 at the null device. This would
   have hung every user on their first VOD.
2. The setup screen crashed between Analyze and the first progress event, a null check on the progress.
3. `eval asr` with no truth printed an all-null report and exited 0. It now fails with the same plain message as
   `eval rounds`.

The app also wrote requests in the Windows code page while the sidecar read UTF-8. Paths with non-ASCII characters
would have broken. Requests are UTF-8 now.

## Still approximate

- Side comes only from the user's answer about the starting side. Without it, rounds show no side.
- Buy end is the timer jumping into the combat range. It isn't checked against the barrier itself.
- A round whose buy start isn't seen gets an estimated start (previous end + 7 s, or the first readable score) and a
  warning.
- 1440p and 4K use the 1080p templates scaled up and are untested. The app says so for any VOD that isn't 720p or
  1080p.
- Only the `accurate` preset ran on real VODs. `fast` (large-v3-turbo, never downloaded) and `cpu` are untested.
- No speaker labels. Diarization isn't in M1.
- The site rule skips "a" before an area followed by "one" (so "a long one" stays as said). That also leaves
  "two a main one lit" unchanged.

## Environment notes

- **MSVC crash.** Since about 22:38 on 2026-11-26, the x64-hosted compiler (`c1xx.dll` 19.44.35229) on this PC
  crashes with 0xC0000409 on standard headers such as `<iostream>`. That breaks the media_kit plugin build. The
  untracked `build\windows\x64\Directory.Build.props` sets `PreferredToolArchitecture` to `x86`, which works around
  it. `flutter clean` deletes that file. A reboot or a Visual Studio Build Tools repair is the likely real fix.
- **Upstream network call.** The Icarus window chrome checks `sunkenintime.github.io` for desktop updates. It sends no
  Pango data, but it is a network request the app makes on start.
- **opencv-python** should become `opencv-python-headless` before packaging (noted in `THIRD_PARTY.md`).

## Waiting on you: the truth pass

The drafts and frame strips are in `sidecar/samples/{haven,sunset}/truth/`.

1. Check `rounds.draft.json` against the strips in `truth/strips/` and fix any start, buy end or end time that's off.
   Save it as `rounds.json`.
2. Listen to the rounds in `transcript.draft.json`, fix the text by ear, and save it as `transcript.json`.
3. Run `uv run python -m pango_sidecar.eval rounds --set samples` and `... eval asr --set samples` from `sidecar/`,
   and put the numbers in this report.

Until then, comparing the drafts with the detector would only measure the detector against itself.
