# Icarus Pango — VOD Analysis Spec

Status: draft v0.2 (2026-11-26, updated with what M1 measured and built) · Owner: Gjorgji Mladenovski (GjorgjiML) · Fork of [SunkenInTime/icarus](https://github.com/SunkenInTime/icarus) (Apache-2.0)

## 1. Product summary

Icarus Pango is a fork of Icarus (a Flutter desktop VALORANT strategy/lineup planner) that adds a
**Match Review** mode: load a recorded game VOD, and the app — fully offline on the user's PC —

1. detects every round and knows which round number it is,
2. extracts player positions and round events and replays them per round on the Icarus map,
3. transcribes the team's voice comms with VALORANT-aware vocabulary, timestamped and synced to the VOD,
4. shows a pre-round overview (side, score, economy/buys, agents, start positions) and a per-round timeline.

Audience: VALORANT players, IGLs and coaches reviewing scrims/matches (Pango Coach users). They are not
developers; every pipeline stage must show progress and a plain-language failure state.

### Non-goals (for now)
- No live/in-match overlay or anything reading game memory/network while VALORANT runs. Analysis is post-game on recorded files only.
- No cloud processing. No upload of VODs, audio or transcripts. Network is only used to download pinned model weights on first run (user-initiated, checksummed).
- No changes to Icarus cloud (Convex) behaviour; Pango runs in Icarus **local mode** (signed out).

## 2. Key research findings that shape the design

| Finding | Consequence | Source |
|---|---|---|
| Icarus already ships a **VALORANT replay (.vrf) decoder** (`native/replay`, Rust over FFI, built on vrfkit) that yields rounds, start/combat/end times, plant/defuse, per-player economy at buy end, kills, utility, casts and movement in game-world cm, and a Dart projection onto Icarus maps (`lib/replay/replay_map_projection.dart`). | When the user also has the match's `.vrf`, positions/rounds/economy come from the replay (exact), and the VOD contributes video + voice comms. CV is the fallback for VOD-only input. | `docs/adr/0006-replay-decoder.md`, `docs/replay-format.md` in this repo |
| vrfkit supports builds 11.06–13.09 (13.10 pending PR #45); unknown builds are refused, not guessed. | Replay mode can lag a new patch; CV mode must work standalone. | https://github.com/yakisoba0728/vrfkit , ADR 0006 |
| Existing OSS VOD trackers (ValoVodReviewer, Valorant-Strategy-Mapping-Tool, valoscribe/xValorant, valorant_VOD2minimap) all use OpenCV ROI cropping + **template matching** for minimap agent icons, round clock and score digits; icons are ~25×30 px and overlap. | Start with template matching + tracking; add a learned detector only where it measurably helps. | https://github.com/wesleyjwu/valorant-strategy-mapping-tool , https://github.com/alexzxiang/xValorant , https://medium.com/@ashwathbkrishnan/valoscribe-turning-valorant-broadcasts-into-structured-data-for-analytics-and-machine-learning-bdb7460dca30 , https://github.com/LouisJackson3083/ValoVodReviewer |
| faster-whisper (MIT, CTranslate2) + WhisperX (BSD-2) give batched GPU ASR, VAD, word timestamps (wav2vec2 alignment) and pyannote diarization; WhisperX exposes `initial_prompt` and `hotwords` biasing. pyannote `speaker-diarization-community-1` is gated (HF token, accept terms). CTranslate2 ≥4.6.3 needs NVIDIA driver ≥570.124.06. | ASR stack = faster-whisper large-v3 / large-v3-turbo + vocab biasing + post-correction; diarization optional. | https://github.com/m-bain/whisperX , https://quantacloud.net/guides/whisper-transcription-gpu |
| Demucs (MIT code, v4.1.0) separates vocals (`--two-stems=vocals`) but its **weights are research-only / unclear licence**. | Use Demucs only as an optional dev/personal-use stage; prefer recording comms on a separate audio track. | https://github.com/adefossez/demucs |
| media_kit (MIT, libmpv; LGPL Windows builds) plays video with HW acceleration on Windows in Flutter. | VOD player inside the Flutter app. | https://pub.dev/packages/media_kit , https://github.com/media-kit/media-kit/issues/20 |
| Icarus ADR 0004: ffmpeg is invoked as a child process; shipped binary must be an **LGPL** build. | Sidecar uses ffmpeg/ffprobe as subprocesses; dev may use any ffmpeg, shipping follows ADR 0004. | `docs/adr/0004-ffmpeg-binary-supply-chain.md` |

## 3. Architecture

```
┌──────────────────────── Flutter desktop app (Icarus fork) ────────────────────────┐
│ lib/pango/                                                                         │
│   match_review/   VOD player (media_kit) · round list · transcript panel          │
│   overview/       pre-round overview (side, score, economy, agents, start pos)    │
│   timeline/       per-round playback on the Icarus map (reuses lib/replay/*)      │
│   sidecar/        process manager + NDJSON client                                 │
│   model/          Dart types for analysis.json (json_serializable)                │
└──────────────┬─────────────────────────────────────────────────────────────────────┘
               │ spawn child process; NDJSON over stdin/stdout (no network port)
┌──────────────▼─────────── sidecar/ (Python 3.12, uv-managed venv) ────────────────┐
│ ingest → rounds → hud (score/timer/economy) → minimap → asr → vocab_correct →     │
│ fuse (with replay doc if present) → export analysis.json + positions.bin          │
│ OpenCV · numpy · faster-whisper (CUDA) · rapidfuzz · [whisperx/pyannote] · [demucs]│
└──────────────┬─────────────────────────────────────────────────────────────────────┘
               │ subprocess
        ffmpeg / ffprobe        (optional) Icarus native replay decoder (.vrf → .icrp JSON)
```

**Why a Python sidecar + Icarus UI (not native Dart/Rust everything):**
- The entire best-in-class local CV/ASR ecosystem (OpenCV, CTranslate2/faster-whisper, pyannote, PyTorch for fine-tuning) is Python-first; re-implementing in Dart is months of work for worse accuracy.
- Keeps the Flutter app responsive (Icarus rule: "the user is mid-thought, never make them wait") — heavy work runs in another process with progress events.
- stdio NDJSON instead of a localhost HTTP server: no open port, no firewall prompt, lifetime bound to the app, trivially testable from a terminal.
- `.vrf` decoding stays in Icarus's existing Rust/FFI decoder (already tested, licence-clean); the sidecar receives the decoded replay JSON exported by Dart (or the `icarus-replay-dump` binary in `native/replay/src/bin`).
- Packaging later: ship the sidecar as a PyInstaller/uv-built folder next to the exe; models downloaded on first use into `%LOCALAPPDATA%\IcarusPango\models` with SHA-256 checks.

### Input modes
| Mode | Inputs | Positions / rounds / economy from | Voice from |
|---|---|---|---|
| **A. VOD + replay (preferred, most accurate)** | `.mp4/.mkv` + the match's `.vrf` | decoded replay (exact) | VOD audio |
| **B. VOD only** | `.mp4/.mkv` | CV: HUD OCR + minimap tracking (approximate, confidence-scored) | VOD audio |
| C. Replay only | `.vrf` | existing Icarus replay viewer (unchanged) | — |

Mode A needs VOD↔replay time alignment: map each VOD round start (timer reset/barrier drop detected by CV) to replay `rounds[i].startMs/combatStartMs`, fit a piecewise-linear offset per round (handles pauses/cuts in the VOD), and report residual error.

### Recording requirements (shown to the user in-app)
- ≥30 fps, standard VALORANT HUD scale. Supported variants: player POV first; spectator/observer POV (broadcast) as a later target.
- **Resolution (M1):** round detection is tuned and measured on **720p and 1080p** player-POV VODs (the same two matches recorded at both sizes). Each has its own digit templates. Other sizes (1440p, 4K) use the nearest set scaled to the frame height and are **untested** until golden clips at those sizes exist; the app says so for any VOD that isn't 720p or 1080p.
- Minimap: **fixed orientation (not rotating), not player-centered** gives the best tracking; rotating/centered minimap requires per-frame registration (v1+).
- Best ASR: record team comms on a **separate audio track** (e.g. OBS multi-track: track 1 game, track 2 Discord/VALORANT voice). If mixed, the optional separation stage is used.
- In player-POV VODs the minimap shows teammates continuously and enemies only when revealed; VOD-only mode therefore tracks allies reliably and enemies as sparse sightings.

## 4. Pipeline stages (sidecar)

Each stage reads/writes files in the analysis cache dir, is idempotent, resumable, emits `progress` events, and records `source` + `confidence` on everything it produces.

1. **ingest** — `ffprobe` metadata (duration, fps, resolution, audio tracks); VOD id = `sha256:` + SHA-256 of `"<size>\n"` + first 16 MiB + last 16 MiB (the whole file once when ≤ 32 MiB), computed identically in Dart so a cached VOD opens without the sidecar; extract audio track(s) to 16 kHz mono WAV per track. Both `ffmpeg` and `ffprobe` are needed: `scripts/fetch_ffmpeg.ps1` (upstream) fetches only `ffmpeg`, so a packaged Pango must also ship `ffprobe` (dev uses the ones on PATH or `PANGO_FFMPEG_DIR`).
2. **hud_layout** — M1 covers the top bar only (ally score, round timer, enemy score), measured on the 720p golden VODs as pixels in a 1280×720 reference frame (top bar `(516, 12, 248, 36)`). VALORANT scales its HUD with the frame height and centres the top bar, so other sizes map `x → W/2 + (x − 640)·H/720`, `y → y·H/720`. Digit templates come in native sets per height (`sidecar/assets/digits/` for 720p, `assets/digits/1080p/`); a VOD uses the set nearest its height on a log scale, scaled by the height ratio, and the chosen set's hash is part of the cache key. The 1080p set is labelled from the 720p pass over the same match (`tools/label_digits.py paired`). Manual override per resolution: `%LOCALAPPDATA%\IcarusPango\roi_overrides.json` (a calibration UI is later work). Minimap, killfeed and scoreboard ROIs come with M3/M4.
3. **rounds** — sample the top bar at 2 fps (ffmpeg crop to a raw pipe) → digit template matching on the white channel for both scores and the `M:SS` timer. What the HUD does on the golden VODs: the buy phase starts the timer at ~0:30 (any upward jump into 0:20–1:00 counts), combat starts it at ~1:40 (1:20–2:00), a spike icon replaces the digits after a plant, and the post-round countdown is shown with decimals, which the `M:SS` reader ignores. Round end = a score going up by one, accepted only when the changed side reads its new value in ≥ 4 of the next 6 frames (the end screen can garble the other side). The end is dated to the earliest frame in the preceding window that already reads the new value, stopping at any confident read of the old one, so a flash that hides the other side doesn't push the end late. Round start = a timer reset into the buy range, judged against the countdown projected from the last reading (history resets at each round end); when the buy start isn't seen it falls back to the previous round's end + 7 s (confidence 0.6), or for the first round to the first readable score (0.5). Round number = ally + enemy before the round + 1; **scrims often play all 24 rounds**, so reaching 13 doesn't end the match; rounds 13–24 are the second half, 25+ overtime with sides swapping each round. Side is set only when the user says which side the team started on (`sideSource: "user"`); M1 doesn't infer it. Output: `rounds[]` with `vodStartMs`, `vodBuyEndMs?`, `vodEndMs`, `number`, `half`, `scoreBefore`, `side?`, `winner?`, `source: "cv"`, `confidence`.
4. **hud_economy** (VOD-only) — during buy phase: OCR own credits, detect buy menu/loadout icons; from the TAB scoreboard frames if present, read per-player agents/credits/weapons. Agents for allies from the HUD portraits (template matching against `assets/agents`).
5. **minimap** (VOD-only, or to validate mode A) — sample minimap ROI at 5 fps; preprocess (mask map art via per-map reference image); detect agent icons by multi-scale template matching with team-colour ring masks; non-max suppression; track with Hungarian assignment + constant-velocity Kalman; identity = agent icon class. Map pixel → minimap UV via a per-map homography (calibrated once per map/resolution/zoom; auto-refined with replay ground truth when available) → game world via VALORANT map UV transform (`xMultiplier/xScalarToAdd/yMultiplier/yScalarToAdd`, published per map by valorant-api.com `/v1/maps` and described in `docs/vision-model.md`) → Icarus map via existing `ReplayMapProjection`.
   - v1 upgrade: a small detector (Apache/MIT-licensed, e.g. YOLOX/RT-DETR family; **not** AGPL Ultralytics for anything shipped) trained on minimap crops **auto-labelled from mode-A pairs** (replay positions projected onto the minimap).
6. **asr** — choose comms track (user pick or auto: track with highest VAD speech ratio) → optional separation (Demucs vocals, flagged dev-only) → faster-whisper `large-v3` (fp16 on CUDA; `large-v3-turbo` "fast" preset; int8 CPU fallback) with built-in Silero VAD, `language="en"`, `initial_prompt` from vocab + map, `hotwords` = agents + map callouts, `condition_on_previous_text=False` (anti-hallucination) → word timestamps (WhisperX alignment when installed) → optional diarization (pyannote community-1, offline after one-time gated download) with speaker→player naming done by the user once per team.
   - **As built in M1:** faster-whisper only (no WhisperX, diarization or separation yet; `separation: "none"` is recorded). Each round is its own window so comms stream to the UI round by round: a round owns the audio from its buy start to the next round's buy start (post-round talk stays with the round that just ended), padded 2 s each side, and a segment belongs to the round whose span holds its midpoint. Segments with `no_speech_prob > 0.6` and `avg_logprob < −1.0`, and stock hallucinations ("Thank you.", "Thanks for watching") below 0.75 confidence, are dropped. Models come from pinned Hugging Face commits through Pango's own downloader (size + SHA-256 checked, cancellable, only after the user agrees in the app); `huggingface_hub` is forced offline. CUDA libraries come from the `nvidia-cublas-cu12` / `nvidia-cudnn-cu12` wheels. Without a usable CUDA GPU the `cpu` preset (small, int8) is used with a warning.
7. **vocab_correct** — deterministic post-correction against `sidecar/vocab/valorant.yaml`, restricted to the current map's callouts and the lobby's agents; keep `rawText` and a list of corrections; never touch common English words. Rules, in order: `site` ("a" → "A" only before A-site words), `term` (exact after squashing, or fuzzy ratio ≥ 88 with a matching phonetic key, or ≥ 94), `misheard` (fixed mishearings such as "Fenix" → Phoenix, always applied), `homophone` ("jet" → Jett, "sky" → Skye… only when that agent is in the lobby), `numbers` ("two B" → "2 B", "eighty" → "80", "one thirty" → "1:30"). Case-only fixes are applied silently.
   - **Deviation from v0.1:** community aliases ("brim", "kj") are **kept as said**, not rewritten to the full name. Teams use them as names, rewriting adds nothing a reader needs, and every rewrite is a chance of a false correction. The aliases stay in the vocab for biasing and term matching.
8. **fuse** — mode A: align + attach replay facts; mode B: merge CV facts. Assign every transcript segment and event to a round by VOD time. Produce `events[]` (kills, plant, defuse, round end, callouts mentioning sites).
9. **export** — `analysis.json` + `positions.bin`; sidecar never writes into the Icarus library.

## 5. Data model

Analysis cache: `%LOCALAPPDATA%\IcarusPango\analyses\<vodId>\` — rebuildable cache, **not** part of the Icarus library and never inside `.ica` files (same rule as Icarus `.icrp` replay cache). Promoting a moment to the library uses Icarus's existing replay-capture → strategy-page flow.

```jsonc
// analysis.json  (schemaVersion bumps on any breaking change; Dart refuses unknown major versions)
{
  "schemaVersion": 1,
  "pipeline": { "sidecarVersion": "0.1.0", "models": { "asr": "large-v3", "detector": null }, "createdAt": "2026-11-26T19:00:00Z" },
  "vod": { "path": "D:/vods/scrim.mp4", "id": "sha256:…", "durationMs": 2400000, "fps": 60, "width": 1920, "height": 1080,
           "audioTracks": [{ "index": 0, "label": "game" }, { "index": 1, "label": "comms" }] },
  "replay?": { "path": "…/match.vrf", "matchId": "…", "build": "++Ares-Core+release-13.09", "alignment": { "rounds": [{ "index": 0, "offsetMs": 41230, "residualMs": 40 }] } },
  "map": "ascent",                       // Icarus MapValue name
  "perspective": { "team": "Blue", "playerSubject?": "…" },
  "players": [ { "key": "p0", "subject?": "…", "agent": "Jett", "team": "ally", "displayName?": "…", "speakerLabel?": "SPEAKER_01" } ],
  "rounds": [
    { "index": 0, "number": 1, "half": 1, "side?": "attack", "sideSource?": "user",
      "vodStartMs": 41230, "vodBuyEndMs?": 71230, "vodEndMs": 152000,
      "scoreBefore": { "ally": 0, "enemy": 0 }, "winner?": "ally", "endReason?": "elimination",
      "economy": [ { "player": "p0", "credits": 800, "loadoutValue?": 800, "weapon?": "Ghost", "armor?": 0, "source": "replay|ocr", "confidence": 1.0 } ],
      "plant?": { "vodMs": 120000, "site": "A" },
      "source": "replay|cv", "confidence": 0.98 }
  ],
  "events": [ { "vodMs": 98000, "round": 0, "type": "kill|plant|defuse|roundEnd|callout", "data": {}, "source": "replay|cv|asr" } ],
  "positions": { "file": "positions.bin", "players": { "p0": { "offset": 0, "count": 18213 } } },
  "transcript": {
    "language": "en", "asrModel": "large-v3", "vocabVersion": "2026-11-26",
    "audioTrack": 0, "separation": "none",
    "segments": [
      { "id": "r0s0", "round": 0, "vodStartMs": 95120, "vodEndMs": 97010, "speaker?": "p0",
        "text": "2 B main one lit for 80", "rawText": "two b main one lit for eighty",
        "words": [ { "w": "two", "s": 95120, "e": 95300, "p": 0.93 } ],
        "corrections": [ { "from": "two", "to": "2", "rule": "numbers" }, { "from": "eighty", "to": "80", "rule": "numbers" } ],
        "confidence": 0.87, "source": "asr" }
    ]
  },
  "quality": { "roundsDetected": 24, "roundsExpected?": 24, "minimapCoverage": 0.91, "warnings": [] }
}
```

Fields added in M1 without a version bump (additive, optional, older readers ignore them): `rounds[].sideSource` ("user" when the user gave the starting side), `transcript.audioTrack`, `transcript.separation` ("none" until separation exists), `segments[].source` ("asr"). M1 writes `"positions": null`, empty `players`/`events`/`economy`, and no `replay`/`perspective`.

`positions.bin`: little-endian records `{ u32 vodMs, f32 x, f32 y, f32 yaw|NaN, u8 source(0=replay,1=minimap), u8 confidence(0-255), u16 reserved }` per player, x/y in Icarus attack-orientation map space normalized 0..1 (Dart flips for defense via existing projection logic).

## 6. Sidecar protocol (NDJSON over stdio)

Request: `{"id":"1","method":"analyze","params":{…}}` · Event: `{"id":"1","event":"progress","stage":"asr","pct":0.42,"message":"Transcribing round 7"}` · Result: `{"id":"1","result":{…}}` · Error: `{"id":"1","error":{"code":"VOD_UNREADABLE","message":"…","userMessage":"…"}}`.
Methods: `ping`, `probe_vod {path}`, `analyze {vodPath, replayJsonPath?, options{asrPreset, diarize, separate, stages[]}, cacheDir}`, `cancel {id}`, `vocab_get`, `vocab_add_terms {terms[]}`, `export_dataset {analysisDir, outDir}` (M5). stdout carries only protocol lines; logs go to stderr and a rotating file.

**As built in M1:**
- `ping` → `{version}`; `cancel {id}` → `{id, cancelled}` (both answered on the reader thread, so a cancel reaches a running request).
- `probe_vod {path}` → `{path, id, durationMs, width, height, fps, audioTracks[{index, codec, channels, label}]}`.
- `model_status {preset}` → `{preset, model, present, bytes, licence, cuda}`, so the app can ask before a download.
- `analyze {vodPath, map, audioTrack?, startingSide?: "attack"|"defense", agents?[], options{asrPreset: "accurate"|"fast"|"cpu", allowDownload, stages?: ["rounds","asr"]}, cacheDir?}` → `{path, vodId, roundsDetected, segments, warnings}`. Events while it runs: `progress {stage: ingest|rounds|audio|model|asr|export, pct, message}`, `round {round}` for each detected round once the rounds stage ends, and `segments {round, segments[]}` as each round's comms are transcribed (already vocab-corrected). Stages cache their output, so a cancelled or failed run resumes where it stopped.
- `vocab_*` and `export_dataset` are not built yet. Logs go to stderr only (the app keeps the last 200 lines for "show details").

## 7. UI

- **Library entry**: "Review a match" (drop a VOD, optionally a `.vrf`). Drag-and-drop uses existing `desktop_drop`.
  - **M1 placement, needs the owner's approval:** the button sits in the library title strip on the **Replays tab**, beside Add replay. `DESIGN.md` says nothing else goes in that strip, so this is a deliberate exception: Replays is where a user already goes to look back at a game, and the strip is the only place the tab has actions. If that's not acceptable, the alternative is a card at the top of the Replays content area.
  - M1 leaves out the buy type badge (M4) and speaker colours (needs diarization); the round list shows a flag on rounds detected below 80 % confidence, and transcript lines below 50 % are dimmed.
- **Match Review screen** (three panes): left = round list (number, side icon, score, winner, buy type badge: pistol/eco/force/full); center = video player with round markers on the scrubber; right = transcript for the selected round, auto-scrolling, click a line to seek, speaker colours, corrected terms underlined (hover shows raw).
- **Map timeline** tab: Icarus map with player dots/agent icons at the current VOD time (reuse `lib/replay/replay_playback.dart`/`replay_frame.dart` rendering), trails toggle, kill/plant markers, transcript bubbles near the speaker's position; play/pause synced with the video both ways.
- **Pre-round overview** card per round: side, score, both teams' agents, credits/buys (from replay or OCR, with confidence), start positions snapshot at barrier drop, previous-round outcome, first callouts of the round.
- **Capture**: "Send this moment to a strategy page" via the existing replay-capture flow.
- All long work shows a stage-by-stage progress panel; failures are plain-language with a "show details" for logs.
- Follow `DESIGN.md` and `lib/const/settings.dart` values; no new design system.

## 8. Accuracy targets (measured on the test set, §10)

| Metric | MVP target | v1 target |
|---|---|---|
| Round boundaries detected (±1 s) | ≥ 98 % | 100 % |
| Round number correct | 100 % of detected rounds | 100 % |
| Mode A VOD↔replay alignment residual | ≤ 250 ms | ≤ 100 ms |
| Mode B ally position: detected when visible | ≥ 85 % | ≥ 95 % |
| Mode B ally position error | ≤ 4 % of map width (median) | ≤ 2 % |
| Agent identity accuracy (tracks) | ≥ 90 % | ≥ 98 % |
| ASR WER on comms test set (separate track) | ≤ 20 % | ≤ 12 % |
| VALORANT term recall (agents/callouts/abilities) after biasing+correction | ≥ 85 % | ≥ 95 % |
| False corrections introduced by vocab_correct | ≤ 1 % of tokens | ≤ 0.5 % |

## 9. Performance targets (reference PC: Ryzen 7 5800X, 32 GB RAM, RTX 3070 8 GB)

- 40-min 1080p60 VOD, full pipeline mode A: ≤ 10 min; mode B: ≤ 20 min.
- ASR (large-v3-turbo, fp16): ≥ 20× realtime; large-v3: ≥ 8× realtime. VRAM ≤ 6 GB peak (leave room for the app).
- Rounds pass: ≤ 2 min for 40 min VOD (2 fps ROI decode via ffmpeg hw decode where available).
- UI: seek→map update ≤ 50 ms; app never blocks on the sidecar; first transcript lines visible while later stages still run (stream partial results per round).
- CPU-only fallback must work (slower; int8 small/medium model) and say so.

## 10. Testing strategy

- **Golden test set** (kept out of git, path in `sidecar/samples/README.md`): ≥ 6 VODs across ≥ 4 maps, both halves + overtime, at 1080p and 1440p; at least 3 with matching `.vrf` (mode A ground truth) and at least 2 with separate comms track; 30–60 min of hand-corrected comms transcripts.
  - **M1 set (what exists today):** 2 player-POV scrim VODs, each recorded at 720p and at 1080p, Haven and Sunset, 24 rounds each, no overtime, comms mixed into the single game audio track, no `.vrf`. Truth = round boundaries and 4 rounds of transcript per VOD, drafted by the tools and corrected by the owner (`sidecar/samples/<vod>/truth/`). This is far smaller than the target set, so M1 metrics are indicative, not final.
- **Ground truth from replays**: for mode-A pairs, replay positions/rounds are truth for scoring mode-B CV output on the same VOD.
- **Sidecar unit tests** (pytest): digit templates on cropped fixtures (the same frames at 720p and 1080p), round-state machine on synthetic score/timer sequences, homography/projection math, vocab correction rules (table-driven, including "must NOT correct" cases), NDJSON protocol framing.
- **Sidecar eval scripts**: `uv run python -m pango_sidecar.eval rounds|positions|asr --set samples/` printing the §8 metrics; CI-able on small clips.
- **Dart tests**: `fvm flutter test test/pango/` for analysis.json parsing (incl. unknown/missing fields), round/transcript sync math, sidecar client with a fake process.
- **Manual/driver**: Icarus `tool/drive` scripts for the Match Review screen once it exists; always verify existing Icarus features (strategy editor, replay viewer, `.ica` round-trip) still work.

## 11. Milestones

- **M0 – Fork hygiene (done by setup)**: clone, remotes, docs, sidecar skeleton. Exit: `fvm flutter run -d windows` works signed-out; `uv run pango-sidecar --selftest` passes.
- **M1 – VOD timeline MVP**: sidecar NDJSON server + ingest + rounds (score/timer) + ASR with vocab biasing & correction; Flutter Match Review screen with media_kit player, round list, synced per-round transcript. Exit: on 2 golden VODs, all rounds found with correct numbers, transcript visible per round and click-to-seek works.
- **M2 – Replay fusion**: link `.vrf`, VOD↔replay alignment, map timeline synced to video (reusing replay rendering), pre-round overview from replay economy/agents/positions. Exit: alignment residual ≤ 250 ms on mode-A set.
- **M3 – Minimap CV (VOD-only)**: ROI calibration UI, template-matching detector + tracker, projection, confidence display; auto-labelled dataset export from mode-A pairs. Exit: §8 MVP position targets.
- **M4 – HUD economy & events (VOD-only)**: buy-phase credits/loadout OCR, killfeed parsing, pre-round overview without replay.
- **M5 – VALORANT ASR tuning**: in-app transcript correction → dataset export (audio clips + text, JSONL); LoRA fine-tune script (HF transformers + PEFT on whisper large-v3-turbo), merge + convert to CTranslate2, model switcher, A/B eval vs base. Exit: WER and term-recall improvement on held-out set.
- **v1 – Polish & packaging**: diarization + speaker→player mapping, rotating-minimap registration, spectator/broadcast HUD profile, packaged sidecar, first-run model download, licence/attribution screen.

## 12. VALORANT vocabulary & fine-tuning plan

- `sidecar/vocab/valorant.yaml`: agents (+ nicknames), abilities per agent, weapons, economy terms, generic calls, and per-map callouts. Per-map callouts are seeded from valorant-api.com `/v1/maps` `callouts[]` (`superRegionName` + `regionName`, e.g. Ascent: "A Tree", "B Boat House", "Mid Catwalk"); Icarus's `assets/maps/*_call_outs.svg` labels are outlined paths, not text, so they can't be parsed. `sidecar/tools/build_vocab.py` regenerates the file; hand-added community slang lives in a separate `slang:` section that the generator preserves.
- Biasing: `initial_prompt` (≤ ~200 tokens: map name + the lobby's agents + top callouts in a natural sentence) and `hotwords` (comma list) per map.
- Fine-tune (M5): data = the user's own team comms (with team consent) corrected in-app + synthetic augmentation (TTS of templated calls like "{n} {site} {area}" mixed with game-audio noise at 0–10 dB SNR). Train LoRA (r=32) on decoder + encoder attention, 3–5 epochs, early stop on held-out WER; never evaluate on clips used for training. Output CTranslate2 model dir, selectable in settings.

## 13. Licences & attribution

- Icarus is Apache-2.0 (© 2026 Dara Adedeji, see `NOTICE`). Keep `LICENSE` and `NOTICE`; add a prominent notice that files were modified (Apache-2.0 §4(b)); add our own copyright lines only to new files; do not use the "Icarus" name/logos in a way implying endorsement (Apache-2.0 §6 grants no trademark rights) — rename the product (e.g. "Pango Review") before any public distribution and replace store identity in `pubspec.yaml` `msix_config`.
- Third-party: vrfkit Apache-2.0 (Icarus excludes GPL Oodle code — keep it that way), faster-whisper MIT, WhisperX BSD-2, pyannote MIT code + CC-BY-4.0 gated model, Whisper weights MIT/Apache-2.0, Demucs MIT code but research-only weights (do not ship), media_kit MIT + LGPL libmpv, ffmpeg LGPL build for shipping (ADR 0004). Avoid AGPL (e.g. Ultralytics) in anything distributed.
- Not affiliated with Riot Games; VALORANT assets remain Riot's.
