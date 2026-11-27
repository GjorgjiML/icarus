# pango-sidecar

Local analysis engine for Icarus Pango. The Flutter app spawns it as a child process and talks
newline-delimited JSON over stdin/stdout (see `../SPEC.md` §6). Nothing here opens a network port
or uploads data.

## Setup (Windows, PowerShell)

```powershell
cd sidecar
uv sync --extra dev                 # core + tests (no GPU deps)
uv sync --extra dev --extra asr --extra gpu   # + faster-whisper, and the minimap detector on CUDA 13
uv sync --extra dev --extra asr --extra gpu --extra diarize   # + speaker labels. The model is a separate download.
uv run pango-sidecar --selftest
uv run pytest
```

Try the protocol by hand:

```powershell
'{"id":"1","method":"ping"}' | uv run pango-sidecar
```

## Layout

- `src/pango_sidecar/protocol.py` – NDJSON framing, request dispatch, progress events
- `src/pango_sidecar/pipeline/` – one module per stage: ingest, hud_layout, rounds, minimap, asr, vocab_correct, fuse, export
- `vocab/valorant.yaml` – VALORANT vocabulary (generated part + hand-kept `slang`)
- `tools/build_vocab.py` – regenerates the generated part from valorant-api.com (dev-time only, needs network)
- `samples/` – local golden VODs (git-ignored), see `samples/README.md`
