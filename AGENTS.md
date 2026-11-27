# AGENTS.md — Icarus Pango (fork of SunkenInTime/icarus)

You are building **Icarus Pango**: a fork of Icarus (Flutter desktop VALORANT strategy planner) that adds a
local **Match Review** mode — load a game VOD, detect rounds, place players on the Icarus map per round,
and show VALORANT-aware transcripts of the team's voice comms. Product + technical truth lives in
[`SPEC.md`](SPEC.md). Build it milestone by milestone (SPEC §11). The kickoff prompt is [`PROMPT.md`](PROMPT.md).

Owner: Gjorgji (GitHub `GjorgjiML`). Upstream author: Dara Adedeji. Upstream's own agent guide is preserved
verbatim in [`AGENTS.icarus.md`](AGENTS.icarus.md): its engineering philosophy (simple, obvious, library is
sacred, round-trip everything, user is mid-thought) **still applies** to all code you touch. Its rules about
Dara's Convex deployments, release publishing, test accounts on Dara's PC, and merging your own PRs do
**not** apply here — this section overrides them.

## Hard rules
1. **Everything local.** No cloud APIs, telemetry or uploads for VODs, audio, transcripts or positions. Network is
   allowed only for user-initiated, pinned + SHA-256-checked model downloads and dev-time tooling.
2. **Never push to `upstream`** (SunkenInTime/icarus; its push URL is deliberately disabled). Work on branches, push
   only to `origin` (Gjorgji's fork) when asked. Never run `scripts/publish_prerelease_local.ps1` or release
   workflows (they force-push gh-pages / publish builds). Never deploy or run `npx convex deploy`, and never point
   the app at Icarus production Convex; run in **local mode (signed out)**.
3. **Don't break Icarus.** Strategy editor, lineups, replay viewer, `.ica` import/export and library backups must keep
   working and round-tripping. Do not change Hive models / library format for Pango; Pango data is a rebuildable
   **cache** outside the library (SPEC §5). Never edit generated files (`*.g.dart`); regenerate with
   `fvm dart run build_runner build --delete-conflicting-outputs`.
4. **Licences.** Keep `LICENSE` + `NOTICE`. New files get a header comment `// Icarus Pango addition — Apache-2.0`
   (Python: `#`). When you substantially modify an upstream file, add it to `docs/pango/MODIFIED_FILES.md`
   (Apache-2.0 §4(b)). No GPL/AGPL code or models in anything that ships (no Ultralytics, no ooz/oozextract,
   Demucs weights dev-only). Record every new dependency + licence in `docs/pango/THIRD_PARTY.md`.
5. **Don't invent accuracy.** Every CV/ASR output carries `source` and `confidence`; the UI shows uncertainty.
   Report metrics from the eval scripts, never guesses.
6. **One milestone at a time.** Finish the milestone's exit criteria (SPEC §11) with tests before starting the next.
   If the spec is wrong or ambiguous, say so loudly and propose the fix in `SPEC.md` rather than silently diverging.

## Repo layout (what matters for Pango)
```
lib/                     Flutter app (Riverpod). Existing code: strategy editor, library, replay viewer.
lib/replay/              Existing .vrf replay pipeline: decoder FFI, document model, map projection, playback.
                         REUSE it (replay_map_projection.dart, replay_playback.dart, replay_frame.dart).
lib/pango/               NEW: Match Review feature (match_review/, overview/, timeline/, sidecar/, model/).
native/replay/           Rust .vrf decoder over FFI (vrfkit); built by windows/CMakeLists.txt via cargo.
native/height/           C++ height/visibility module.
assets/maps, assets/agents  Map SVGs, height models, agent art (reuse for icons/templates).
sidecar/                 NEW: Python 3.12 analysis engine (uv). NDJSON over stdio. See sidecar/README.md.
sidecar/train/           Local minimap training (CUDA torch). Torch never ships in the sidecar.
sidecar/vocab/valorant.yaml  VALORANT vocabulary (generated + hand-kept slang/aliases).
test/pango/              NEW: Dart tests for Pango.
docs/adr/                Upstream ADRs (read 0004 ffmpeg, 0006 replay decoder). Add Pango ADRs as docs/adr/pango-NNNN-*.md.
docs/replay-format.md    Decoded replay JSON — the source of truth for mode A facts.
docs/vision-model.md     Map transforms / minimap UV conventions.
SPEC.md / PROMPT.md      Pango spec and kickoff prompt.
```

## Stack
- Flutter **3.44.4 via FVM** (`.fvmrc`), Dart ≥3.4.3, Riverpod, shadcn_ui, Hive (library). Windows desktop is the target.
- Rust toolchain pinned in `native/replay/rust-toolchain.toml` (rustup auto-installs); VS 2022 Build Tools (C++).
- Sidecar: Python 3.12 + uv; OpenCV, numpy, pydantic, rapidfuzz; faster-whisper (CUDA) for ASR; optional WhisperX
  (alignment/diarization), Demucs (separation, dev-only). ffmpeg/ffprobe as subprocesses.
- Video playback in Flutter: `media_kit` + `media_kit_video` + `media_kit_libs_video` (add in M1; record licence).
- Reference machine: Windows 11, Ryzen 7 5800X, 32 GB, RTX 3070 8 GB (keep VRAM ≤ 6 GB).

## Commands (PowerShell, from repo root)
```powershell
fvm flutter pub get
fvm flutter run -d windows --dart-entrypoint-args "--hive-store-dir=$env:LOCALAPPDATA\IcarusPango\dev-hive"   # isolated library
fvm flutter analyze
fvm flutter test                    # all Dart tests; Pango only: fvm flutter test test/pango
fvm dart run build_runner build --delete-conflicting-outputs
cd sidecar; uv sync --extra dev --extra asr --extra gpu; uv run pytest; uv run pango-sidecar --selftest; cd ..
'{"id":"1","method":"ping"}' | uv run --directory sidecar pango-sidecar
```
Use an isolated `--hive-store-dir` for every dev run so the user's real Icarus library is never touched.

## Conventions
- Dart: follow `analysis_options.yaml`, `DESIGN.md` and values in `lib/const/settings.dart`; domain words from
  `CONTEXT.md` (Replay, Perspective, Strategy, Page…). New Pango words: **VOD** (a video file, distinct from a
  Replay `.vrf`), **Analysis** (the cache for one VOD), **Round** (index 0-based, number 1-based), **Callout**,
  **Comms** (voice track/transcript).
- Pango Dart code lives under `lib/pango/`; touch upstream files only for wiring (navigation entry, providers) and keep
  those diffs minimal.
- Sidecar: one module per pipeline stage; pure functions where possible; stdout = protocol only, logs to stderr;
  type hints + pydantic models mirroring `analysis.json`; ruff clean.
- `analysis.json` schema changes: bump `schemaVersion`, update SPEC §5, the Dart model, the pydantic model and a
  fixture test in the same commit.
- Tests ship with features: pytest for sidecar stages (fixtures = small cropped PNGs/short WAVs under
  `sidecar/tests/fixtures/`, never full VODs), Dart unit/widget tests in `test/pango/`.
- Commits: small, imperative subject, mention milestone (e.g. `M1: round state machine from HUD digits`).

## Definition of done (every task)
`fvm flutter analyze` clean · relevant `fvm flutter test` pass · `uv run pytest` pass · existing Icarus features
still work in a running build · SPEC/THIRD_PARTY/MODIFIED_FILES updated if affected · a short note of what was
measured (metrics) and what is still approximate.
