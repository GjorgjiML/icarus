"""Entry point: `pango-sidecar` speaks NDJSON on stdin/stdout; `--selftest` checks the install."""

from __future__ import annotations

import argparse
import os
import sys
from typing import TextIO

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


def _private_stdin() -> TextIO:
    """The protocol reads a private duplicate of stdin and fd 0 becomes the null device. On Windows a thread
    blocked reading a pipe blocks every other call on that handle, and native libraries (numpy, CUDA) query the
    standard handles while they load, so a request importing one would hang until the next line arrived."""
    fd = os.dup(sys.stdin.fileno())
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    return open(fd, encoding="utf-8")


def main() -> None:
    from .cli import add_commands

    parser = argparse.ArgumentParser(prog="pango-sidecar", description="Without a command: NDJSON on stdin/stdout.")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--version", action="version", version=__version__)
    add_commands(parser.add_subparsers(dest="command"))
    args = parser.parse_args()
    if args.selftest:
        sys.exit(_selftest())
    if args.command:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.exit(args.run(args))
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(serve(_private_stdin(), sys.stdout))


if __name__ == "__main__":
    main()
