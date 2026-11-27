# Icarus Pango addition — Apache-2.0
"""Score the comms model on short synthetic rounds with one planted problem each.

`pango-sidecar eval comms` loads the chosen model, scores every case `--repeats` times and prints
precision and recall per issue type plus the score spread. A quote that is not in the round is
dropped before it can count, so a hit is a real line.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from .pipeline import comms
from .pipeline import comms_check as C
from .pipeline import comms_prompt as P
from .pipeline import vocab as V

# Each case is one round. `expect` lists the planted issues. Anything else the model keeps is a false positive.
CASES: list[dict[str, Any]] = [
    {
        "name": "vague",
        "expect": [{"type": "vague_call", "quote": "they're here"}],
        "lines": [(40000, 42000, "A", "they're here")],
    },
    {
        "name": "late",
        "expect": [{"type": "late_call", "quote": "he was on A"}],
        "lines": [(40000, 42000, "A", "contact A"), (62000, 64000, "A", "he was on A")],
    },
    {
        "name": "wrong-callout",
        "expect": [{"type": "wrong_callout", "quote": "Hookah"}],
        "lines": [(40000, 43000, "A", "two Hookah")],
    },
    {
        "name": "no-plan",
        "expect": [{"type": "no_plan", "quote": "yeah"}],
        "lines": [(5000, 6000, "A", "yeah"), (8000, 9000, "B", "ok")],
    },
    {
        "name": "overlap",
        "expect": [{"type": "overlapping_talk", "quote": "two A Long"}],
        "lines": [(50000, 53000, "A", "two A Long"), (51000, 54000, "B", "no go B")],
    },
    {
        "name": "toxic",
        "expect": [{"type": "toxic_or_tilt", "quote": "you're so bad, uninstall"}],
        "lines": [(45000, 48000, "A", "you're so bad, uninstall")],
    },
    {
        "name": "silence",
        "expect": [{"type": "silence_in_key_moment", "quote": "one A"}],
        "lines": [(32000, 34000, "A", "pushing A"), (70000, 72000, "B", "one A")],
    },
    {
        "name": "overload",
        "expect": [{"type": "info_overload", "quote": "and then"}],
        "lines": [(45000, 62000, "A", "and then I think we should maybe go A or B or C and also watch mid and also save the ult and also flash and also smoke and tell me if you see anyone")],
    },
    {
        "name": "dead-talk",
        "expect": [{"type": "dead_player_chatter", "quote": "I'm dead"}],
        "lines": [(50000, 54000, "A", "two mid, one lit"), (51000, 56000, "B", "I'm dead, what are you eating")],
    },
    {
        "name": "clean",
        "expect": [],
        "lines": [
            (5000, 8000, "A", "default mid, Jett flashes, we trade"),
            (40000, 43000, "B", "two A Long, one lit for 80"),
        ],
    },
]


def _segments(lines: list[tuple]) -> list[dict]:
    return [
        {"id": f"s{n}", "round": 0, "vodStartMs": start, "vodEndMs": end, "speaker": f"Speaker {who}",
         "text": text, "confidence": 0.9}
        for n, (start, end, who, text) in enumerate(lines, start=1)
    ]


def _round() -> dict:
    return {"index": 0, "number": 1, "half": 1, "side": "attack",
            "scoreBefore": {"ally": 0, "enemy": 0}, "winner": "enemy",
            "vodStartMs": 0, "vodBuyEndMs": 30000, "vodEndMs": 90000}


def grade_case(worker: comms.Worker, case: dict, system: str) -> dict[str, Any]:
    """One synthetic round. The worker is the real model or a fake with the same ask()."""
    lines = P.lines_for(_segments(case["lines"]))
    result = comms.score_round(worker, system, P.facts_for(_round()), lines, None, (0, 95000))
    return {"name": case["name"], "expect": case["expect"], "result": result}


def _hit(issue: dict, expected: dict) -> bool:
    if issue.get("type") != expected["type"]:
        return False
    quote = expected.get("quote")
    if not quote:
        return True
    return C.normalize(quote) in C.normalize(issue.get("quote") or "")


def tally(graded: list[dict]) -> dict[str, Any]:
    """Precision and recall per planted type, pooled over every graded case."""
    expected = Counter()
    matched = Counter()
    predicted = Counter()
    extras = Counter()
    scores: dict[str, list[int]] = {}
    for row in graded:
        name = row["name"]
        if row["result"].get("score") is not None:
            scores.setdefault(name, []).append(row["result"]["score"])
        got = list(row["result"].get("issues") or [])
        used = set()
        for want in row["expect"]:
            expected[want["type"]] += 1
            hit = next((i for i, issue in enumerate(got) if i not in used and _hit(issue, want)), None)
            if hit is not None:
                used.add(hit)
                matched[want["type"]] += 1
        for i, issue in enumerate(got):
            predicted[issue["type"]] += 1
            if i not in used:
                extras[issue["type"]] += 1
    types = sorted(set(expected) | set(predicted))
    per_type = {}
    for kind in types:
        tp = matched[kind]
        fp = extras[kind]
        fn = expected[kind] - tp
        per_type[kind] = {
            "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "recall": round(tp / (tp + fn), 3) if tp + fn else None,
            "tp": tp, "fp": fp, "fn": fn,
        }
    tp, fp, fn = sum(matched.values()), sum(extras.values()), sum(expected.values()) - sum(matched.values())
    spread = {name: max(vals) - min(vals) for name, vals in scores.items() if vals}
    return {
        "cases": len({row["name"] for row in graded}),
        "runs": max((len(vals) for vals in scores.values()), default=0),
        "precision": round(tp / (tp + fp), 3) if tp + fp else None,
        "recall": round(tp / (tp + fn), 3) if tp + fn else None,
        "perType": per_type,
        "scoreSpread": spread,
        "maxSpread": max(spread.values()) if spread else 0,
    }


def main(args: Any) -> int:
    from . import settings
    from .assets import manager as M

    family = args.family or settings.load()["llmFamily"]
    mgr = M.shared()
    candidates = [(a, mgr.path(a)) for a in mgr.assets if a.kind == "llm" and a.family == family and mgr.installed(a)]
    if not candidates or not comms.engine_ready():
        print(json.dumps({"error": f"no installed {family} model, or llama-cpp-python is missing"}))
        return 1
    plans = comms.plan_runtimes(candidates, comms._free_mb())
    system = P.system_prompt(V.load(), "haven", {"Blue": ["Jett"], "Red": ["Omen"]})
    graded: list[dict] = []
    with comms.Worker(plans[0], None) as worker:
        ready = worker.start()
        for _ in range(max(1, args.repeats)):
            for case in CASES:
                graded.append(grade_case(worker, case, system))
        peak = worker.peak_mb
    summary = tally(graded)
    summary["model"] = plans[0].describe()
    summary["loadSeconds"] = ready.get("seconds")
    summary["peakVramMb"] = peak
    summary["runsDetail"] = [
        {"name": row["name"], "score": row["result"].get("score"),
         "issues": [i["type"] for i in row["result"].get("issues") or []],
         "dropped": row["result"].get("dropped")}
        for row in graded
    ]
    text = json.dumps(summary, indent=1)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0
