# Third-party components added by Icarus Pango

| Component | Used for | Licence | Ships? | Notes |
|---|---|---|---|---|
| OpenCV (opencv-python) | HUD/minimap CV | Apache-2.0 | yes | |
| numpy | arrays | BSD-3-Clause | yes | |
| pydantic | analysis.json models | MIT | yes | |
| PyYAML | vocab | MIT | yes | |
| rapidfuzz | vocab correction | MIT | yes | |
| faster-whisper / CTranslate2 | ASR | MIT | yes | https://github.com/SYSTRAN/faster-whisper |
| Whisper large-v3 / turbo weights | ASR model | MIT (OpenAI README) / Apache-2.0 (HF card) | downloaded on first use | |
| WhisperX (optional) | alignment, diarization | BSD-2-Clause | optional | https://github.com/m-bain/whisperX |
| pyannote speaker-diarization-community-1 (optional) | diarization | CC-BY-4.0, gated | user downloads with own HF token | |
| Demucs (optional) | vocal separation | MIT code, research-only weights | **no** (dev/personal only) | https://github.com/adefossez/demucs |
| media_kit (M1) | VOD playback | MIT; libmpv LGPL build on Windows | yes | https://pub.dev/packages/media_kit |
| ffmpeg | decode/extract | LGPL build required for shipping (ADR 0004) | per ADR 0004 | dev may use any build |
| valorant-api.com data | vocab generation (dev-time) | community API, not Riot-affiliated | generated YAML only | |
