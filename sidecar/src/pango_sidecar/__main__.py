"""Entry point: `pango-sidecar` speaks NDJSON on stdin/stdout; `--selftest` checks the install."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .protocol import serve


def _selftest() -> int:
    import importlib

    ok = True
    for mod in ("numpy", "cv2", "pydantic", "yaml", "rapidfuzz"):
        try:
            importlib.import_module(mod)
            print(f"ok   {mod}", file=sys.stderr)
        except Exception as exc:  # noqa: BLE001
            ok = False
            print(f"FAIL {mod}: {exc}", file=sys.stderr)
    for mod in ("faster_whisper", "whisperx", "demucs"):
        try:
            importlib.import_module(mod)
            print(f"ok   {mod} (optional)", file=sys.stderr)
        except Exception:  # noqa: BLE001
            print(f"--   {mod} (optional, not installed)", file=sys.stderr)
    from .pipeline import ingest

    has_ffmpeg = ingest.ffmpeg_available()
    print(f"{'ok  ' if has_ffmpeg else 'FAIL'} ffmpeg/ffprobe ({ingest.ffmpeg_bin('ffmpeg')})", file=sys.stderr)
    return 0 if ok and has_ffmpeg else 1


def main() -> None:
    parser = argparse.ArgumentParser(prog="pango-sidecar")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args()
    if args.selftest:
        sys.exit(_selftest())
    sys.exit(serve(sys.stdin, sys.stdout))


if __name__ == "__main__":
    main()
