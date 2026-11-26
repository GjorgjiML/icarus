# Kickoff prompt for Cursor — Milestone 1 (VOD timeline MVP)

Paste everything below the line into Cursor Agent (project root: `C:\Users\Administrator\icaruspango`).

---

You are working in the Icarus Pango repo (a fork of SunkenInTime/icarus). First read, in this order:
`AGENTS.md`, `SPEC.md` (all of it), `AGENTS.icarus.md` (philosophy only), `CONTEXT.md`, `DESIGN.md`,
`docs/replay-format.md`, `docs/adr/0004-ffmpeg-binary-supply-chain.md`, `docs/adr/0006-replay-decoder.md`,
`lib/replay/` (skim: how replays are loaded, projected and played), and `sidecar/`.

Goal: deliver **Milestone 1 — VOD timeline MVP** from SPEC §11, fully local, without breaking any existing Icarus feature.

Before coding:
1. Verify the toolchain: `fvm flutter doctor -v`, `fvm flutter pub get`, then build and run the untouched app once on
   Windows with an isolated `--hive-store-dir` (see AGENTS.md). Run `fvm flutter test` and record the baseline
   (pass/fail counts) in `docs/pango/BASELINE.md` so later regressions are visible. In `sidecar/`: `uv sync --extra dev
   --extra asr`, `uv run pytest`, `uv run pango-sidecar --selftest`. If anything is missing, stop and tell me the exact
   install command instead of working around it.
2. Write a short plan (files to add/change, test list) as `docs/pango/M1_PLAN.md` and show it to me. Wait for my OK.

Then implement, in small commits on branch `pango/m1-vod-timeline`:

A. Sidecar (Python, `sidecar/`)
- `protocol.py`: keep NDJSON framing; add `cancel`, cooperative cancellation, and streaming partial results
  (`event: "round"` and `event: "segments"` as each round/transcript chunk is ready).
- `pipeline/ingest.py`: probe + audio extraction (exists) + VOD id (sha256 of size + first/last 16 MB) + cache dir
  `%LOCALAPPDATA%\IcarusPango\analyses\<vodId>\`, resumable via per-stage marker files.
- `pipeline/hud_layout.py`: replace the placeholder ROIs with values measured on real 1080p and 1440p frames from my
  sample VODs (ask me for the path; never commit VODs) plus a manual ROI override file.
- `pipeline/rounds.py`: decode the top-bar ROI at 2 fps via ffmpeg (`-vf fps=2,crop=...` piped as raw frames), read
  both scores and the round timer with digit template matching (build templates from labelled crops into
  `sidecar/assets/digits/`), and a round state machine (buy → combat → post) producing rounds with `number`,
  `vodStartMs`, `vodBuyEndMs`, `vodEndMs`, `scoreBefore`, `half`, `side` (if determinable), `confidence`.
  Handle halftime swap and overtime. Unit-test the state machine on synthetic sequences and the digit reader on fixtures.
- `pipeline/asr.py`: faster-whisper, presets `accurate` = large-v3 fp16 CUDA, `fast` = large-v3-turbo, `cpu` = int8;
  `language="en"`, `vad_filter=True`, `condition_on_previous_text=False`, `word_timestamps=True`;
  `initial_prompt` + `hotwords` built from `vocab/valorant.yaml` for the selected map (map chosen by the user in M1).
  Audio track: user-selected, default = track with the highest speech ratio. Transcribe per round window
  (with 2 s padding) so results stream round by round.
- `pipeline/vocab_correct.py`: deterministic correction (rapidfuzz + simple phonetic key) limited to the map's
  callouts, agent names/aliases, abilities and `slang`; keep `rawText` and `corrections[]`; thresholds configurable;
  table-driven tests including must-not-correct cases.
- `pipeline/export.py` + pydantic models for `analysis.json` exactly as SPEC §5 (positions may be empty in M1).
- `pango_sidecar/eval.py`: `rounds` metric vs `truth/rounds.json` and `asr` WER + VALORANT-term recall vs
  `truth/transcript.json` (SPEC §8, §10).

B. Flutter (`lib/pango/`)
- `sidecar/`: a `SidecarClient` that spawns `uv run --directory <repo>/sidecar pango-sidecar` in dev (configurable path
  for packaged builds), speaks NDJSON, exposes a stream of progress/partial events, handles crash/restart and cancel.
  Unit-test it against a fake process.
- `model/`: Dart models for `analysis.json` (json_serializable; tolerate unknown fields; refuse unknown major
  `schemaVersion` with a friendly message). Fixture tests.
- `match_review/`: "Review a match" entry point from the library/home (minimal wiring diff), VOD pick or drag-drop,
  map select, audio-track select, analysis progress panel (stage by stage, plain-language errors), then the Match
  Review screen: media_kit video player with round markers on the scrubber, round list (number, side, score, winner,
  confidence), transcript panel for the selected round (timestamps, click to seek, auto-scroll with playback,
  corrected terms underlined with raw text on hover). Reopening the same VOD loads the cached analysis instantly.
- Follow DESIGN.md and existing components (shadcn_ui). Add widget tests for round list + transcript sync math in `test/pango/`.

C. Docs
- Create `docs/pango/THIRD_PARTY.md` (every new dependency + licence) and `docs/pango/MODIFIED_FILES.md`.
- Update `SPEC.md` if reality differs (e.g. measured ROIs, timer behaviour), and record M1 metrics in `docs/pango/M1_REPORT.md`.

Exit criteria (do not claim done until shown): on two of my golden VODs, every round detected with the correct number
(report boundary error), transcript visible per round with click-to-seek, `fvm flutter analyze` clean, all Dart tests at
or above baseline, `uv run pytest` green, existing Icarus strategy editor + replay viewer + `.ica` export/import still
work in a running build. Report WER/term-recall honestly even if below target, with the top error causes.

Rules recap: everything local; never push to `upstream`; never sign in to or deploy Icarus cloud; no GPL/AGPL in
shipping deps; don't touch the library format; small commits; ask me when a decision isn't covered by SPEC.md.
