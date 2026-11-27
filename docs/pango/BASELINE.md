# Baselines

## Before Pango M2

Recorded on 2026-11-27 on the reference PC, on branch `pango/m2-minimap-snapshots` cut from `9efe156c` (end of M1),
with only the Step 0 video-format change applied. These are the numbers M2 must not regress.

| Check | Result |
|---|---|
| `fvm flutter test` (all) | 5029 passed, 33 skipped, 0 failed, 6.0 min (M1 ended at 5028; +1 is the new container test) |
| `fvm flutter test test/pango` | 45 passed |
| `fvm flutter analyze lib/pango test/pango` | no issues |
| `uv run pytest` (sidecar) | 134 passed before Step 0; 146 with the 12 container tests |
| `uv run ruff check .` | clean |
| `uv run pango-sidecar --selftest` | ok (ffmpeg/ffprobe found; WhisperX and Demucs optional, not installed) |
| GPU | RTX 3070 8 GB, driver 591.86 (`nvidia-smi`) |
| ffmpeg | LGPL build without libx264; mpeg4, flv, libvpx-vp9, libaom/SVT-AV1 software encoders and NVENC, Media Foundation and QSV hardware encoders |

Nothing was missing for M2 Step 0. Training dependencies (PyTorch CUDA 12) are installed by `sidecar/train/` in M2a.

# Baseline before Pango M1

Recorded on 2026-11-26 on the reference PC, on branch `pango/main` at the M0 commit (`a2e6d656`), before any M1 code.
These are the numbers M1 must not regress.

## Toolchain

| Tool | Version |
|---|---|
| Windows | 11 (10.0.26200) |
| FVM | 4.3.2 |
| Flutter (via FVM, `.fvmrc`) | 3.44.4 stable, Dart 3.12.2 |
| Rust | 1.99.1 (from `native/replay/rust-toolchain.toml`) |
| Visual Studio | 2022 Build Tools (C++) |
| uv | 0.13.7 |
| Python (sidecar venv) | 3.12.10 |
| ffmpeg / ffprobe | n8.1.3 LGPL (BtbN build via winget) |
| GPU | RTX 3070 8 GB, driver 591.86 |

Installed for this baseline (none were on the machine): Dart SDK (`winget install --id Google.DartSDK -e`), FVM
(`dart pub global activate fvm`, Pub cache `bin` added to the user PATH), Flutter 3.44.4 (`fvm install`), ffmpeg
(`winget install --id BtbN.FFmpeg.LGPL.8.1 -e`) and the NuGet CLI (`winget install --id Microsoft.NuGet -e`), which
`flutter_inappwebview_windows` needs for the Windows build.

## Flutter

- `fvm flutter test`: **4984 passed, 33 skipped, 0 failed** across 421 test files, in about 15 minutes.
- `fvm flutter build windows --debug`: builds `build\windows\x64\runner\Debug\icarus.exe`.
- Running it with `--hive-store-dir=%LOCALAPPDATA%\IcarusPango\dev-hive`: the app opens signed out (Icarus 5.2.1) on
  the library with its "what's new" dialog, and writes its Hive store into the isolated folder.

## Sidecar

- `uv sync --extra dev --extra asr`: resolves after the `[tool.uv] environments` fix in `pyproject.toml` (Demucs pins
  `numpy<2` on Intel macOS, which conflicts with `numpy>=2`; Intel macOS is left out of resolution).
- `uv run pytest`: 3 passed.
- `uv run pango-sidecar --selftest`: imports pass and faster-whisper loads, but the ffmpeg check failed (ffmpeg wasn't
  installed yet) while the process still exited 0. M1 makes it exit non-zero in that case.
- `ping` over NDJSON answers.
- CTranslate2 sees one CUDA device.
