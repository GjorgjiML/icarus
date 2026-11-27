# Icarus Pango — VOD Analysis Spec

Status: draft v0.3 (2026-11-27, amended for M2: video file only, no manual work, proxy metrics; see "M2 amendment" below) · Owner: Gjorgji Mladenovski (GjorgjiML) · Fork of [SunkenInTime/icarus](https://github.com/SunkenInTime/icarus) (Apache-2.0)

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

### M2 amendment (owner, 2026-11-27): video file only, no manual work
This overrides anything below that conflicts with it. Plan: `docs/pango/M2_PLAN.md`.
- **Input is one video file and nothing else**: MP4, MKV, MOV, WebM, AVI, M4V, FLV or MPEG-TS, any codec ffmpeg decodes. No `.vrf`, replay files, Riot API or match data. Rounds, positions, strats, comms and speakers all come from the video's frames and audio. Mode A (`.vrf` fusion) and `.vrf` ground truth are out of M2.
- **No manual work**: no hand-labelled data, label-correction tool, truth pass or "waiting on the owner" steps. Minimap training data is synthetic (ground truth by construction) plus pseudo-labels from the owner's VODs, with up to 3 rounds of self-training. Calibration is automatic.
- **Metrics**: a synthetic held-out test is the only absolute measure. Real-video numbers are **proxy metrics** (consistency checks: track continuity, impossible jumps, out-of-map positions, spawn at round start, 720p vs 1080p agreement, score progression, VALORANT-term recall, large-v3 vs turbo agreement), always labelled as proxies, with what they can't prove. §8's targets are reported only where one of these can measure them.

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
│ fuse (with replay doc if present) → export analysis.json + pango.icrp            │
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
| A. VOD + replay (**out of scope since the M2 amendment**) | video + the match's `.vrf` | decoded replay (exact) | VOD audio |
| **B. VOD only (the only mode built)** | one video file: MP4, MKV, MOV, WebM, AVI, M4V, FLV or TS | CV: HUD OCR + minimap tracking (approximate, confidence-scored) | VOD audio |
| C. Replay only | `.vrf` | existing Icarus replay viewer (unchanged) | — |

(Out of scope since the M2 amendment, kept for later.) Mode A would need VOD↔replay time alignment: map each VOD round start (timer reset/barrier drop detected by CV) to replay `rounds[i].startMs/combatStartMs`, fit a piecewise-linear offset per round (handles pauses/cuts in the VOD), and report residual error.

### Recording requirements (shown to the user in-app)
- ≥30 fps, standard VALORANT HUD scale. Supported variants: player POV first; spectator/observer POV (broadcast) as a later target.
- **Resolution (M1):** round detection is tuned and measured on **720p and 1080p** player-POV VODs (the same two matches recorded at both sizes). Each has its own digit templates. Other sizes (1440p, 4K) use the nearest set scaled to the frame height and are **untested** until golden clips at those sizes exist; the app says so for any VOD that isn't 720p or 1080p.
- Minimap: **fixed orientation (not rotating), not player-centered** gives the best tracking; rotating/centered minimap requires per-frame registration (v1+).
- Best ASR: record team comms on a **separate audio track** (e.g. OBS multi-track: track 1 game, track 2 Discord/VALORANT voice). If mixed, the optional separation stage is used.
- In player-POV VODs the minimap shows teammates continuously and enemies only when revealed; VOD-only mode therefore tracks allies reliably and enemies as sparse sightings.

## 4. Pipeline stages (sidecar)

Each stage reads/writes files in the analysis cache dir, is idempotent, resumable, emits `progress` events, and records `source` + `confidence` on everything it produces.

1. **ingest** — `ffprobe` metadata (duration, fps, resolution, video codec, container, audio tracks); any file ffprobe reads as video is accepted whatever its extension, and the picker and drop target take any file (M3). Tested by generating clips at test time: H.264 MP4, VP9 MKV, VP8 WebM, MPEG-4 AVI, ProRes MOV, MPEG-2 TS and M2TS, WMV2, FLV, M4V, HEVC MKV, AV1 MKV and a file with no extension, with AAC, Opus, Vorbis, MP3, PCM, AC-3, WMA and FLAC audio. A file with no video stream or that ffprobe can't read fails with a plain message, and an MP4 cut off before its index was written gets `VOD_TRUNCATED` with advice to record to MKV. A file whose header has no duration is measured from its last video packet. Frames are sampled with `select` (the first frame in each 1/fps slot) and `-fps_mode passthrough`, and labelled with their presentation time from `showinfo`, so a video that starts after its audio or has holes yields no invented frames; containers without a seek index (TS, MPEG-PS, FLV, raw streams) decode from 2 s before a seek target so the first frames are not damaged. A black-bar scan (the brightest each pixel gets over 9 frames) finds the game picture, and HUD regions scale with its height, centred on it, with the minimap anchored to its left edge. A decode that stops more than 5 s before the probed duration, or ffmpeg decode errors, become quality warnings. `probe_vod` also returns `proxyReason` when a smooth 720p H.264 playback copy would help (a codec decoded on the CPU, a container that seeks slowly, or taller than 1440p); `make_proxy {path, cacheDir?}` writes it to `<analysis dir>/proxy.mp4` with NVENC, then Media Foundation, then OpenH264, timestamps passed through, and the review screen switches to it at the same moment once it exists; VOD id = `sha256:` + SHA-256 of `"<size>\n"` + first 16 MiB + last 16 MiB (the whole file once when ≤ 32 MiB), computed identically in Dart so a cached VOD opens without the sidecar; extract audio track(s) to 16 kHz mono WAV per track. Both `ffmpeg` and `ffprobe` are needed: `scripts/fetch_ffmpeg.ps1` (upstream) fetches only `ffmpeg`, so a packaged Pango must also ship `ffprobe` (dev uses the ones on PATH or `PANGO_FFMPEG_DIR`).
2. **hud_layout** — M1 covers the top bar only (ally score, round timer, enemy score), measured on the 720p golden VODs as pixels in a 1280×720 reference frame (top bar `(516, 12, 248, 36)`). VALORANT scales its HUD with the frame height and centres the top bar, so other sizes map `x → W/2 + (x − 640)·H/720`, `y → y·H/720`. Digit templates come in native sets per height (`sidecar/assets/digits/` for 720p, `assets/digits/1080p/`); a VOD uses the set nearest its height on a log scale, scaled by the height ratio, and the chosen set's hash is part of the cache key. The 1080p set is labelled from the 720p pass over the same match (`tools/label_digits.py paired`). Manual override per resolution: `%LOCALAPPDATA%\IcarusPango\roi_overrides.json` (a calibration UI is later work). The minimap ROI comes with M2a; killfeed and scoreboard ROIs with M4.
3. **rounds** — sample the top bar at 2 fps (ffmpeg crop to a raw pipe) → digit template matching on the white channel for both scores and the `M:SS` timer. What the HUD does on the golden VODs: the buy phase starts the timer at ~0:30 (any upward jump into 0:20–1:00 counts), combat starts it at ~1:40 (1:20–2:00), a spike icon replaces the digits after a plant, and the post-round countdown is shown with decimals, which the `M:SS` reader ignores. Round end = a score going up by one, accepted only when the changed side reads its new value in ≥ 4 of the next 6 frames (the end screen can garble the other side). The end is dated to the earliest frame in the preceding window that already reads the new value, stopping at any confident read of the old one, so a flash that hides the other side doesn't push the end late. Round start = a timer reset into the buy range, judged against the countdown projected from the last reading (history resets at each round end); when the buy start isn't seen it falls back to the previous round's end + 7 s (confidence 0.6), or for the first round to the first readable score (0.5). Round number = ally + enemy before the round + 1; **scrims often play all 24 rounds**, so reaching 13 doesn't end the match; rounds 13–24 are the second half, 25+ overtime with sides swapping each round. Side is set only when the user says which side the team started on (`sideSource: "user"`); M1 doesn't infer it. Output: `rounds[]` with `vodStartMs`, `vodBuyEndMs?`, `vodEndMs`, `number`, `half`, `scoreBefore`, `side?`, `winner?`, `source: "cv"`, `confidence`.
4. **hud_economy** (VOD-only) — during buy phase: OCR own credits, detect buy menu/loadout icons; from the TAB scoreboard frames if present, read per-player agents/credits/weapons. Agents for allies from the HUD portraits (template matching against `assets/agents`).
5. **minimap** (VOD-only, or to validate mode A) — sample minimap ROI at 5 fps; preprocess (mask map art via per-map reference image); detect agent icons by multi-scale template matching with team-colour ring masks; non-max suppression; track with Hungarian assignment + constant-velocity Kalman; identity = agent icon class. Map pixel → minimap UV via a per-map homography (calibrated once per map/resolution/zoom; auto-refined with replay ground truth when available) → game world via VALORANT map UV transform (`xMultiplier/xScalarToAdd/yMultiplier/yScalarToAdd`, published per map by valorant-api.com `/v1/maps` and described in `docs/vision-model.md`) → Icarus map via existing `ReplayMapProjection`.
   - **M2a:** the detector is a small CenterNet trained locally in `sidecar/train` (Apache-2.0, about 1.9 million parameters). Ultralytics is never shipped. The sidecar runs the exported ONNX. Training data is synthetic, then pseudo-labels from the VOD itself. There is no correction tool. Measured numbers are in `docs/pango/M2_REPORT.md`.
   - **M2b:** the stage runs at 10 fps when the pinned ONNX and an accepted calibration for that file name and height are already on disk. It does not calibrate a new video by itself. It writes `pango.icrp` and fills `positions` and `players`. A side the user did not set is inferred from the ally centroid at the barrier. Tracks shorter than 5 frames are dropped. With the `gpu` extra the detector runs on CUDA 13 at about 5 ms a crop on the 3070, and a full video finishes the minimap stage in 157 to 274 s. Without that extra it uses the CPU, about 80 ms a crop. The Snapshots tab steps every 2.5 s, can export a round as `.ica`, and can open that strategy in the editor.
6. **asr** — choose comms track (user pick or auto: a track whose title names it as voice, such as Discord, Mic, Voice or Comms, wins when Silero VAD finds at least 2% speech on it; otherwise the track with the highest VAD speech ratio) → optional separation (Demucs vocals, flagged dev-only) → faster-whisper `large-v3` (fp16 on CUDA; `large-v3-turbo` "fast" preset; int8 CPU fallback) with built-in Silero VAD, `language="en"`, `initial_prompt` from vocab + map, `hotwords` = agents + map callouts, `condition_on_previous_text=False` (anti-hallucination) → word timestamps (WhisperX alignment when installed) → optional diarization (pyannote community-1, offline after one-time gated download) with speaker→player naming done by the user once per team.
   - **As built in M1:** faster-whisper only (no WhisperX, diarization or separation yet; `separation: "none"` is recorded). Each round is its own window so comms stream to the UI round by round: a round owns the audio from its buy start to the next round's buy start (post-round talk stays with the round that just ended), padded 2 s each side, and a segment belongs to the round whose span holds its midpoint. Segments with `no_speech_prob > 0.6` and `avg_logprob < −1.0`, and stock hallucinations ("Thank you.", "Thanks for watching") below 0.75 confidence, are dropped. Models come from pinned Hugging Face commits through Pango's own downloader (size + SHA-256 checked, cancellable, only after the user agrees in the app); `huggingface_hub` is forced offline. CUDA libraries come from the `nvidia-cublas-cu12` / `nvidia-cudnn-cu12` wheels. Without a usable CUDA GPU the `cpu` preset (small, int8) is used with a warning.
   - **M2c:** speaker labels run when a Hugging Face token is in the environment or in `%LOCALAPPDATA%\IcarusPango\hf_token`, and the pinned `speaker-diarization-community-1` files are already on disk. `label` never downloads. The download is a separate call, after the account has accepted the model terms, and it checks size and SHA-256. The worker is a separate process, telemetry is forced off, and the audio is passed in memory. A missing token or a missing model leaves every line unlabelled. Forget voices deletes `%LOCALAPPDATA%\IcarusPango\voices`. See §14.5.
7. **vocab_correct** — deterministic post-correction against `sidecar/vocab/valorant.yaml`, restricted to the current map's callouts and the lobby's agents; keep `rawText` and a list of corrections; never touch common English words. Rules, in order: `site` ("a" → "A" only before A-site words), `term` (exact after squashing, or fuzzy ratio ≥ 88 with a matching phonetic key, or ≥ 94), `misheard` (fixed mishearings such as "Fenix" → Phoenix, always applied), `homophone` ("jet" → Jett, "sky" → Skye… only when that agent is in the lobby), `numbers` ("two B" → "2 B", "eighty" → "80", "one thirty" → "1:30"). Case-only fixes are applied silently.
   - **Deviation from v0.1:** community aliases ("brim", "kj") are **kept as said**, not rewritten to the full name. Teams use them as names, rewriting adds nothing a reader needs, and every rewrite is a chance of a false correction. The aliases stay in the vocab for biasing and term matching.
8. **fuse** — mode A: align + attach replay facts; mode B: merge CV facts. Assign every transcript segment and event to a round by VOD time. Produce `events[]` (kills, plant, defuse, round end, callouts mentioning sites).
9. **export** — `analysis.json` + (from M2) `pango.icrp`, a synthetic decoded replay built from the tracked minimap positions (§14.3); sidecar never writes into the Icarus library.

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
  "positions": { "file": "pango.icrp", "format": "icrp1", "source": "minimap", "timeBase": "vod", "detector": "minimap-centernet-0.1.0", "calibration": { "map": "haven", "residualMapUnits": 4.2 } },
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
  "comms?": {
    "status": "ok|partial|failed|queued|skipped", "promptVersion": "comms-2",
    "reason?": "no-model|no-engine|no-transcript", "family?": "qwen|llama",
    "model?": { "id": "qwen2.5-7b-instruct-q4_k_m", "sha256": "…", "nCtx": 8192, "gpuLayers": -1, "slowMode": false },
    "rounds": [
      { "round": 0, "status": "ok|silent|failed", "score?": 45,
        "subScores?": { "clarity": 40, "infoTiming": 50, "callAccuracy": null, "noise": 60, "leadership": 55 },
        "issues": [ { "type": "vague_call", "segment": "r0s1", "line": 2, "vodMs": 120000, "speaker?": "Speaker 2",
                      "quote": "they're there", "whyBad": "No place or number.", "betterCall": "two A Long",
                      "confidence": 0.7, "source": "llm" } ],
        "goodMoments": [ { "type": "good_plan", "segment": "r0s0", "line": 1, "vodMs": 61900,
                           "quote": "End goal might be B to A", "whyGood": "Sets a plan before the barrier drops.",
                           "confidence": 0.79, "source": "llm" } ],
        "summary?": "A plan early, then a vague enemy call.", "takeaway?": "Say a place and a number with every call.",
        "source": "llm", "confidence?": 0.74 }
    ],
    "match?": { "averageScore": 45, "roundsScored": 1, "roundsFailed": 0, "worstRounds": [0],
                "issueCounts": { "vague_call": 1 }, "coach": [] },
    "warnings": []
  },
  "quality": { "roundsDetected": 24, "roundsExpected?": 24, "minimapCoverage": 0.91, "warnings": [] }
}
```

Fields added in M1 without a version bump (additive, optional, older readers ignore them): `rounds[].sideSource` ("user" when the user gave the starting side), `transcript.audioTrack`, `transcript.separation` ("none" until separation exists), `segments[].source` ("asr"). M1 writes `"positions": null`, empty `players`/`events`/`economy`, and no `replay`/`perspective`.

Schema 2 (M3) adds optional `comms`. A version 1 file still loads; it simply has no `comms`. The app refuses schema 3 and newer. Each issue and good moment quotes words that appear in a transcript line of that round. The time and the speaker are copied from that line, so a quote the model invented is dropped and counted. `callAccuracy` is null when that round had no minimap positions. Scores are whole numbers from 0 to 100. `confidence` on a round is the duration-weighted speech-model confidence of its lines. `status: "queued"` means no comms model was installed yet: the analysis directory waits in `comms_queue.json` and runs when a download of that family finishes. A round with no lines is `silent` and is not sent to the model.

Local files outside the analysis cache (M3), all under `%LOCALAPPDATA%\IcarusPango\` unless the user moves storage:
- `settings.json`: `{storageDir, autoDownload, llmFamily: "qwen"|"llama", weakRoundScore}`. Read by both the app and the sidecar; each keeps keys it does not own. `autoDownload` is false until the user says yes (installer task "Download AI models now", the pill, or the Downloads panel), so nothing downloads without consent.
- `downloads.json`: `{wanted[], paused[]}`, so a restart resumes queued downloads from their `.part` files.
- `<storage>\models\…` (or `PANGO_MODELS_DIR`) for Whisper, LLM, minimap and pyannote weights; `<storage>\tools\uv` and `<storage>\tools\ffmpeg` for tools fetched when they are not on PATH. Game icons stay in `assets_cache`.
- The pins live in `assets/manifest.json` (id, title, kind, priority, licence, required_for, gpu_tier, dir, files[{name, url, size, sha256}], revision, auth). GPU tiers: high is 6 GB of VRAM or more, mid 3 to 6 GB, low under 3 GB or no NVIDIA card. Whisper and LLM entries are alternatives: the first one matching the tier (and the chosen LLM family) is recommended.

`pango.icrp` (M2): the same container Icarus's own replay decoder writes (`docs/replay-format.md`: `ICRP` magic, `formatVersion` 1, JSON document, 24-byte movement records), filled from CV instead of a `.vrf`. Time is VOD milliseconds, positions are Unreal world centimetres exactly as a replay's, players are keyed by a synthetic `pango:<n>` subject with the valorant-api agent UUID, teams are `Blue` (ally) and `Red` (enemy). `rounds[]` carry `startMs`, `combatStartMs` (barrier drop), `endMs`, `attackingTeam`. Fields CV can't know (vitals, kills, economy, utility) are left out, never guessed. Because the file is a replay document, mode A and mode B feed the same Icarus code (`ReplayFrameBuilder`, `ReplayCanvas`, `ReplayCapture`). This replaces the `positions.bin` record layout of v0.1, which no milestone had written (M1 wrote `positions: null`).

## 6. Sidecar protocol (NDJSON over stdio)

Request: `{"id":"1","method":"analyze","params":{…}}` · Event: `{"id":"1","event":"progress","stage":"asr","pct":0.42,"message":"Transcribing round 7"}` · Result: `{"id":"1","result":{…}}` · Error: `{"id":"1","error":{"code":"VOD_UNREADABLE","message":"…","userMessage":"…"}}`.
Methods: `ping`, `probe_vod {path}`, `analyze {vodPath, replayJsonPath?, options{asrPreset, diarize, separate, stages[]}, cacheDir}`, `cancel {id}`, `vocab_get`, `vocab_add_terms {terms[]}`, `export_dataset {analysisDir, outDir}` (M5). stdout carries only protocol lines; logs go to stderr and a rotating file.

**As built in M1:**
- `ping` → `{version}`; `cancel {id}` → `{id, cancelled}` (both answered on the reader thread, so a cancel reaches a running request).
- `probe_vod {path}` → `{path, id, durationMs, container, width, height, fps, videoCodec, audioTracks[{index, codec, channels, label}], proxyReason}`.
- `make_proxy {path, cacheDir?}` → `{path, encoder, seconds, reused}`, with `progress` events on stage `proxy`.
- `model_status {preset}` → `{preset, model, present, bytes, licence, cuda}`, so the app can ask before a download.
- `analyze {vodPath, map, audioTrack?, startingSide?: "attack"|"defense", agents?[], options{asrPreset: "accurate"|"fast"|"cpu", allowDownload, stages?: ["rounds","asr"]}, cacheDir?}` → `{path, vodId, roundsDetected, segments, warnings}`. Events while it runs: `progress {stage: ingest|rounds|audio|model|asr|export, pct, message}`, `round {round}` for each detected round once the rounds stage ends, and `segments {round, segments[]}` as each round's comms are transcribed (already vocab-corrected). Stages cache their output, so a cancelled or failed run resumes where it stopped.
- `vocab_*` and `export_dataset` are not built yet. Logs go to stderr only (the app keeps the last 200 lines for "show details").

**Added in M3 (downloads):** request handlers run on their own threads, so status polls answer while an analysis runs.
- `engine_status` → `{version, asr, gpu, llm, diarize}`: which optional extras the environment has. The app runs `uv sync --frozen --inexact --extra …` for the missing ones (`asr`, `gpu` and `llm` with an NVIDIA card or `llm-cpu` without, `diarize` only when a Hugging Face token exists).
- `assets_status` → `{assets[], hardware{gpu, tier, storage, freeBytes}, settings, recommended[], active, storageBytes}`. Each asset row has `id, title, kind, family, licence, requiredFor, gpuTier, bytes, doneBytes, onDiskBytes, speed, etaS, filesDone, filesTotal, state (idle|queued|downloading|paused|waiting|failed), installed, recommended, downloadable, auth, note, error{code, message}, path`.
- `assets_download {ids?}` queues the given ids or every recommended missing one; `assets_pause|assets_resume|assets_cancel {id}`; `assets_verify {ids?}` re-hashes installed files and drops broken ones (progress stage `verify`); `storage_move {path}` moves models and tools to a new folder (progress stage `move`, refused with `BUSY` while a download runs).
- CLI for the same: `pango-sidecar assets status|download|verify` and `pango-sidecar probe <file>`.

**Added in M3 (comms):**
- `analyze` may include stage `comms` (it does, unless the caller passes a stage list without it). While it runs, `progress` uses stage `comms`, and `comms {round}` is sent as each round is scored. The result gains `comms`: the status string (`ok`, `partial`, `failed`, `queued` or `skipped`).
- `analyze_comms {analysisDir}` or `analyze_comms {vodId, cacheDir?}` scores an analysis already on disk and rewrites `analysis.json` at schema 2. Same `progress` and `comms` events. Result: `{path, status, reason?, family?, model?, stats?}`.
- CLI: `pango-sidecar analyze-comms <analysis dir> [--family qwen|llama]`. `pango-sidecar eval comms` is the measurement run (M3 report).

## 7. UI

- **Library entry**: "Review a match" (drop a VOD, optionally a `.vrf`). Drag-and-drop uses existing `desktop_drop`. The Replays tab also lists videos that already have an analysis cache, newest first. Opening one loads that cache, so the video and its transcript stay on the same clock. The list is the cache, not a library entry.
  - **M1 placement, needs the owner's approval:** the button sits in the library title strip on the **Replays tab**, beside Add replay. `DESIGN.md` says nothing else goes in that strip, so this is a deliberate exception: Replays is where a user already goes to look back at a game, and the strip is the only place the tab has actions. If that's not acceptable, the alternative is a card at the top of the Replays content area.
  - M1 leaves out the buy type badge (M4) and speaker colours (needs diarization); the round list shows a flag on rounds detected below 80 % confidence, and transcript lines below 50 % are dimmed.
- **Match Review screen** (three panes): left = round list (number, side icon, score, winner, buy type badge: pistol/eco/force/full); center = video player with round markers on the scrubber; right = transcript for the selected round, auto-scrolling, click a line to seek, speaker colours, corrected terms underlined (hover shows raw).
- **Map timeline** tab: Icarus map with player dots/agent icons at the current VOD time (reuse `lib/replay/replay_playback.dart`/`replay_frame.dart` rendering), trails toggle, kill/plant markers, transcript bubbles near the speaker's position; play/pause synced with the video both ways.
- **Pre-round overview** card per round: side, score, both teams' agents, credits/buys (from replay or OCR, with confidence), start positions snapshot at barrier drop, previous-round outcome, first callouts of the round.
- **Round snapshots** tab (M2b): each round as steps at a fixed 2.5 s interval (round time 0:00, 0:02.5, 0:05, …), each step a snapshot of every tracked agent on the Icarus map; stepping and autoplay stay in sync with the VOD and the transcript in both directions; **Export round (.ica)** / **Export match** turns every step into a page of a normal, editable Icarus strategy. Details in §14.4.
- **Capture**: "Send this moment to a strategy page" via the existing replay-capture flow.
- All long work shows a stage-by-stage progress panel; failures are plain-language with a "show details" for logs.
- Follow `DESIGN.md` and `lib/const/settings.dart` values; no new design system.

## 8. Accuracy targets (measured on the test set, §10)

Since the M2 amendment there is no corrected truth. Each target below is reported against the synthetic held-out set where that can measure it (minimap detection, ID and position), and otherwise only as a labelled proxy (round boundaries: score progression, timer and 720p vs 1080p agreement; ASR: VALORANT-term recall on the hotword list and large-v3 vs turbo agreement; diarization: cluster stability). A proxy that passes does not prove the target is met.

| Metric | MVP target | v1 target |
|---|---|---|
| Round boundaries detected (±1 s) | ≥ 98 % | 100 % |
| Round number correct | 100 % of detected rounds | 100 % |
| Mode A VOD↔replay alignment residual | ≤ 250 ms | ≤ 100 ms |
| Mode B ally position: detected when visible | ≥ 85 % | ≥ 95 % |
| Mode B ally position error | ≤ 4 % of map width (median) | ≤ 2 % |
| Agent identity accuracy (tracks) | ≥ 90 % | ≥ 98 % |
| Minimap detector mAP@0.5 (centre-point match within 2 % of map width), corrected test set | ≥ 0.90 | ≥ 0.95 |
| Per-detection agent ID accuracy (roster-conditioned) | ≥ 95 % | ≥ 98 % |
| Position error at the 2.5 s grid, median, Icarus map units (map height = 1000) | ≤ 25 (≈ 2.5 % of map height) | ≤ 12 |
| Side (attack/defense) inferred correctly per round | ≥ 95 % | 100 % |
| Diarization error rate on hand-labelled comms clips | measure first, then set (M2c) | set after M2c |
| ASR WER on comms test set (separate track) | ≤ 20 % | ≤ 12 % |
| VALORANT term recall (agents/callouts/abilities) after biasing+correction | ≥ 85 % | ≥ 95 % |
| False corrections introduced by vocab_correct | ≤ 1 % of tokens | ≤ 0.5 % |

## 9. Performance targets (reference PC: Ryzen 7 5800X, 32 GB RAM, RTX 3070 8 GB)

- 40-min 1080p60 VOD, full pipeline mode A: ≤ 10 min; mode B: ≤ 20 min.
- ASR (large-v3-turbo, fp16): ≥ 20× realtime; large-v3: ≥ 8× realtime. VRAM ≤ 6 GB peak (leave room for the app).
- Rounds pass: ≤ 2 min for 40 min VOD (2 fps ROI decode via ffmpeg hw decode where available).
- Minimap pass (M2a): ≤ 5 min for a 45 min VOD at 10 fps; detector ≤ 5 ms per crop on the GPU in batches, ≤ 25 ms on the CPU; model file ≤ 20 MB; VRAM ≤ 1 GB.
- Round → strategy (M2b): building a 100 s round (about 40 pages) ≤ 2 s; opening it in the Icarus editor within the time measured for a hand-made strategy of that size (measure; if too slow, offer a 5 s interval).
- UI: seek→map update ≤ 50 ms; app never blocks on the sidecar; first transcript lines visible while later stages still run (stream partial results per round).
- CPU-only fallback must work (slower; int8 small/medium model) and say so.

## 10. Testing strategy

- **Golden test set** (kept out of git, path in `sidecar/samples/README.md`): ≥ 6 VODs across ≥ 4 maps, both halves + overtime, at 1080p and 1440p; at least 3 with matching `.vrf` (mode A ground truth) and at least 2 with separate comms track; 30–60 min of hand-corrected comms transcripts.
  - **M1 set (what exists today):** 2 player-POV scrim VODs, each recorded at 720p and at 1080p, Haven and Sunset, 24 rounds each, no overtime, comms mixed into the single game audio track, no `.vrf`. The M1 plan had the owner correct drafted truth files; the M2 amendment drops that. `truth/*.draft.json` stay as tool output and are never treated as truth. This set is far smaller than the target set, and every real-video number from it is a proxy.
- **Ground truth from replays**: out of scope since the M2 amendment (no `.vrf`).
- **Synthetic truth** (M2): minimap frames composited from agent icons and minimap backgrounds, labelled by construction; held-out seeds and maps are the minimap test set.
- **Sidecar unit tests** (pytest): digit templates on cropped fixtures (the same frames at 720p and 1080p), round-state machine on synthetic score/timer sequences, homography/projection math, vocab correction rules (table-driven, including "must NOT correct" cases), NDJSON protocol framing.
- **Sidecar eval scripts**: `uv run python -m pango_sidecar.eval rounds|positions|minimap|asr|diarize --set samples/` printing the §8 metrics; CI-able on small clips. Minimap evaluation is the synthetic held-out set plus real-video proxy checks (§14.2); there are no human-corrected frames.
- **Dart tests**: `fvm flutter test test/pango/` for analysis.json parsing (incl. unknown/missing fields), round/transcript sync math, sidecar client with a fake process.
- **Manual/driver**: Icarus `tool/drive` scripts for the Match Review screen once it exists; always verify existing Icarus features (strategy editor, replay viewer, `.ica` round-trip) still work.

## 11. Milestones

- **M0 – Fork hygiene (done by setup)**: clone, remotes, docs, sidecar skeleton. Exit: `fvm flutter run -d windows` works signed-out; `uv run pango-sidecar --selftest` passes.
- **M1 – VOD timeline MVP**: sidecar NDJSON server + ingest + rounds (score/timer) + ASR with vocab biasing & correction; Flutter Match Review screen with media_kit player, round list, synced per-round transcript. Exit: on 2 golden VODs, all rounds found with correct numbers, transcript visible per round and click-to-seek works.
- **M2 – Positions, round snapshots, speaker labels** (replaces the old M2 "Replay fusion" and M3 "Minimap CV"; kickoff prompt: `PROMPT_M2.md`). Built and gated in three parts, details in §14:
  - **M2a – Minimap data + model**: automatic HUD glyph census, minimap + roster ROIs, automatic per-map calibration, roster from the top-bar portraits, synthetic data, local PyTorch training + bake-off, pseudo-labels + self-training, ONNX export + pinned weights, tracker, `eval minimap`. Exit: §8 detector/ID/position targets on the synthetic held-out set, real-video proxy checks reported as proxies, speed targets met.
  - **M2b – Round snapshots in Icarus**: `pango.icrp` from tracked positions, CV side inference, 2.5 s snapshot stepper synced with VOD and transcript, `.ica` export of rounds as multi-page strategies. Exit: a real round exported, re-imported and edited in Icarus; snapshot proxy checks reported.
  - **M2c – Speaker labels**: automatic diarization in an isolated worker (skipped without a Hugging Face token), voice profiles stable across VODs, on-screen speaker names if the HUD shows them, speakers in the transcript panel. Exit: proxy diarization metrics reported (no DER without labels).
  - **M2d (stretch, not in the kickoff)**: sequence model that smooths and fills positions between detections, utility/spike/dead-marker classes, active-learning loop.
- **M3 – Local comms analysis, dashboard, background downloads, any video format** (the old M3 "Minimap CV" was absorbed into M2a/M2b). Plan: `docs/pango/M3_PLAN.md`. Any file ffprobe reads is accepted, frames carry their presentation time, HUD regions sit inside the detected game area, and a playback proxy is offered for files media_kit may not play smoothly. An asset manager downloads the sidecar environment, ffmpeg, Whisper, the LLM for the PC's VRAM tier, the minimap model and game assets in the background, resumable and SHA-256 checked. A local LLM (Qwen2.5-7B-Instruct Q4_K_M by default, Llama-3.1-8B-Instruct as the alternative) scores each round's comms through a JSON schema, quotes checked verbatim, and the Comms dashboard shows round scores, issues and a coach summary. Exit: synthetic-issue precision and recall, score spread over three runs, format and download tests, measured numbers in `docs/pango/M3_REPORT.md`.
- **M4 – HUD economy & events (VOD-only)**: buy-phase credits/loadout OCR, killfeed parsing, pre-round overview without replay.
- **M5 – VALORANT ASR tuning**: in-app transcript correction → dataset export (audio clips + text, JSONL); LoRA fine-tune script (HF transformers + PEFT on whisper large-v3-turbo), merge + convert to CTranslate2, model switcher, A/B eval vs base. Exit: WER and term-recall improvement on held-out set.
- **v1 – Polish & packaging**: voiceprint memory for speaker → player mapping, rotating-minimap registration, spectator/broadcast HUD profile, packaged sidecar, first-run model download, licence/attribution screen.

## 12. VALORANT vocabulary & fine-tuning plan

- `sidecar/vocab/valorant.yaml`: agents (+ nicknames), abilities per agent, weapons, economy terms, generic calls, and per-map callouts. Per-map callouts are seeded from valorant-api.com `/v1/maps` `callouts[]` (`superRegionName` + `regionName`, e.g. Ascent: "A Tree", "B Boat House", "Mid Catwalk"); Icarus's `assets/maps/*_call_outs.svg` labels are outlined paths, not text, so they can't be parsed. `sidecar/tools/build_vocab.py` regenerates the file; hand-added community slang lives in a separate `slang:` section that the generator preserves.
- Biasing: `initial_prompt` (≤ ~200 tokens: map name + the lobby's agents + top callouts in a natural sentence) and `hotwords` (comma list) per map.
- Fine-tune (M5): data = the user's own team comms (with team consent) corrected in-app + synthetic augmentation (TTS of templated calls like "{n} {site} {area}" mixed with game-audio noise at 0–10 dB SNR). Train LoRA (r=32) on decoder + encoder attention, 3–5 epochs, early stop on held-out WER; never evaluate on clips used for training. Output CTranslate2 model dir, selectable in settings.

## 13. Licences & attribution

- Icarus is Apache-2.0 (© 2026 Dara Adedeji, see `NOTICE`). Keep `LICENSE` and `NOTICE`; add a prominent notice that files were modified (Apache-2.0 §4(b)); add our own copyright lines only to new files; do not use the "Icarus" name/logos in a way implying endorsement (Apache-2.0 §6 grants no trademark rights) — rename the product (e.g. "Pango Review") before any public distribution and replace store identity in `pubspec.yaml` `msix_config`.
- Third-party: vrfkit Apache-2.0 (Icarus excludes GPL Oodle code — keep it that way), faster-whisper MIT, WhisperX BSD-2, pyannote MIT code + CC-BY-4.0 gated model, Whisper weights MIT/Apache-2.0, Demucs MIT code but research-only weights (do not ship), media_kit MIT + LGPL libmpv, ffmpeg LGPL build for shipping (ADR 0004). Avoid AGPL (e.g. Ultralytics) in anything distributed.
- M2 additions: PyTorch (BSD-3, training only, in `sidecar/train/`, never in the shipped sidecar), ONNX Runtime (MIT), SciPy (BSD-3), YOLOX (Apache-2.0, code and weights, benchmark candidate), RF-DETR Nano–Large (Apache-2.0; XL/2XL and the `plus` sizes are PML 1.0 and must not be used: https://docs.roboflow.com/models/model-licenses), Ultralytics YOLO (AGPL-3.0, reference benchmark only, never shipped). Weights Pango trains itself are stored outside git (§14.2).
- Not affiliated with Riot Games; VALORANT assets remain Riot's. Agent icons and map art fetched from valorant-api.com are used locally to build training data and are never committed or redistributed; check Riot's current policy on derived models before any public release.

## 14. Minimap model, round snapshots and speaker labels (M2)

Written at the start of M2 from the M1 code and two looks at golden frames; every item marked *verify* must be checked by the agent on real frames before it is relied on. **The M2 amendment (§1) overrides this section where they conflict**: no gold set or correction tool (synthetic data, pseudo-labels and self-training instead), automatic calibration, no `.vrf` path, proxy metrics on real video.

### 14.1 Source video facts to verify first (glyph census)
- The two golden VODs look like **observer/spectator recordings**, not plain player POV: `samples/haven/frames/full_600.png` shows a "SWITCH PLAYER" label with the watched player's name, a "(Broadcast)" chat tag and five ally and five enemy portraits in the top bar. *Verify* what that means for the minimap: whether both teams are always drawn, which marker kinds exist (ally, enemy, the watched player with a view cone, spike, dead players, utility), how the marker looks at 720p and 1080p, and whether the watched-player cone helps or hurts detection.
- In the two Haven frames viewed, the minimap sits at the top left (roughly the first 23 % of the width and 40 % of the height, circular fade) and kept the same orientation on attack and defense. *Verify* on every round; if it ever rotates, §3's rotating-minimap work moves into M2a.
- The top-bar portraits give the **roster** (10 agents, team split) for free; the detector uses it as a prior (§14.2). *Verify* the portrait ROI and template source.
- Output: `docs/pango/M2_GLYPHS.md` with crops and the final class list.

### 14.2 Minimap model (M2a)
- **Task**: per minimap crop, find every marker centre and say which agent and which team it is. Classes come from the census; the minimum is `agent × team`, with `self`, `spike` and `dead` added only if the census finds them. Utility icons are M2d.
- **Model (decision)**: a small CenterNet-style network written in this repo (heatmap + sub-pixel offset + agent logits + team logits, optional cone-direction head), small ResNet/MobileNet-style backbone **trained from scratch** (no pretrained weights, so no weight-licence question), input a fixed-size resize of the minimap crop, ~1–3 M parameters. Why: icons are tiny, few (≤ 10), of a fixed art style, so a full YOLO/DETR is overkill; own code has no licence strings; it exports to plain ONNX. **Bake-off**: YOLOX-tiny/s (Apache-2.0) and RF-DETR Nano or Small (Apache-2.0) on the same data and budget; Ultralytics YOLO may be run as a *non-shipping* upper bound only. Pick on ID accuracy, position error, latency, export simplicity and licence; record the table in `M2_REPORT.md`.
- **Roster conditioning**: at inference, agent logits are masked to the 10 agents in the lobby and each agent may appear once per team; this resolves most ID ambiguity.
- **Data plan**: (1) *bootstrap* labels: multi-scale template matching of valorant-api agent icons (verify which valorant-api image matches the glyph) with team-ring colour masks, confidence-gated and made consistent over time by the tracker ("silver" labels); (2) *synthetic*: composite the agent icons onto valorant-api map art and onto real minimap backgrounds, random walkable positions and real silver trajectories, 0–3 overlapping icons, scale for 720p/1080p, blur, gamma, H.264 recompression, view-cone wedges, pings, circular-fade edge, callout text; seeded and reproducible; ~~(3) *gold*: a human-corrected set~~ — **replaced by the M2 amendment**: (3) *self-training*: pseudo-labels from the owner's VODs (model + templates, kept only when tracked over ≥ 5 frames, plausible speed, inside the walkable area, in the lobby roster and once per team), retrain, at most 3 rounds or until validation stops improving. **Splits by round and by VOD**, never by frame: pseudo-labels come from rounds 1–16 only; rounds 17–24 stay unseen for the real-video proxy checks; plus a leave-one-VOD-out run (train Haven, test Sunset and back). The synthetic held-out test uses seeds and maps never trained on. Two maps only: say plainly that other maps rest on synthetic data until more VODs exist.
- **Storage (outside git)**: datasets `%LOCALAPPDATA%\IcarusPango\datasets\minimap\v<N>\` with a manifest of hashes and seeds; runs `...\models\minimap\runs\`; shipped weights `...\models\minimap\<name>-<semver>\{model.onnx, manifest.json}` where the manifest holds SHA-256, classes, input size, training-data hash, git commit, metrics and licence, and is pinned in code like `asr.MODELS`.
- **Training**: PyTorch in its own uv project `sidecar/train/` (CUDA 12 wheels), AMP fp16, seeded, ≤ 2 h per run on the RTX 3070 8 GB; torch never enters the shipped sidecar.
- **Inference**: ONNX Runtime in the sidecar. The `gpu` extra installs `onnxruntime-gpu` 1.32, which is built for CUDA 13, plus the CUDA 13 wheels it needs, including `nvidia-cublas`. The driver on the reference PC reports CUDA 13.1. ASR stays on its CUDA 12 wheels. Without the extra the detector uses the CPU package. A test checks torch-vs-ONNX parity.
- **Calibration**: per map and per VOD, register the minimap crop to the valorant-api map image (ECC/feature registration inside the circular mask) → minimap UV → game world centimetres through the map's `xMultiplier/yMultiplier/xScalarToAdd/yScalarToAdd` (stored in `vocab/valorant.yaml`) → Icarus through `ReplayMapProjection`. Residuals are reported in Icarus map units (`CoordinateSystem.worldHeight` = 1000) and as a percentage of map width; a sanity check places allies at barrier drop inside their spawn. *Verify* the transform's axis convention against the Icarus map art (overlay) before trusting it.
- **Tracker**: Hungarian assignment + constant-velocity Kalman, identity from the detector under the roster constraint, gaps ≤ 1.5 s filled by interpolation and marked lower confidence, no invented positions beyond that.
- **Metrics** (`eval minimap`): mAP@0.5 with centre-point matching, per-detection and per-track ID accuracy, position error in pixels, % of map width and Icarus map units, tracker ID switches, inference speed. Report val and test separately; never tune on test.

### 14.3 Synthetic replay (M2b)
`export` writes `pango.icrp` (§5) so that the existing replay stack draws CV positions. Cones must not be drawn (CV has no reliable yaw): the Pango side converts `PlacedViewConeAgent` to `PlacedAgent` after `ReplayFrameBuilder.frameAt`, without editing upstream files if possible. Alive/dead comes from the top-bar portraits if the census shows they grey out, otherwise a lost marker is simply omitted. Side per round: user-given starting side first, else inferred from where allies stand at barrier drop (nearest "Attacker Side Spawn" / "Defender Side Spawn" callout) and scored against the user's answer.

### 14.4 Round snapshots (M2b)
- **Clock**: round time 0:00 = barrier drop (`vodBuyEndMs`, the 1:40 timer start); if unknown, buy start + 30 s with a warning. Optional extra first page "Spawn" at buy start. Snapshots at `t0 + k × 2500 ms` up to round end, plus a last page at round end; spike plant is named in the page title when known.
- **Page** = one Icarus `StrategyPage` built from `ReplayFrameBuilder.frameAt(t)` (agents with state, abilities/utility only where the source has them); agents keep one stable id per track across pages so the editor's page transition animates them. Page name `m:ss.s`; optional transcript text of that 2.5 s as a `PlacedText`.
- **Strategy** = one per round (`<Map> R07 · attack · 5-7`), written once through `LocalLibrary().changePages` (not page by page), local mode only. **Export**: a round or the whole match as `.ica` (`StrategyImportExportService.zipStrategy`) and a folder export for the match; round-trip tested.
- **Stepper UI**: step back/forward, autoplay at 1×/0.5×/2×/4× (real time = 2.5 s per step at 1×), scrubber with the 2.5 s ticks; video, map step and transcript line follow each other in both directions.
- **Mode A**: dropped from M2 by the amendment (no `.vrf`).

### 14.5 Speaker labels (M2c)
pyannote `speaker-diarization-community-1` at revision `3533c8cf` (CC-BY-4.0, gated: one-time Hugging Face token and accepted terms) in its own worker process, run after ASR so VRAM and DLLs never clash with CTranslate2. The weights are checked by size and SHA-256. `label` does not download them. Telemetry is forced off (`PYANNOTE_METRICS_ENABLED=0`). CPU fallback if CUDA cannot load or runs out of memory. Skipped with a warning when no token is set, or when the checked model is not on disk. Segments get `speaker` by largest overlap. Speakers are automatic, `Speaker 1..N`. Mean embeddings stay in `%LOCALAPPDATA%\IcarusPango\voices\` so the same voice can keep a label across VODs. A later VOD reuses a label only when its cosine clears a threshold taken from that machine's same-speaker and different-speaker scores. Same-speaker scores are the median of each crop against its own centroid, and a cluster whose crops miss that centroid is left out. These profiles are biometric-like personal data: they never leave the PC, and Forget voices deletes the folder. The Haven frames that were checked showed no talking-name chip, so no on-screen name was attached. Mixed game and voice audio can split one person into several clusters. There are no speaker labels to score a DER against. The report gives cluster counts, speech share, and whether the 1080p audio of the same match kept the 720p labels.

### 14.6 Later: sequence model (M2d)
A small GRU/TCN that fills and smooths trajectories between detections, trained on synthetic and silver tracks (and decoded `.vrf` trajectories if the owner exports his own replays), conditioned on map and roster. Ship only if it beats the Kalman baseline on the corrected truth by a margin set in advance.
