
# M1 plan: VOD timeline MVP

## Inputs and decisions

- **Golden VODs** (in `Vods/`, git-ignored by the `/Vods/` rule added in M0):
  - `scrim the one haven 30.06.2026 - Gjorgji (720p, h264).mp4`: Haven, 1280x720 at 60 fps, 43.6 min.
  - `[SCRIM] (10.07.2026 1900-2000) Aether Esports (1113) - Youki (720p, h264).mp4`: Sunset, 1280x720 at 60 fps, 45.3 min.
  - Both have one stereo AAC 44.1 kHz track, with game audio and voice mixed together.
- **720p is the M1 golden resolution.** HUD regions are stored as fractions of a 16:9 frame. Digit templates are built at 720p and scaled to the frame height. 1080p/1440p stay marked "untested" in SPEC until a clip exists.
- **Mixed audio.** ASR runs on the single track as it is. The audio-track picker still exists and auto-selects the only track. Demucs stays off (dev-only `separate` flag, never shipped). Expect WER above the 20% target. I'll report it honestly.
- **Ground truth.** I draft `truth/rounds.json` (detector output plus a frame strip at each boundary) and `truth/transcript.json` (3-4 rounds per VOD). You correct both. Eval scores against your corrected files.
- **Side.** The HUD doesn't show side reliably, so the setup screen asks "we started on attack/defense" (optional). The sidecar derives each round's side from half and overtime parity and marks it `sideSource: "user"`. If you skip the question, side is null.

## Blocker before any code

Flutter/FVM and ffmpeg were not installed. Installed with `winget install --id Google.DartSDK -e`, `dart pub global activate fvm`, `fvm install`, and `winget install --id BtbN.FFmpeg.LGPL.8.1 -e`. The Windows build also needs the NuGet CLI for `flutter_inappwebview_windows` (`winget install --id Microsoft.NuGet -e`). After that I run `fvm flutter doctor -v` and `pub get`, launch the untouched app with `--hive-store-dir=$env:LOCALAPPDATA\IcarusPango\dev-hive`, run `fvm flutter test` (421 test files today), and record pass/fail counts plus the sidecar results (pytest 3/3) in `docs/pango/BASELINE.md`.

## Git

1. On `pango/main`, commit the M0 scaffolding that is still untracked (`SPEC.md`, `PROMPT.md`, `AGENTS*.md`, `.cursor/`, `docs/pango/`, `lib/pango/`, `sidecar/`) together with the `sidecar/pyproject.toml` fix (`[tool.uv] environments`) and `sidecar/uv.lock`, as `M0: fork scaffolding`.
2. Create branch `pango/m1-vod-timeline` and make small `M1: ...` commits. No pushes. Note that no `origin` remote exists yet.

## Data flow

```mermaid
flowchart LR
  ui[MatchReviewSetup] -->|"analyze NDJSON"| sc[pango-sidecar]
  sc --> ingest[ingest: probe, vodId, wav]
  ingest --> rounds["rounds: 2 fps top-bar crop, digits, state machine"]
  rounds -->|"event round"| ui
  rounds --> asr["asr per round window +-2 s"]
  asr --> vc[vocab_correct]
  vc -->|"event segments"| ui
  vc --> export[export analysis.json]
  export --> cache["%LOCALAPPDATA%/IcarusPango/analyses/vodId"]
  cache -->|"reopen: read directly"| screen[MatchReviewScreen]
```

## A. Sidecar (`sidecar/src/pango_sidecar/`)

- [protocol.py](sidecar/src/pango_sidecar/protocol.py)
  - The stdin reader stays on the main thread, and each request runs on a worker thread. Writes to stdout are serialized with a lock.
  - New `cancel {id}` method: sets a per-request `threading.Event`. Stages check it between frames and windows, and kill their ffmpeg child. The cancelled request answers with the error `CANCELLED`.
  - New events `{"event":"round",...}` and `{"event":"segments","round":i,...}`, sent alongside `progress`.
  - `--selftest` exits non-zero when ffmpeg/ffprobe are missing.
- `pipeline/ingest.py`
  - The ffmpeg path comes from `PANGO_FFMPEG_DIR`, falling back to PATH.
  - `vod_id = sha256(f"{size}\n".encode() + first 16 MiB + last 16 MiB)`, using the whole file once when it is under 32 MiB. One shared test vector proves Dart computes the same id.
  - Cache dir is `%LOCALAPPDATA%\IcarusPango\analyses\<vodId>\`, with `stage.<name>.done` markers holding each stage's params hash. Audio goes to a 16 kHz mono WAV per track. The speech ratio comes from Silero VAD, which faster-whisper already bundles.
- `pipeline/hud_layout.py`: replace the placeholder regions with the top-bar regions (ally score, timer/spike, enemy score) measured on frames from both VODs. A manual override lives at `%LOCALAPPDATA%\IcarusPango\roi_overrides.json`, keyed by `WxH`.
- `pipeline/digits.py` (new) + `sidecar/assets/digits/*.png`
  - Templates come from labelled crops, matched with OpenCV normalized cross-correlation on binarized crops. Each read returns `(value, confidence)`.
  - `sidecar/tools/label_digits.py` extracts candidate crops for labelling.
- `pipeline/rounds.py`
  - Decodes with `ffmpeg -vf fps=2,crop=...` piped as raw gray frames.
  - A pure state machine (`BUY -> COMBAT -> POST`) is driven by score changes and timer resets.
  - Round number = scores + 1, checked for monotonicity. It handles the halftime swap after round 12, overtime from 12-12, and VOD cuts (a score jump becomes a warning, never a guess).
  - Output per round: `number, vodStartMs, vodBuyEndMs, vodEndMs, scoreBefore, half, side?, winner?, confidence, source: "cv"`.
- `pipeline/asr.py`
  - Presets: `accurate` = large-v3 float16 CUDA, `fast` = large-v3-turbo float16, `cpu` = int8.
  - Settings: `language="en"`, `vad_filter`, `condition_on_previous_text=False`, `word_timestamps`.
  - `initial_prompt` (about 200 tokens or fewer) and `hotwords` come from [valorant.yaml](sidecar/vocab/valorant.yaml) for the selected map. Haven and Sunset callouts and the `slang:` section are already there.
  - Each round window is transcribed with 2 s padding, and the result streams out as soon as that round is done.
  - Windows CUDA DLLs: add `nvidia-cublas-cu12` + `nvidia-cudnn-cu12` to the `asr` extra and register their `bin` dirs with `os.add_dll_directory`.
- `pipeline/vocab_correct.py`
  - Phrase-level n-gram matching with rapidfuzz plus a simple phonetic key. It only considers the map's callouts, agents and aliases, abilities, and slang.
  - Thresholds are configurable. It keeps `rawText` and `corrections[{from,to,rule}]`, and normalizes numbers ("two B" becomes "2 B").
- `pipeline/models.py` (pydantic, mirrors SPEC Â§5) + `pipeline/export.py`
  - `schemaVersion: 1`, `positions: null`, `economy: []`.
  - Additive fields: `rounds[].sideSource`, `transcript.audioTrack`, `transcript.separation`.
- `pango_sidecar/eval.py`
  - `rounds`: detection rate, number accuracy, and boundary error (median/max ms, share within 1 s).
  - `asr`: WER after normalization, and VALORANT-term recall.
  - Reads `samples/<match>/match.json` (`{vod, map}`) and `samples/<match>/truth/*.json`.
- `sidecar/tools/draft_truth.py`: writes `truth/*.draft.json` and boundary frame strips (PNG) into the git-ignored `samples/`.

**Sidecar tests** (`sidecar/tests/`): protocol (cancel, events, worker errors), vod id test vector, the state machine on synthetic sequences (normal game, halftime, overtime, cut, misread timer), the digit reader on cropped 720p fixtures from both VODs, table-driven vocab rules including must-not-correct cases, models round-trip against a fixture `analysis.json`, eval metrics on toy data, and an ASR prompt/hotword builder test (no model download in tests).

## B. Flutter (`lib/pango/`)

- `sidecar/sidecar_client.dart`
  - Spawns `uv run --directory <repo>/sidecar pango-sidecar`. The repo dir comes from `PANGO_SIDECAR_DIR`, or from walking up from the executable to find `sidecar/pyproject.toml`. A command override is reserved for packaged builds.
  - Speaks NDJSON and exposes `Stream<SidecarEvent>` per request. It restarts on crash and fails in-flight requests with a plain message. It supports `cancel`.
  - A `ProcessStarter` interface lets tests inject a fake process.
- `model/analysis.dart` (+ generated `.g.dart`): json_serializable, which ignores unknown keys. Missing optional fields are tolerated. A major `schemaVersion` above 1 throws `UnsupportedAnalysisVersion` with a friendly message.
- `model/vod_id.dart`: the same id algorithm, plus the cache path and `loadCachedAnalysis`, which skips the sidecar entirely when a cached analysis exists.
- `match_review/`
  - `match_review_setup.dart`: pick a VOD or drop it (`desktop_drop`), then choose the map, audio track and optional starting side. A progress panel shows each stage, with plain errors and "show details".
  - `match_review_screen.dart`: three panes.
    - Center: media_kit `Video` with round markers on the scrubber.
    - Left: round list showing number, side icon, score, winner and a confidence badge.
    - Right: transcript for the selected round. Each line shows its timestamp, and clicking it seeks the video. The panel auto-scrolls with playback. Corrected terms are underlined, with the raw text in a `ShadTooltip`.
  - `transcript_sync.dart`: pure math (active segment at time t by binary search, round at time t, marker x positions).
  - The player sits behind a small `VodPlayer` interface so widget tests never start libmpv.
- **Upstream wiring**, kept minimal and logged in [MODIFIED_FILES.md](docs/pango/MODIFIED_FILES.md):
  - [pubspec.yaml](pubspec.yaml): `media_kit`, `media_kit_video`, `media_kit_libs_video`.
  - [lib/main.dart](lib/main.dart): `MediaKit.ensureInitialized()`.
  - [lib/widgets/library_title_strip.dart](lib/widgets/library_title_strip.dart): a "Review a match" button next to `_buildAddReplayButton()` on the Replays tab only. It pushes the setup route.
  - Loud note: DESIGN.md says the library strip holds a fixed set of items. On the Replays tab, Add Replay already replaces New, so this adds one sibling button. If you'd rather keep the strip untouched, the alternative is a button in the Replays tab content header.
  - Pango strings live in `lib/pango/pango_strings.dart` for M1 rather than in `app_en.arb`, to keep upstream diffs small.

**Dart tests** (`test/pango/`): analysis fixture parsing (full, missing optionals, unknown fields, schemaVersion 2 refused), vod id test vector, SidecarClient with a fake process (progress/round/segments, crash then restart, cancel, bad JSON line), transcript sync math, and widget tests for the round list (selection, low-confidence badge) and the transcript panel (click-to-seek calls `VodPlayer.seek`, active-line highlight).

## C. Docs

- [THIRD_PARTY.md](docs/pango/THIRD_PARTY.md): media_kit packages (MIT, libmpv LGPL, fetched at build time by `media_kit_libs_video`), the nvidia cuBLAS/cuDNN wheels (NVIDIA redistributable EULA; whether they ship is decided in v1), and Silero VAD (MIT, via faster-whisper).
- [SPEC.md](SPEC.md):
  - Record the 720p golden set and the measured regions/timer behaviour.
  - Fix the `buyEndMs` vs `vodBuyEndMs` mismatch between Â§4 and Â§5.
  - Add the new additive fields.
  - Note that the shipped `scripts/fetch_ffmpeg.ps1` lacks `ffprobe.exe`, to fix during packaging.
- `docs/pango/M1_REPORT.md`: measured round metrics per VOD, WER/term recall with the top error causes, ASR speed (x realtime) and peak VRAM, and a list of what is still approximate.

## Exit check

On both VODs, every round is detected with the correct number, and boundary error is reported against your corrected truth. Transcripts show per round and click-to-seek works. `fvm flutter analyze` is clean, Dart tests are at or above baseline, and `uv run pytest` is green. Strategy editor, replay viewer and `.ica` export/import still work in a running build (existing `tool/drive/scripts` smoke run plus a manual check).

## Risks

- 720p YouTube compression may blur the digits. Mitigations: binarization, per-digit confidence, and requiring 2-frame agreement before a state change.
- Mixed game audio hurts ASR. Gunfire and abilities will cause VAD false positives and misheard words.
- Large-v3 accurate mode on a 45-minute VOD should take about 6 minutes or less on the 3070, but I'll measure that rather than assume it.
