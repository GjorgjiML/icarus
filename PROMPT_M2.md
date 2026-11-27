# Kickoff prompt for Cursor — Milestone 2 (minimap model, round snapshots in Icarus, speaker labels)

> **Amended 2026-11-27 by the owner: video file only, zero manual work.** Input is one video file (MP4, MKV, MOV,
> WebM, AVI, M4V, FLV or TS) and nothing else: no `.vrf`, replay or match data, so mode A fusion and `.vrf` truth are
> dropped. No hand labelling, correction tool or truth pass: training data is synthetic plus pseudo-labels with
> self-training, calibration is automatic, and real-video results are proxy metrics. Speakers are clustered
> automatically (skipped without a Hugging Face token). The amendment overrides this prompt where they conflict;
> the agreed plan is `docs/pango/M2_PLAN.md` and SPEC §1 "M2 amendment".

Paste everything below the line into Cursor Agent (project root: `C:\Users\Administrator\icaruspango`).

---

You are working in the Icarus Pango repo (a fork of SunkenInTime/icarus). M1 is built on branch `pango/m1-vod-timeline`.
Create `pango/m2-minimap-snapshots` from it and work there. First read, in this order: `AGENTS.md`, `SPEC.md` (all of it;
**§11 and §14 define this milestone**), `docs/pango/M1_REPORT.md`, `docs/pango/M1_PLAN.md`, `CONTEXT.md`, `DESIGN.md`,
`docs/replay-format.md`, `docs/vision-model.md` (map transforms), then the code this milestone builds on:

- Sidecar: `sidecar/src/pango_sidecar/pipeline/run.py` (`analyze`, `STAGES`, stage cache, `ctx.emit("round"|"segments")`),
  `frames.py` (`iter_crops`), `hud_layout.py` (`REF_ROIS`, `layout_for`, `Rect`, ROI overrides), `rounds.py`, `models.py`
  (`Analysis`, `Round`, `Segment.speaker`, `positions`, `players`), `export.py`, `eval.py`, `protocol.py`, `asr.py` (`MODELS`
  pinning pattern), `vocab/valorant.yaml` (`generated.maps.<Map>.transform`, agents), `tools/label_digits.py`.
- Dart Pango: `lib/pango/model/analysis.dart`, `match_review/match_review_session.dart`, `match_review_screen.dart`,
  `sidecar/sidecar_client.dart` (`SidecarEvent` types), `timeline/transcript_sync.dart`.
- Icarus replay stack, which this milestone **reuses instead of re-implementing**: `lib/replay/replay_document.dart`
  (`ReplayDocument.fromBytes`, `ReplayMovementTrack`: 24-byte records = int32 ms + 5 float32), `replay_frame.dart`
  (`ReplayFrameBuilder.frameAt`, `agentIdOf`), `replay_playback.dart`, `replay_map_projection.dart`, `replay_agents.dart`
  (`replayAgentsById`), `replay_capture.dart` (`ReplayCapture`, `LocalReplayCaptureStore._put`), `lib/widgets/replay/replay_canvas.dart`.
- Icarus strategy model: `lib/providers/strategy_page.dart` (`StrategyPage`), `lib/strategy/strategy_models.dart` (`StrategyData`),
  `lib/const/placed_classes.dart` (`PlacedAgent`, `PlacedViewConeAgent`, `PlacedText`), `lib/const/agents.dart` (`AgentType`, `AgentState`),
  `lib/providers/strategy_provider.dart` (`createNewStrategy({map, name, local})`), `lib/strategy/local_library.dart`
  (`LocalLibrary().changePages`), `lib/strategy/strategy_import_export.dart` (`StrategyImportExportService.zipStrategy({id, outputFilePath})`,
  `loadFromFilePath`, `exportFolder`), `lib/const/coordinate_system.dart` (`worldHeight` = 1000), `lib/const/maps.dart`.
- Drive harness: `tool/drive/`, `lib/dev/drive/drive.dart`, `tool/drive/scripts/pango/*.json`.

## What I want (in my words, tightened)
1. Minimap tracking from the VOD: positions of every agent over time, VOD-only (mode B), and the same output shape when a `.vrf` exists (mode A).
2. Each round shown as a sequence of **strat snapshots every 2.5 s** (round time 0:00, 0:02.5, 0:05 …). Each snapshot is a new Icarus view
   of where the agents are, on the Icarus map, built from Icarus's own strategy/page model. Stepping and autoplay stay in sync with the
   VOD and the transcript. A round exports as a normal `.ica` whose pages I can edit in Icarus.
3. Speaker labels (diarization) on the comms.
4. A **local PyTorch model** that finds and identifies agents on the minimap (and other markers where useful), runs locally in the sidecar
   and drives the snapshot building. Includes auto-labelling, synthetic data, a small human correction tool, training scripts, pinned
   weights outside git, ONNX export, speed targets, metrics against a corrected truth set, and pixel → Icarus map calibration per map.

The golden VODs are Haven and Sunset scrims at 720p and 1080p, no `.vrf`, mixed audio. Everything stays local.

## Ground rules for this milestone
- All `AGENTS.md` hard rules still apply (local only, never push to `upstream`, don't break Icarus, licences, no invented accuracy).
- **Torch stays out of the shipped sidecar.** Training lives in its own uv project `sidecar/train/`; the sidecar runs ONNX Runtime.
- **No AGPL/GPL in anything that ships.** Ultralytics YOLO may be used only as a clearly labelled, non-shipping benchmark. RF-DETR only the
  Apache-2.0 sizes (Nano–Large). Record every new dependency in `docs/pango/THIRD_PARTY.md`.
- **Datasets, frames, icons, checkpoints and weights live outside git** (`%LOCALAPPDATA%\IcarusPango\...`, see SPEC §14.2). valorant-api.com
  icons and map art are Riot assets: fetch at dev time, never commit. Commit only tiny test fixtures (a handful of small crops).
- Prefer reusing the Icarus replay stack over writing new map-drawing or page-building code. If an upstream file must change, keep the diff
  tiny and list it in `docs/pango/MODIFIED_FILES.md`.
- Do not change the Hive/library format. Snapshots become ordinary strategies through existing library APIs, in **local mode only**.
- Anything marked *verify* in SPEC §14 must be checked on real frames and recorded; if reality differs, change SPEC.md and say so loudly.
- Environment: the x64 MSVC compiler crash noted in `M1_REPORT.md` may still need `build\windows\x64\Directory.Build.props`
  (`PreferredToolArchitecture` = `x86`); `flutter clean` deletes it. If the toolchain is broken, stop and tell me the fix instead of working around it.
- Work **one sub-milestone at a time**. At the end of M2a, M2b and M2c: update `docs/pango/M2_REPORT.md` with measured numbers only,
  run the checks listed under "Definition of done", commit, and **stop for my review**. Do not start the next part until I say so.

## Step 0 — before any code
1. Baseline: `git status`, `fvm flutter pub get`, `fvm flutter test test/pango` and `fvm flutter analyze`; in `sidecar/`: `uv sync --extra dev --extra asr`,
   `uv run pytest`, `uv run ruff check .`, `uv run pango-sidecar --selftest`. Record counts in `docs/pango/BASELINE.md` (M1 ended at 134 pytest,
   5028 Flutter tests passed). Check `nvidia-smi` (RTX 3070 8 GB expected) and tell me anything missing with the exact install command.
2. Check `sidecar/samples/{haven,sunset}/truth/`. If `rounds.json` and `transcript.json` (the corrected versions of the `*.draft.json`) are missing,
   tell me clearly: M2 may use the drafts for development, but **no metric computed against a draft may be reported as accuracy**. Ask me for the
   VOD paths if the samples are not where you expect them.
3. Write `docs/pango/M2_PLAN.md`: for M2a, M2b and M2c the files to add or change, the test list, risks, how long each training run is budgeted,
   how many frames I must correct by hand (and roughly how long that takes me), and the exact evaluation protocol (splits, thresholds, metrics).
   Show it to me and **wait for my OK**.

## Part A — M2a: minimap data + model (sidecar only)
A0. **Glyph census** (SPEC §14.1). Pull full frames from both VODs at 720p and 1080p across several rounds (buy phase, mid round, post-plant,
    after kills). Establish what the minimap shows in these recordings (both teams or allies only, the watched-player marker and cone, spike,
    dead players, utility icons), its exact ROI at each resolution, whether it ever rotates or changes zoom, and where the roster portraits are in
    the top bar. Write `docs/pango/M2_GLYPHS.md` with crops and fix the class list. Add minimap ROI(s) to `hud_layout.py` (`REF_ROIS` style,
    scaled by height, overridable like the top bar).
A1. **Assets and calibration.** Dev tool `sidecar/tools/fetch_assets.py` downloads agent icons and map art from valorant-api.com into
    `%LOCALAPPDATA%\IcarusPango\assets_cache\` (determine by template-match score which agent image matches the minimap glyph; don't assume).
    `pipeline/minimap_calibration.py`: register the minimap crop to the map image per map and per VOD, then minimap UV → game centimetres
    (the per-map transform in `vocab/valorant.yaml`) → Icarus world via the same maths as `lib/replay/replay_map_projection.dart`
    (read it; replicate its conventions, don't guess axes). Report residuals in Icarus map units and % of map width, and add an overlay image
    (registered minimap over the Icarus map art) I can eyeball. Sanity check: allies at barrier drop fall inside their spawn.
A2. **Bootstrap labeller** (`pipeline/minimap_templates.py`): multi-scale template matching with team-ring masks, roster-restricted, NMS,
    temporal consistency → "silver" labels with confidences, plus `eval minimap --labeller templates` as the **baseline** the model must beat.
A3. **Synthetic data** (`sidecar/train/pango_train/synth.py`): seeded and reproducible, as in SPEC §14.2 (composites on map art and real
    backgrounds, overlap, scale for both resolutions, blur/gamma/H.264 recompression, cones, pings, circular-fade edge, callout text).
    Dataset manifests with hashes under `%LOCALAPPDATA%\IcarusPango\datasets\minimap\v<N>\`.
A4. **Correction tool** `sidecar/tools/correct_minimap.py` (stdlib tkinter or OpenCV, local only, no network, no new GUI framework):
    4× zoomed crop, predictions pre-filled, click to add/move/delete, key to set class, next/prev frame, autosave to
    `samples/<vod>/truth/minimap/<ms>.json`, a frame picker that favours low-confidence and detector-vs-template disagreement frames and
    includes two complete rounds per VOD on the 2.5 s grid. Unit-test the file format and picker. When the tool is ready, **tell me exactly how
    many frames to correct and give the command to launch it**; continue with training on silver + synthetic in the meantime.
A5. **Model + training** in `sidecar/train/` (own `pyproject.toml`/`uv.lock`, CUDA 12 PyTorch): the CenterNet-style net from SPEC §14.2 trained
    from scratch, AMP, seeded, ≤ 2 h per run, configs under `sidecar/train/configs/`, logs and checkpoints outside git. Run the **bake-off** with the
    same data and budget: your net vs YOLOX-tiny/s and RF-DETR Nano or Small (and, if you want an upper bound, Ultralytics marked "not shippable").
    Choose on ID accuracy, position error, latency, ONNX export simplicity and licence. Write the decision and the table in `M2_REPORT.md`.
A6. **Export + inference**: `tools/export_model.py` writes ONNX (opset that ONNX Runtime CPU and CUDA both run) plus `manifest.json` (sha256,
    classes, input size, training-data hash, git commit, metrics, licence) to `%LOCALAPPDATA%\IcarusPango\models\minimap\<name>-<semver>\`; pin it in
    code like `asr.MODELS`; `pipeline/minimap.py` runs it with `onnxruntime` (add `onnxruntime` to the sidecar deps; optional GPU extra only if it
    actually works with the CUDA wheels already in use, otherwise say so). Roster conditioning and the once-per-team constraint at inference.
A7. **Tracker** (`pipeline/minimap_tracker.py`): Hungarian + Kalman, gap filling ≤ 1.5 s marked lower confidence, no invented positions beyond that.
A8. **`eval minimap`** in `eval.py`: mAP@0.5 (centre-point match within 2 % of map width), per-detection and per-track ID accuracy, position
    error (px, % map width, Icarus map units), ID switches, ms/crop (CPU and GPU, batch). Val and test reported separately plus leave-one-VOD-out.
Tests: synthetic generator is deterministic for a seed; calibration maths on a synthetic homography; template labeller on a few fixture crops;
tracker on synthetic tracks with dropouts and crossings; torch-vs-ONNX parity; correction-file schema; metrics unit tests with hand-computed cases.
**Exit criteria for A** (SPEC §8/§9): targets met on the corrected held-out set, or missed numbers reported honestly with the top error causes and a
proposed fix; model ≤ 20 MB; speed targets measured; `uv run pytest` and `uv run ruff check .` clean in both `sidecar/` and `sidecar/train/`.
Then **stop for review**.

## Part B — M2b: round snapshots in Icarus
B1. **Pipeline stage `minimap`** in `run.py` (`STAGES` gains it; cached with model version + calibration in the key; streams
    `{"event": "positions", "round": i, ...}` as rounds finish; cancellable; `ctx.progress`). Reuse `frames.iter_crops` at 10 fps.
B2. **`pango.icrp` writer** (`pipeline/icrp_writer.py`): the synthetic decoded replay of SPEC §5/§14.3 in exactly the container
    `docs/replay-format.md` specifies (read `native/replay/src` and `lib/replay/replay_document.dart`, including `ReplayQuality`, for what the reader
    needs). Players `pango:<n>` with valorant-api agent UUIDs from the roster, teams Blue (ally) / Red (enemy), rounds with `startMs`,
    `combatStartMs`, `endMs`, `attackingTeam`, movement records. Round-trip test: the Dart `ReplayDocument.fromBytes` must read what Python writes
    (generate a fixture with Python, commit a tiny one, test in Dart). Update `analysis.json` `positions` and the Dart/pydantic models additively.
B3. **Side inference** per round (user answer first, else nearest spawn callout of the allies' centroid at barrier drop), evaluated against the
    user's answer, with `sideSource: "cv"`.
B4. **Mode A fusion**: link a `.vrf` (decoded by the existing `native/replay` path), align VOD time to replay time per round from the CV round
    boundaries, report the residual, and feed `ReplayFrameBuilder` the real document. No real VOD + `.vrf` pair exists, so cover it with a
    fixture-based test and mark it **unverified on real data** in the report and in the UI.
B5. **Dart round snapshots** under `lib/pango/timeline/` and `lib/pango/export/`:
    - `round_snapshots.dart`: pure functions for the 2.5 s grid (origin = barrier drop, optional "Spawn" page, last page at round end, plant
      label), step ↔ VOD time mapping, nearest-step lookup; fully unit-tested including a round with no barrier-drop time.
    - `cv_frames.dart`: wraps `ReplayFrameBuilder.frameAt` and converts `PlacedViewConeAgent` → `PlacedAgent` (no cones from CV).
    - `round_strategy_builder.dart`: builds one `StrategyData` per round: `createNewStrategy(map:, name:, local: true)`, then all pages in memory
      (copy the page-building logic of `LocalReplayCaptureStore._put`, don't call it page by page), written **once** with `LocalLibrary().changePages`.
      Stable agent ids per track across pages so Icarus's page transitions animate. Page names `m:ss.s`; optional transcript text per page as `PlacedText`.
    - `export_round.dart`: round or whole match → `.ica` via `zipStrategy`, folder export for the match.
B6. **UI** in the Match Review screen (follow `DESIGN.md`): a **Round snapshots** tab drawing the current step with the existing replay map widgets
    (study `ReplayCanvas`; reuse it by feeding it the `pango.icrp` document), step back/forward, autoplay 0.5×/1×/2×/4×, scrubber ticks every 2.5 s, and
    two-way sync with the `VodPlayer` and the transcript list (`transcript_sync.dart`). Buttons: **Export round (.ica)**, **Export match**, and
    **Open in Icarus** (opens the generated strategy in the editor). Show confidence: dim agents whose track is low-confidence or interpolated.
Tests: pytest for stage caching, icrp round trip and side inference; Dart tests for grid maths, frame conversion, strategy builder (page count, ids stable,
names, positions inside the map), `.ica` export → `loadFromFilePath` import → equal pages, stepper sync; a drive script
`tool/drive/scripts/pango/round-snapshots.json` (open cached review, step, autoplay, export, import, edit one page) plus the existing three scripts.
Measure and report: stage time, build time of a 100 s round, and how long Icarus takes to open that 40-page strategy against a hand-made one of the same size.
**Exit criteria for B**: on both VODs, a real round exported, re-imported and edited in Icarus; snapshot error at the 2.5 s grid measured against the
corrected truth rounds and compared to the §8 targets; all earlier tests at or above baseline; Icarus strategy editor, replay viewer and `.ica` round-trip
unaffected. Then **stop for review**.

## Part C — M2c: speaker labels
C1. Diarization worker `pango_sidecar/workers/diarize.py` (own process, after ASR, CPU fallback, cancellable) with pyannote
    `speaker-diarization-community-1`. The Hugging Face token is requested **in the app once**, stored locally by the user's choice, never logged
    or committed; the model downloads only after the user agrees, size and hash checked like the ASR models. `pyproject` extra `diarize`.
C2. Assign `Segment.speaker` by largest overlap; `analysis.json` gets `transcript.diarization` (model, speakers) additively; Dart model updated.
C3. UI: speaker colours and names in the transcript panel, rename speaker → player/agent once per VOD (stored beside the analysis, rebuildable), and
    the speaker shown on the matching agent in the snapshot view when the user has mapped it.
C4. `eval diarize`: DER on hand-labelled clips (ask me for ~5 min per VOD, helper `tools/label_speakers.py` or a simple RTTM-style file); report
    honestly, including how the mixed game audio hurts. Time-box (1 h) a look at why the M1 transcripts differ run to run and report findings.
Tests: assignment-by-overlap on synthetic segments, worker protocol with a fake pipeline, Dart speaker UI and rename persistence.
Then **stop for review**.

## Definition of done (every part)
`fvm flutter analyze` clean for `lib/pango` and `test/pango` · `fvm flutter test` at or above the recorded baseline (all, not just Pango) ·
`uv run pytest` and `uv run ruff check .` clean in `sidecar/` (and `sidecar/train/` for Part A) · the three existing drive scripts plus the new one pass ·
the Icarus strategy editor, replay viewer and `.ica` export/import still work in a running build · SPEC.md, `THIRD_PARTY.md`, `MODIFIED_FILES.md` and
`AGENTS.md` (stack and layout, now including `sidecar/train/`) updated · `M2_REPORT.md` section written with measured numbers, what is still
approximate, bugs found while verifying, and what I need to do next. Small commits on `pango/m2-minimap-snapshots`, messages like
`M2a: tracker with roster constraint`. Nothing pushed.

## Rules recap
Everything local; never push to `upstream`; torch only in `sidecar/train/`; no AGPL/GPL in shipping code or weights; datasets and weights outside git;
reuse the Icarus replay and strategy code; stable ids so pages animate; report honest metrics against corrected truth only; stop after each part for my review.
