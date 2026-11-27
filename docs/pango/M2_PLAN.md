
# M2 plan: video-only VOD review, no manual work

Approved by Gjorgji on 2026-11-27. His amendment to `PROMPT_M2.md` (video file only, no manual work) overrides `PROMPT_M2.md` and SPEC wherever they conflict:
- **Input:** one video file, nothing else. Any common container works: MP4, MKV, MOV, WebM, AVI, M4V, FLV and MPEG-TS (`.ts`), with any codec ffmpeg decodes (H.264, HEVC, AV1, VP9). No `.vrf`, replay files, Riot API or match data.
- **No manual work:** no hand-labelled data, correction tool, truth pass or "waiting on you" steps.
- **Metrics:** proxy metrics only, labelled as such.
- **Stops:** I stop only for your OK on this plan and at the end of M2a, M2b and M2c.

## What this changes in SPEC (said loudly, edited in Step 0)
- **§8 accuracy targets:** these assume corrected truth, which will never exist under this amendment. M2 reports each §8 metric only where a synthetic held-out set or a proxy can measure it, and states what the proxy cannot prove. The real-video numbers are consistency checks, not accuracy.
- **§10 golden set and truth:**
  - The M1 truth pass is dropped. `truth/*.draft.json` stay as tool output and are never treated as truth.
  - M1 rounds and ASR get proxy scoring: score progression, timer consistency, 720p vs 1080p agreement, VALORANT-term recall and large-v3 vs turbo agreement.
  - The M1_REPORT "Waiting on you" section is replaced.
- **§3, §11 and §14, mode A:** `.vrf` fusion and `.vrf` ground truth are removed from M2. The `.icrp` container is still used, but only as Pango's own file format for CV positions, because it lets the existing Icarus replay drawing and page code run unchanged.
- **§14.2 data plan:** the gold set and `correct_minimap.py` are replaced by synthetic data, then pseudo-labels, then self-training. Calibration is automatic.
- **§14.5 speakers:**
  - Voice profiles persist across VODs. These are biometric-like personal data, so they stay local in `%LOCALAPPDATA%\IcarusPango\voices\`, are never uploaded, and can be deleted from the app (one "Forget voices" action).
  - Diarization is skipped with a warning when no HF token is set.

## Facts that shape the plan (from research)
- **Frames:**
  - The minimap sits at the top left, the same on attack and defense.
  - Allies are teal icons; visible enemies are red.
  - Icons are about 12 to 15 px at 720p, so 2 % of map width is about 5 px.
  - These are spectator recordings ("SWITCH PLAYER"). The top bar shows 5 + 5 portraits, which give the roster.
- **Transforms:** `sidecar/vocab/valorant.yaml` has the valorant-api transform per map. The axis order (u from game y, v from game x) gets checked automatically through the spawn-zone test and the overlay.
- **Container rules** (from [lib/replay/replay_document.dart](lib/replay/replay_document.dart) and [docs/replay-format.md](docs/replay-format.md)):
  - Header: `ICRP`, then u32 version 1 and the u32 JSON length (both little-endian), then JSON padded to 8 bytes, then 24-byte records (`i32 ms, f32 x, y, z, yaw, pitch`).
  - Movement `offset` counts bytes.
  - Integer fields must be JSON ints. Write JSON with `allow_nan=False`.
  - `match.mapPath` must contain the codename: `Triad` for Haven, `Juliett` for Sunset.
  - The reference writer to match is `icrp()` in [test/replay_test_support.dart](test/replay_test_support.dart).
- **Frozen players:** the frame builder holds a lost player at their last pose until the round ends. `cv_frames.dart` drops agents with no sample within 1.5 s, so no upstream edit is needed.
- **Code to reuse:**
  - Page building: `ReplayFrameBuilder.frameAt` with `agentIdOf('pango:<n>')`, which keeps ids stable across pages.
  - Strategy writing: the page logic of `LocalReplayCaptureStore._put`, then `createNewStrategy(local: true)` and one `LocalLibrary().changePages`.
  - Export: `zipStrategy` and `loadFromFilePath`.
  - Opening the editor: `StrategyView.open`.
  - Map view: `ReplayCanvas` with the `claimEditorState()` setup that `ReplayView` does.

```mermaid
flowchart LR
  icons["valorant-api icons + map art"] --> synth["synthetic generator"]
  synth --> train0["train v0"]
  vod["VOD video file"] --> crops["minimap crops 10 fps"]
  train0 --> pseudo["pseudo-labels: model + templates, tracked and filtered"]
  crops --> pseudo
  pseudo --> retrain["self-training, max 3 rounds"]
  retrain --> onnx["ONNX detector"]
  onnx --> trk["tracker + roster constraint"]
  trk --> cal["auto calibration to game cm"]
  cal --> icrp["pango.icrp"]
  icrp --> snaps["Round snapshots + .ica export"]
```

## Video formats (in Step 0, before M2a)
- **Picker and drag-and-drop:** extend `vodExtensions` in [lib/pango/match_review/match_review_setup.dart](lib/pango/match_review/match_review_setup.dart) from `mp4, mkv, mov, webm` to also take `avi, m4v, flv, ts`, and update the setup hint in [lib/pango/pango_strings.dart](lib/pango/pango_strings.dart), which currently says "MP4, MKV, MOV or WebM".
- **Clear errors:** a file ffprobe can't read, or one with no video stream, fails with a plain message. No other container-specific code; ffmpeg and media_kit (libmpv) handle the containers.
- **Codec check:** at probe time, warn when the codec is one the player may not decode smoothly on this PC. Analysis still runs, because ffmpeg decodes it.
- **Tests:**
  - **Every format:** a pytest builds a 3 s clip from a 720p fixture frame, remuxes it with ffmpeg into each container (and HEVC/VP9 where the local ffmpeg has the encoder), then checks that `probe_vod` and the top-bar crop pipeline give the same size, fps, duration and digit reads for every format. The clips are generated at test time and never committed.
  - **App side:** a Dart test checks the extension list and the drop filter.
- **Proxy check on a full VOD:** remux the Haven 720p VOD to MKV (stream copy, so no re-encode) and confirm the rounds come out identical to the original MP4. The VOD id differs by design, because it hashes the file's bytes.
- **SPEC:** §3 and §4 say "video file" instead of "MP4", listing the tested containers.

## Step 0 (before code)
- Create the branch `pango/m2-minimap-snapshots` from `pango/m1-vod-timeline`.
- Record the baseline counts in [docs/pango/BASELINE.md](docs/pango/BASELINE.md). M1 ended at 134 pytest and 5028 Flutter tests.
- Write `docs/pango/M2_PLAN.md`.
- Make the SPEC amendments above, and add a pointer from `PROMPT_M2.md` to the amendment.
- Add the video-format support above, with its tests.
- Commit and wait for your OK.

## M2a: minimap data + model (sidecar only)
- **A0, census (automatic):**
  - Sample frames from both VODs at 720p and 1080p across round phases, located by the M1 round boundaries.
  - Locate the minimap ROI from the variance and edge statistics of the stable map art across frames, and check that the minimap never rotates or zooms by registering frames against each other.
  - Find the marker kinds (ally, enemy, watched-player marker or cone, spike, dead) by clustering connected blobs by colour and shape.
  - Write `docs/pango/M2_GLYPHS.md` with crops and the class list.
  - Add `minimap` and `roster` ROIs to [hud_layout.py](sidecar/src/pango_sidecar/pipeline/hud_layout.py).
- **A1, assets and calibration (automatic):**
  - `tools/fetch_assets.py` caches valorant-api icons and map art for every map in `%LOCALAPPDATA%\IcarusPango\assets_cache\`, choosing the icon variant by template score against real glyphs.
  - `pipeline/minimap_calibration.py`, per VOD:
    - Builds a clean median minimap background from many frames (markers removed by the median).
    - Matches it to the map art with ORB/AKAZE features plus RANSAC, then refines with ECC.
    - Converts UV to game cm via the vocab transform.
    - Projects to Icarus world through a Python port of `_nativeToAttackSvg` and the view-box fit, with a Dart-parity test.
  - Automatic acceptance: the inlier count, the residuals, and allies at barrier drop landing in their spawn callout region for at least 90 % of rounds. On failure it falls back to the other axis order and records which one passed.
  - Outputs: an overlay PNG and the residuals.
- **A2, roster:** `pipeline/roster.py` matches the top-bar portraits against agent icons. It gives the 10 lobby agents and the team split with a confidence per slot, voting across many frames.
- **A3, synthetic data:** `sidecar/train/` is its own uv project (CUDA 12 torch) containing `pango_train/synth.py`.
  - Backgrounds: the median minimap backgrounds from the VODs, plus map art rendered in minimap style for every other map.
  - Markers: icons with team rings, dead markers and utility clutter.
  - Augmentation:
    - Geometry: scale for 720p and 1080p, small rotation, overlap and occlusion.
    - Image quality: blur, H.264 recompression, gamma and colour shifts.
    - HUD overlays: cones, pings, callout text and the circular fade.
  - Ground truth comes by construction. The generator is seeded, and each dataset gets a manifest with hashes under `%LOCALAPPDATA%\IcarusPango\datasets\minimap\v<N>\`.
- **A4, model and bake-off:**
  - `pango_train/{model_centernet.py, train.py}`: heatmap, offset, agent and team heads, about 1 to 3 M parameters, trained from scratch with AMP, seeded, ≤ 2 h per run.
  - `bench_yolox.py` (YOLOX-tiny) and `bench_rfdetr.py` (RF-DETR Nano) train on the same data with the same budget. Each install is time-boxed to 45 min.
  - The choice weighs synthetic-test ID accuracy, position error, the real-VOD proxy checks, latency, ONNX simplicity and licence.
- **A5, pseudo-labels and self-training:** `pango_train/pseudo.py` combines model and template detections.
  - A detection is kept only when it passes every filter:
    - it is tracked for 5 or more frames;
    - its speed is within agent limits;
    - it falls inside the walkable mask, taken from the map-art alpha;
    - its agent is in the lobby roster;
    - it is the only one of that agent on its team;
    - its confidence is above the threshold chosen on synthetic val.
  - Each round of the loop retrains on synthetic data plus pseudo-labels. It stops after 3 rounds, or earlier when synthetic val or the real-VOD proxy score stops improving.
  - Splits by round: pseudo-labels come from rounds 1 to 16 only. Rounds 17 to 24 of each VOD stay unseen for the proxy checks, plus leave-one-VOD-out runs.
- **A6, export and inference:**
  - `tools/export_model.py` writes ONNX plus a manifest (sha256, classes, input size, data hash, commit, metrics, licence) to `%LOCALAPPDATA%\IcarusPango\models\minimap\<name>-<semver>\`, pinned in code like `asr.MODELS`.
  - `pipeline/minimap.py` runs on onnxruntime CPU, with the roster mask and the once-per-team rule. `onnxruntime-gpu` (a CUDA 12 build) becomes an extra only if it works with the existing wheels; otherwise I'll say so.
  - Weights come from your own training runs, since nothing is downloaded. The app says when no model is present.
- **A7, tracker:** `pipeline/minimap_tracker.py` uses Hungarian matching and a Kalman filter. Gaps of 1.5 s or less are filled at lower confidence; nothing is invented beyond that.
- **A8, `eval minimap`, two labelled sections:**
  - **Synthetic held-out test** on seeds and maps never used in training: mAP@0.5 with a centre match within 2 % of map width, per-detection and per-track ID accuracy, position error in px, % of map width and Icarus units, and speed in ms/crop on CPU and GPU.
  - **Real-video proxy checks** on the unseen rounds:
    - track continuity and ID switches;
    - impossible jumps;
    - out-of-map positions;
    - share of rounds where allies start in the correct spawn;
    - 720p vs 1080p position agreement in Icarus units;
    - roster coverage, meaning the share of the 5 allies seen per frame.
  - What the proxies can't prove: absolute position error, and whether a consistent but wrong ID is wrong.
- **Tests:**
  - The generator is deterministic for a seed.
  - Calibration on a synthetic homography, plus Dart-parity projection values.
  - Roster matching on fixture crops.
  - The pseudo-label filters on synthetic tracks.
  - The tracker on dropouts and crossings.
  - Torch-vs-ONNX parity.
  - Metric cases computed by hand.
- **Budgets:** synthetic generation about 30 min; the bake-off 3 × 2 h; self-training up to 3 × 2 h; leave-one-VOD-out 2 × 2 h. That's 12 to 16 h of unattended GPU time in total.
- **Exit:**
  - Synthetic-test numbers against the §8 targets, and the real-VOD proxy numbers labelled as proxies, with the top error causes.
  - The model is ≤ 20 MB and the speeds are measured.
  - pytest and ruff are clean in `sidecar/` and `sidecar/train/`.
  - Then `M2_REPORT.md`, a commit, and **stop for review**.

## M2b: round snapshots in Icarus
**Sidecar:**
- **B1, `minimap` stage:** added to `run.py` `STAGES`. The cache key includes the model version, the calibration and the roster. It runs at 10 fps, emits `positions` events per round, and is cancellable.
- **B2, `.icrp` writer and models:**
  - `pipeline/icrp_writer.py` writes players `pango:<n>` with agent UUIDs from the roster, Blue = ally and Red = enemy, plus rounds with `startMs`, `combatStartMs` and `endMs`.
  - `analysis.json` gains `positions` and `players` additively, in both pydantic and Dart.
  - The Python writer creates a tiny committed fixture, and a Dart test reads it with `ReplayDocument.fromBytes`.
- **B3, side inference:** the user's answer if given, else the allies' centroid at barrier drop against the spawn callouts (`sideSource: "cv"`).
  - Proxy check: the inferred sides must be consistent with halftime, swapping exactly once between rounds 12 and 13.

**Dart:**
- [lib/pango/model/analysis.dart](lib/pango/model/analysis.dart): add `positions` and `players`, then regenerate `.g.dart`.
- `lib/pango/timeline/round_snapshots.dart`:
  - Steps every 2.5 s from barrier drop (`vodBuyEndMs`; if unknown, buy start + 30 s with a warning) to round end, plus a last page at round end. The plant is named in the page title when known.
  - Includes step ↔ VOD time and the nearest step.
- `lib/pango/timeline/cv_frames.dart`: `frameAt`, `PlacedViewConeAgent` to `PlacedAgent`, and dropping stale tracks.
- `lib/pango/export/round_strategy_builder.dart`: all pages in memory, one `changePages`, page names `m:ss.s`, optional `PlacedText` for the comms of that 2.5 s.
- `lib/pango/export/export_round.dart`: a round to `.ica` via `zipStrategy`, and a folder export for the match.
- **UI:** a Round snapshots tab in [match_review_screen.dart](lib/pango/match_review/match_review_screen.dart) using `ReplayCanvas`.
  - Step controls and autoplay at 0.5x, 1x, 2x and 4x, with 2.5 s ticks.
  - Two-way sync with the VOD and the transcript.
  - Buttons: Export round (.ica), Export match, Open in Icarus.
  - Low-confidence or interpolated agents are dimmed.

**Tests:**
- pytest: stage caching, the `.icrp` round trip, side inference.
- Dart: grid maths (including a round with no barrier drop), frame conversion, the builder (page count, stable ids, names, positions inside the map), `.ica` export then import with equal pages, stepper sync.
- Drive: `tool/drive/scripts/pango/round-snapshots.json` (open the cached review, step, autoplay, export, import, edit one page), plus the existing three scripts.

**Measure:**
- Stage time.
- Build time for a 100 s round.
- Open time for that 40-page strategy vs a hand-made strategy of the same size.
- Proxy snapshot checks on the 2.5 s grid:
  - agents shown per step;
  - steps with impossible jumps;
  - 720p vs 1080p snapshot agreement in Icarus units.

**Exit:** on both VODs, a real round exported, re-imported and edited in Icarus. The Icarus editor, replay viewer and `.ica` round trip are unaffected. Then **stop for review**.

## M2c: speaker labels (automatic)
- **C1, worker:** `pango_sidecar/workers/diarize.py` runs as its own process after ASR, with a CPU fallback, and is cancellable. It uses pyannote community-1 through the `diarize` extra.
  - **Without an HF token:** diarization is skipped with a warning and the analysis continues.
  - **With a token:** the token is entered once in the app, stored locally and never logged. The model downloads only after you agree in the app, with size and hash checked.
- **C2, voice profiles:**
  - Per-speaker embeddings are averaged into profiles in `%LOCALAPPDATA%\IcarusPango\voices\`.
  - New VODs match clusters to existing profiles by cosine similarity, against a threshold set from the within-VOD vs between-cluster distance distributions. That way "Speaker 2" is the same person across VODs.
  - The app offers a "Forget voices" action.
- **C3, on-screen names:** check the frames for VALORANT's in-game voice indicator. If it appears, OCR the name while someone speaks and attach it to the overlapping cluster; if it never appears, I'll report that.
- **C4, assignment and UI:**
  - `Segment.speaker` by largest overlap; `transcript.diarization` is added additively.
  - Speaker colours and names in the transcript panel, with an optional rename.
  - The speaker is shown on the matching agent in the snapshots when a name maps to a roster agent.
- **C5, proxy metrics:**
  - Cluster count per VOD, the speech share per speaker, how stable profile matches are between the 720p and 1080p audio of the same match, and agreement with on-screen names where they exist.
  - No DER, since there are no labels. I'll say so.
  - A 1 h time-box on why M1 transcripts differ run to run.
- **Then stop for review.**

## Risks
- **Proxy limits:** proxy metrics can't catch a confident, consistent wrong ID. The synthetic set is the only absolute measure, and it may be optimistic for real video.
- **Pseudo-label drift:** self-training can reinforce errors. The filters, the stop on non-improvement and the held-out rounds limit this.
- **Small icons:** tiny 720p icons limit position error, so results are reported per resolution.
- **Maps without VODs:** they rest entirely on synthetic data.
- **Calibration failure:** if feature matching fails on a map, the spawn check catches it, and the stage warns instead of guessing.
- **Installs and drivers:** an `onnxruntime-gpu` CUDA mismatch leaves CPU as the default; benchmark installs are time-boxed; the MSVC workaround file stays in place (if the toolchain breaks, I stop and report the fix).
- **Global editor state:** `ReplayCanvas` claims global editor providers, so the tab mirrors `ReplayView` and restores the state on leaving.
- **Licences and assets:** Riot assets stay in `assets_cache` and never go in git. Voice profiles are local and deletable.

## Bookkeeping for every part
- Update THIRD_PARTY (onnxruntime, scipy, torch for training only, YOLOX, rfdetr, pyannote) and MODIFIED_FILES.
- Update SPEC wherever reality differs.
- Update AGENTS.md (the `sidecar/train/` layout, video-file-only scope).
- Small `M2a: ...` commits. Never push.
