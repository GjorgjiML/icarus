# Third-party components added by Icarus Pango

Versions are the ones locked in `sidecar/uv.lock` and `pubspec.lock` as of M1. "Ships" means it would be
inside a packaged Pango build; nothing is packaged yet (M1 runs from source).

## Sidecar (Python)

| Component | Version | Used for | Licence | Ships? | Notes |
|---|---|---|---|---|---|
| OpenCV (opencv-python) | 5.1.0.95 | HUD digit matching | Apache-2.0 | yes | The wheel bundles FFmpeg (LGPL) and Qt (LGPL); switch to `opencv-python-headless` before packaging. |
| numpy | 2.5.5 | arrays | BSD-3-Clause | yes | |
| onnxruntime | 1.32.0 | Silero VAD, and the minimap detector when the gpu extra is not installed | MIT | yes | The CPU package. `uv sync --extra gpu` replaces it with onnxruntime-gpu. |
| onnxruntime-gpu | 1.32.0 | minimap detector on CUDA 13 | MIT | yes (gpu extra) | Needs the CUDA 13 wheels below. The session calls `preload_dlls` before the first run. |
| pydantic | 2.14.4 | `analysis.json` models | MIT | yes | |
| PyYAML | 6.0.4 | vocab file | MIT | yes | |
| rapidfuzz | 3.14.6 | vocab correction, eval WER | MIT | yes | |
| faster-whisper | 1.2.1 | ASR | MIT | yes (asr extra) | https://github.com/SYSTRAN/faster-whisper |
| CTranslate2 | 4.9.1 | ASR inference | MIT | yes (asr extra) | |
| onnxruntime | 1.32.0 | Silero VAD inside faster-whisper | MIT | yes (asr extra) | |
| Silero VAD model | bundled in faster-whisper | voice activity detection | MIT | yes (asr extra) | |
| tokenizers | 0.22.2 | Whisper tokenizer | Apache-2.0 | yes (asr extra) | |
| huggingface_hub | 0.36.2 | imported by faster-whisper | Apache-2.0 | yes (asr extra) | Forced offline: the sidecar sets `HF_HUB_OFFLINE=1` and `HF_HUB_DISABLE_TELEMETRY=1`. Models are fetched by Pango's own downloader. |
| PyAV (av) | 19.0.2 | audio decode inside faster-whisper | BSD-3-Clause | yes (asr extra) | The wheel bundles FFmpeg libraries; check their build licence before packaging. Pango itself decodes audio with the ffmpeg CLI. |
| tqdm | 4.70.1 | dependency of faster-whisper | MPL-2.0 and MIT | yes (asr extra) | |
| nvidia-cublas-cu12 | 12.8.4.1 | CUDA GEMM for CTranslate2 | NVIDIA proprietary (CUDA EULA) | installed by uv, not redistributed by us | Redistribution terms must be checked before a packaged build bundles these DLLs. |
| nvidia-cudnn-cu12 | 9.10.2.21 | cuDNN for CTranslate2 | NVIDIA proprietary (cuDNN SLA) | installed by uv, not redistributed by us | Same as above. |
| nvidia-cublas | 13.10.0.20 | cuBLAS 13 for the minimap detector | NVIDIA proprietary (CUDA EULA) | installed by uv with the gpu extra, not redistributed by us | Provides `cublasLt64_13.dll`. Not part of the onnxruntime cuda extra. |
| nvidia-cuda-nvrtc | 13.5.37 | CUDA 13 runtime compiler for ONNX Runtime | NVIDIA proprietary (CUDA EULA) | installed by uv with the gpu extra, not redistributed by us | Same redistribution note as the CUDA 12 wheels. |
| nvidia-cuda-runtime | 13.5.37 | CUDA 13 runtime for ONNX Runtime | NVIDIA proprietary (CUDA EULA) | installed by uv with the gpu extra, not redistributed by us | Same. |
| nvidia-cudnn-cu13 | 9.28.1.4 | cuDNN 9 for the minimap detector | NVIDIA proprietary (cuDNN SLA) | installed by uv with the gpu extra, not redistributed by us | Same. |
| nvidia-cufft | 12.5.0.14 | cuFFT for ONNX Runtime | NVIDIA proprietary (CUDA EULA) | installed by uv with the gpu extra, not redistributed by us | Same. |
| nvidia-curand | 10.4.5.25 | cuRAND for ONNX Runtime | NVIDIA proprietary (CUDA EULA) | installed by uv with the gpu extra, not redistributed by us | Same. |
| nvidia-nvjitlink | 13.5.37 | CUDA 13 JIT linker | NVIDIA proprietary (CUDA EULA) | installed by uv with the gpu extra, not redistributed by us | Pulled in by nvidia-cublas. |
| Whisper large-v3 (CTranslate2 conversion) | Systran/faster-whisper-large-v3 @ `edaa852e` | ASR model, `accurate` preset | MIT | downloaded on first use after the user agrees | Pinned commit, weights checked against SHA-256 `69f74147…d4f1`. |
| Whisper large-v3-turbo (CTranslate2 conversion) | mobiuslabsgmbh/faster-whisper-large-v3-turbo @ `0a363e91` | ASR model, `fast` preset | MIT | downloaded on first use after the user agrees | Pinned, SHA-256 `e76620f8…018da`. |
| Whisper small (CTranslate2 conversion) | Systran/faster-whisper-small @ `536b0662` | ASR model, CPU fallback | MIT | downloaded on first use after the user agrees | Pinned, SHA-256 `3e305921…d671`. |
| WhisperX (optional, not used) | | alignment | BSD-2-Clause | optional | https://github.com/m-bain/whisperX |
| pyannote.audio | 4.1.1 | speaker diarization code | MIT | yes (diarize extra) | Telemetry is forced off with `PYANNOTE_METRICS_ENABLED=0` before import. |
| PyTorch | 2.8.0+cu128 on Windows and Linux, 2.8.0 CPU on macOS | diarization runtime | BSD-3-Clause | yes (diarize extra) | Not installed by a sync that omits `--extra diarize`. The training project keeps its own torch. |
| torchaudio | 2.8.0+cu128 on Windows and Linux, 2.8.0 CPU on macOS | pulled in by pyannote.audio | BSD-3-Clause | yes (diarize extra) | |
| torchcodec | 0.7.0 | pyannote.audio dependency | BSD-3-Clause | yes (diarize extra) | This machine's FFmpeg is version 8, which torchcodec 0.7 does not load. The worker reads the WAV itself and passes samples in memory. |
| pyannote speaker-diarization-community-1 | revision `3533c8cf` | diarization weights | CC-BY-4.0, gated | downloaded after the user accepts the model terms | SHA-256 checked. Stored under `%LOCALAPPDATA%\IcarusPango\models`. |
| Demucs (optional, not used in M1) | | vocal separation | MIT code, research-only weights | **no** (dev/personal only) | https://github.com/adefossez/demucs |
| ffmpeg / ffprobe | n8.1.3 (dev) | decode, crop, audio extract | LGPL build required for shipping (ADR 0004) | per ADR 0004 | Run as subprocesses. |
| valorant-api.com data | | vocab generation and the minimap art/icons used to train (dev-time) | community API, not Riot-affiliated | generated YAML only. Icons and map art stay in `%LOCALAPPDATA%\IcarusPango\assets_cache` and are not committed | |

## Training only (`sidecar/train`, not shipped)

| Component | Version | Used for | Licence | Ships? | Notes |
|---|---|---|---|---|---|
| PyTorch | 2.11.0+cu128 | train the minimap CenterNet | BSD-3-Clause | no | CUDA 12.8 wheel from the PyTorch index. The default sidecar does not import torch. The diarize extra installs its own torch and is not part of a normal sync. |
| ONNX | 1.23.2 | export the trained network | Apache-2.0 | no | |

YOLOX-tiny was not installed. The PyPI package pins `onnxruntime==1.8.0`, which has no Python 3.12 wheel. RF-DETR was not installed. Its package replaces this torch build with torch 2.15 and pulls Hugging Face, which is the download path the training rule avoids. CenterNet is the detector.

## App (Dart / Flutter)

| Component | Version | Used for | Licence | Ships? | Notes |
|---|---|---|---|---|---|
| media_kit | 1.2.6 | VOD playback | MIT | yes | https://pub.dev/packages/media_kit |
| media_kit_video | 2.0.1 | video widget | MIT | yes | |
| media_kit_libs_video / media_kit_libs_windows_video | 1.0.7 / 1.0.11 | native libs | MIT | yes | The Windows build downloads `mpv-dev-x86_64-20230924-git-652a1dd.7z` from media-kit/libmpv-win32-video-build (MD5-checked by its CMake) and ANGLE from alexmercerind/flutter-windows-ANGLE-OpenGL-ES. libmpv and its FFmpeg are LGPL builds; ship them as separate DLLs (they are) with their licence notices. |
| media_kit_libs_{android,ios,macos,linux} | 1.3.8 / 1.1.4 / 1.1.4 / 1.2.1 | other platforms (unused) | MIT | no (Windows only) | Pulled in by media_kit_libs_video. |
| wakelock_plus (+ platform_interface) | 1.5.2 / 1.7.0 | keeps the screen on during playback (media_kit dependency) | BSD-3-Clause | yes | |
| package_info_plus (+ platform_interface) | 9.0.1 / 3.2.1 | media_kit dependency | BSD-3-Clause | yes | |
| safe_local_storage | 2.0.7 | media_kit dependency | MIT | yes | |
| synchronized | 3.6.1+1 | media_kit dependency | MIT | yes | |
| universal_platform | 1.1.0 | media_kit dependency | MIT | yes | |
| uri_parser | 3.0.2 | media_kit dependency | MIT | yes | |
