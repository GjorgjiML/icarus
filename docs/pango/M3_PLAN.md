# M3 plan: local comms analysis, dashboard, background downloads, any video format

The owner approved this plan on 2026-11-27. It follows the M3 prompt and the plan accepted in chat. Every number
in the baseline below was measured on the reference PC that day. Nothing here is pushed until the owner asks.

## Baseline

Branch `pango`, rebased on upstream `cf042b04`, with the uncommitted Replays video-history row on top.

| Check | Result |
|---|---|
| GPU | RTX 3070, 8192 MiB, 6033 MiB free with the desktop running, driver 591.86 |
| Disk | C: 19.7 GB free, which holds `%LOCALAPPDATA%`. D: 73.1 GB free |
| Models already on disk | 3.0 GB in 33 files: Whisper, pyannote, minimap |
| ffmpeg | n8.1.3 BtbN, `--enable-version3`, no `--enable-gpl`, so LGPL v3. No libx264 or libx265. H.264 encoders are libopenh264, h264_nvenc, h264_mf and h264_amf |
| Hardware decoders | cuda, d3d11va, dxva2, qsv, vulkan, d3d12va |
| uv | 0.13.7 |
| `fvm flutter test test/pango` | 61 passed |
| `fvm flutter analyze` | 86 infos, no warnings or errors. 84 are upstream lints. Two are in Pango files: `match_review_screen.dart:913` and `projection_parity_test.dart:5` |
| `uv run pytest` | 183 passed |
| `uv run ruff check .` | clean |

### What today's probe does with odd files

Generated 6 s clips, probed with the current `ingest.probe`:

- These all probe with the right codec and size: H.264 MP4, VP9 MKV, VP8 WebM, MPEG-4 AVI, ProRes MOV, MPEG-2 TS,
  MPEG-2 M2TS, WMV2 WMV, Sorenson FLV, MPEG-4 M4V, HEVC MKV, AV1 MKV, and an MKV with no file extension.
- Two audio tracks are listed. A 4:3 picture padded to 1280x720 probes as 1280x720, so the HUD regions are placed for
  a full 16:9 frame.
- Half of an MP4 whose index sits at the end fails with "This file couldn't be read as a video." That is the moov
  atom missing after a crashed recording, and the message does not say so.
- The picker in `match_review_setup.dart` only offers 8 extensions, so a `.wmv` or `.m2ts` cannot be picked even
  though the sidecar reads it.

### Frame times

`frames.iter_crops` labels frame `k` as `start + k/fps`. Compared with ffmpeg's `showinfo` presentation times at
2 fps:

- A 60 fps clip with a 1 s hole, and a TS file whose stream starts at 2.9 s, gave the same 12 times both ways.
- A clip whose video starts 0.5 s after its audio gave 9 frames from the pipe, labelled 0 to 4000 ms. ffmpeg decodes
  8 real frames there, at 500 to 4000 ms. The pipe's constant-rate output repeats the first frame to fill 0 ms.

So the index labels have been right for the golden VODs, and wrong only when the video starts late. M3 reads the
real presentation time of every sampled frame.

## Where the prompt and the facts disagree

1. **Qwen2.5-3B is not Apache-2.0.** Its Hugging Face card says `qwen-research`, a non-commercial licence. The 7B
   and 1.5B models are Apache-2.0. M3 keeps 3B as the small tier because the prompt names it, shows its licence on the
   licences screen, and never downloads it on a GPU with 6 GB free or more. If the owner wants a commercial-clean
   small tier, the swap is Qwen2.5-1.5B-Instruct Q4_K_M, 1,117,320,736 bytes, Apache-2.0.
2. **Meta publishes no GGUF.** `meta-llama` repos hold safetensors only, and `hugging-quants` has no 3.1 8B GGUF.
   M3 pins `bartowski/Meta-Llama-3.1-8B-Instruct-GGUF` at revision `bf5b95e9`, file
   `Meta-Llama-3.1-8B-Instruct-Q4_K_M.gguf`, 4,920,739,232 bytes, SHA-256 `7b064f58...557c`, licence `llama3.1`,
   ungated. The small Llama is `bartowski/Llama-3.2-3B-Instruct-GGUF` at `5ab33fa9`, licence `llama3.2`.
3. **The official Qwen 7B Q4_K_M is two files**: `-00001-of-00002` at 3,993,201,344 bytes and `-00002-of-00002` at
   689,872,288 bytes, 4.68 GB in total. llama.cpp loads the first part and finds the second beside it.
4. **The minimap detector has no download URL.** It was trained on this PC and is pinned by hash. The manifest lists
   it with no URL until the owner picks a host, such as a release on the fork. A fresh PC gets no positions until then.
   The asset manager reports that plainly.
5. **Model downloads used to need a yes.** M1 and M2c downloaded only after the user agreed. The M3 prompt asks for
   automatic downloads after install. The installer task "Download AI models now" and the first-launch pill are that
   yes. Settings has a switch to stop automatic downloads. pyannote still needs a token and accepted terms.
6. **Hardware decode is not always faster.** `frames.py` says software decode read a 720p top bar about 40x faster
   than realtime, and hardware decode was slower because frames return to system memory. M3 measures both on a real
   VOD and keeps the faster path as the default.
7. **Generated clips cannot prove round detection.** They prove containers, timestamps, audio, and black-bar
   cropping. Round digits need a real HUD. 1440p, 4K and stretched 4:3 stay "untested" until a real frame is measured.

## Work, in order

1. **Formats.** Picker and drop take any file and ffprobe decides. `iter_crops` yields real presentation times from
   `showinfo`. A black-bar scan gives the game area, and HUD regions are scaled inside it. A crashed MP4 gets a clear
   message, and a truncated MKV or TS is read as far as it decodes, with a warning. Playback offers a background
   H.264 720p proxy for files media_kit may not play smoothly. Pytest generates clips per container and codec, plus
   VFR, two audio tracks, letterbox and truncated clips. Voice-named tracks win the auto pick when they carry speech.
2. **Asset manager.** `assets/manifest.json` with id, url, size, sha256, licence, required_for, gpu_tier. A sidecar
   package downloads with HTTP Range resume, at most two at once, backoff, temp file then rename, and a JSON state
   file that survives restarts. CLI `pango-sidecar assets status|download|verify`. Dart fetches the pinned uv
   0.13.7 zip only when uv is missing, then runs `uv sync --frozen --inexact` with the extras the PC needs. The app
   bar gets a progress pill and a Downloads panel. Settings gets a storage row. Inno Setup gets an optional task.
3. **LLM.** Extra `llm`: llama-cpp-python 0.3.36 (the 0.3.37 CUDA and 0.3.38 CPU Windows wheels need AVX-512 and
   crash on this CPU), plus the CUDA 12 runtime wheel. A worker process loads one GGUF with temperature 0, a fixed
   seed, and a JSON schema grammar. Pydantic
   checks the result, quotes must be verbatim, timestamps must sit in the round, one retry, then "analysis failed".
   The model tier comes from free VRAM. Whisper and the LLM never share a process.
4. **Comms stage.** `comms_analysis` after diarization. Cache key: vod id, track, transcript hash, model sha256,
   prompt version. `analysis.json` gains `comms` and `schemaVersion` 2. The app reads version 1 and version 2. The match
   rollup is computed from the rounds. Without the model, the stage is queued and runs when the file verifies.
5. **Dashboard.** `lib/pango/comms/`: score cards, a per-round chart coloured by result, issue counts, a speaker
   table, a filtered round list, issues marked inline on the transcript with why and a better call, and Markdown,
   JSON and PDF export.
6. **Eval and report.** Synthetic transcripts with injected issues give precision and recall per issue type. Three
   repeats give the score spread. Quotes and timestamps are checked. Format decode speed, rounds per minute, peak
   VRAM and download sizes go in `docs/pango/M3_REPORT.md`.

## Done means

`fvm flutter analyze` adds no issues and the two Pango infos are fixed, `fvm flutter test test/pango` and
`uv run pytest` pass, `ruff` is clean, Icarus features still work in a running build, and THIRD_PARTY,
MODIFIED_FILES and SPEC are updated.
