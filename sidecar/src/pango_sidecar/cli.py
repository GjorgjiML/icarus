# Icarus Pango addition — Apache-2.0
"""Command-line tools beside the NDJSON server: `assets`, `probe`, `analyze-comms`, `eval comms`.

Results go to stdout as JSON or a table; progress goes to stderr.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _gb(n: float) -> str:
    return f"{n / 1024**3:.2f} GiB"


class ConsoleContext:
    """A request context for the terminal: progress to stderr, never cancelled."""

    cancelled = False

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def check_cancelled(self) -> None:
        return None

    def progress(self, stage: str, pct: float, message: str = "") -> None:
        print(f"  [{stage} {pct:4.0%}] {message}", file=sys.stderr, flush=True)

    def emit(self, event: str, **payload: Any) -> None:
        self.events.append({"event": event, **payload})
        if event == "comms":
            r = payload["round"]
            score = r.get("score")
            print(f"  round {r['round'] + 1}: {r['status']} {'' if score is None else score} "
                  f"issues {len(r.get('issues') or [])} good {len(r.get('goodMoments') or [])}",
                  file=sys.stderr, flush=True)


def _table(status: dict[str, Any]) -> str:
    hw = status["hardware"]
    gpu = hw["gpu"]
    lines = [
        (f"GPU: {gpu['name']} (graphics chip), tier {hw['tier']}" if hw.get("backend") == "vulkan"
         else f"GPU: {gpu['name']} {gpu['total_mb']} MiB ({gpu['free_mb']} free), tier {hw['tier']}") if gpu
        else f"GPU: none found, tier {hw['tier']}",
        f"Storage: {hw['storage']} ({_gb(hw['freeDiskBytes'])} free), Pango uses {_gb(status['storageBytes'])}",
        "",
        f"{'id':26} {'state':12} {'size':>9} {'done':>9}  rec",
    ]
    for a in status["assets"]:
        done = f"{a['filesDone']}/{a['filesTotal']} f" if a["kind"] == "game-assets" else _gb(a["doneBytes"])
        lines.append(f"{a['id']:26} {a['state']:12} {_gb(a['bytes']):>9} {done:>9}  {'yes' if a['recommended'] else ''}")
        if a["error"]:
            lines.append(f"{'':26} {a['error']['userMessage']}")
    return "\n".join(lines)


def _assets(args: argparse.Namespace) -> int:
    from .assets import manager

    m = manager.shared()
    if args.action == "status":
        status = m.status()
        print(json.dumps(status, indent=1) if args.json else _table(status))
        return 0
    if args.action == "verify":
        results = m.verify(args.ids or None)
        print(json.dumps(results, indent=1))
        return 0 if all(r["ok"] for r in results) else 1
    queued = m.download(args.ids or None)
    print(f"queued: {', '.join(queued) or 'nothing (all present)'}", file=sys.stderr)

    def tick() -> None:
        for a in m.status()["assets"]:
            if a["state"] in ("downloading", "waiting"):
                speed = f"{a['speed'] / 1024**2:.1f} MB/s" if a["speed"] else ""
                print(f"  {a['id']}: {a['state']} {_gb(a['doneBytes'])} / {_gb(a['bytes'])} {speed}", file=sys.stderr)

    m.wait_idle(poll_s=2.0, on_tick=tick)
    status = m.status()
    print(_table(status))
    return 1 if any(a["state"] == "failed" for a in status["assets"] if a["id"] in queued) else 0


def _probe(args: argparse.Namespace) -> int:
    from .pipeline import ingest, proxy
    from .protocol import SidecarError

    try:
        info = ingest.probe(args.path)
    except SidecarError as exc:
        print(json.dumps({"code": exc.code, "message": str(exc), "userMessage": exc.user_message}, indent=1))
        return 1
    print(json.dumps({**info, "proxyReason": proxy.recommended(info)}, indent=1))
    return 0


def _analysis_dir(target: str) -> Path:
    from .pipeline import ingest

    path = Path(target)
    if path.is_dir():
        return path
    return ingest.cache_dir(ingest.probe(str(path))["id"])


def _analyze_comms(args: argparse.Namespace) -> int:
    from . import settings
    from .pipeline import comms
    from .protocol import SidecarError

    if args.family:
        settings.save({"llmFamily": args.family})
    try:
        result = comms.update(_analysis_dir(args.target), ConsoleContext())
    except SidecarError as exc:
        print(json.dumps({"code": exc.code, "message": str(exc), "userMessage": exc.user_message}, indent=1))
        return 1
    print(json.dumps(result, indent=1))
    return 0 if result["status"] in ("ok", "partial") else 1


def _eval(args: argparse.Namespace) -> int:
    from . import eval_comms

    return eval_comms.main(args)


def add_commands(sub: argparse._SubParsersAction) -> None:
    comms = sub.add_parser("analyze-comms", help="score each round's comms with the local model")
    comms.add_argument("target", help="a video file or its analysis folder")
    comms.add_argument("--family", choices=("qwen", "llama"), help="save this model family in settings first")
    comms.set_defaults(run=_analyze_comms)
    ev = sub.add_parser("eval", help="measure a pipeline stage")
    ev.add_argument("stage", choices=("comms",))
    ev.add_argument("--repeats", type=int, default=3)
    ev.add_argument("--family", choices=("qwen", "llama"), default=None)
    ev.add_argument("--out", help="write the full result JSON here")
    ev.set_defaults(run=_eval)
    assets = sub.add_parser("assets", help="list, download or check the models and tools Pango downloads")
    assets.add_argument("action", choices=("status", "download", "verify"))
    assets.add_argument("ids", nargs="*", help="asset ids from assets/manifest.json; default: recommended")
    assets.add_argument("--json", action="store_true")
    assets.set_defaults(run=_assets)
    probe = sub.add_parser("probe", help="what Pango sees in a video file")
    probe.add_argument("path")
    probe.set_defaults(run=_probe)
