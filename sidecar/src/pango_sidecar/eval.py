# Icarus Pango addition — Apache-2.0
"""Measure the SPEC section 8 metrics on the golden set.

  uv run python -m pango_sidecar.eval rounds --set samples/
  uv run python -m pango_sidecar.eval asr --set samples/

Each match folder holds `match.json` ({"vod": path, "map": "haven", "startingSide"?: ...}) and hand-corrected truth:

  truth/rounds.json      {"rounds": [{"number": 1, "vodStartMs": .., "vodEndMs": .., "vodBuyEndMs"?: .., "winner"?: ..}]}
  truth/transcript.json  {"rounds": [{"number": 1, "text": "what was said in the round, corrected by ear"}]}

The detector runs through the normal analyze pipeline, so its cache makes reruns fast. ASR is scored per round on
the whole round's text, so segmentation differences don't count as errors.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rapidfuzz.distance import Levenshtein

from .pipeline import vocab as V
from .pipeline.vocab_correct import ONES, TENS, squash
from .protocol import Channel, Context

FILLERS = {"uh", "um", "uhm", "hmm", "mm", "mmhmm", "mhm", "ah", "oh", "eh", "er"}
TOLERANCE_MS = 1000


# ---------------------------------------------------------------- rounds


@dataclass
class RoundScores:
    truth: int
    detected: int
    found: int  # truth rounds that a detected round overlaps by more than half
    number_correct: int  # detected rounds whose number matches the truth round they overlap most
    winner_correct: int
    winner_known: int
    start_errors: list[int]
    end_errors: list[int]
    buy_end_errors: list[int]

    def summary(self) -> dict[str, Any]:
        bounds = self.start_errors + self.end_errors
        return {
            "truthRounds": self.truth, "detectedRounds": self.detected,
            "detectionRate": _share(self.found, self.truth),
            "numberAccuracy": _share(self.number_correct, self.detected),
            "winnerAccuracy": _share(self.winner_correct, self.winner_known),
            "boundariesWithin1s": _share(sum(1 for e in bounds if e <= TOLERANCE_MS), len(bounds)),
            "startErrorMs": _stats(self.start_errors), "endErrorMs": _stats(self.end_errors),
            "buyEndErrorMs": _stats(self.buy_end_errors),
        }


def _share(a: int, b: int) -> float | None:
    return round(a / b, 4) if b else None


def _stats(errors: list[int]) -> dict[str, float] | None:
    if not errors:
        return None
    return {"median": statistics.median(errors), "max": max(errors), "n": len(errors)}


def _overlap(a: dict, b: dict) -> int:
    return max(0, min(a["vodEndMs"], b["vodEndMs"]) - max(a["vodStartMs"], b["vodStartMs"]))


def score_rounds(detected: list[dict], truth: list[dict]) -> RoundScores:
    s = RoundScores(len(truth), len(detected), 0, 0, 0, 0, [], [], [])
    for t in truth:
        best = max(detected, key=lambda d: _overlap(d, t), default=None)
        if best is not None and _overlap(best, t) > (t["vodEndMs"] - t["vodStartMs"]) / 2:
            s.found += 1
    for d in detected:
        t = max(truth, key=lambda x: _overlap(d, x), default=None)
        if t is None or _overlap(d, t) == 0:
            continue
        if t["number"] == d["number"]:
            s.number_correct += 1
        s.start_errors.append(abs(d["vodStartMs"] - t["vodStartMs"]))
        s.end_errors.append(abs(d["vodEndMs"] - t["vodEndMs"]))
        if t.get("vodBuyEndMs") is not None and d.get("vodBuyEndMs") is not None:
            s.buy_end_errors.append(abs(d["vodBuyEndMs"] - t["vodBuyEndMs"]))
        if t.get("winner") is not None:
            s.winner_known += 1
            s.winner_correct += d.get("winner") == t["winner"]
    return s


# ---------------------------------------------------------------- asr


def normalize(text: str) -> list[str]:
    """Lowercase words without punctuation or fillers, numbers as digits ("two" -> "2", "KAY/O" -> "kayo")."""
    words = []
    for raw in re.findall(r"[A-Za-z0-9]+(?:['/.][A-Za-z0-9]+)*", text):
        w = squash(raw) if "/" in raw or "." in raw else raw.lower()
        w = w.replace("'", "")
        if w in FILLERS or not w:
            continue
        words.append(str(ONES[w]) if w in ONES else str(TENS[w]) if w in TENS else w)
    return words


def wer(hyp: str, ref: str) -> tuple[int, int]:
    """(edits, reference words)."""
    r = normalize(ref)
    return Levenshtein.distance(normalize(hyp), r), len(r)


def term_list(vocab: V.Vocab, map_name: str) -> list[list[str]]:
    callouts = vocab.callouts(map_name)
    terms = {*callouts, *V.area_words(callouts), *vocab.agents, *vocab.weapons}
    terms |= {a for abilities in vocab.agents.values() for a in abilities}
    terms |= {a for aliases in vocab.aliases.values() for a in aliases}
    toks = {tuple(normalize(t)) for t in terms}
    return sorted((list(t) for t in toks if t), key=len, reverse=True)


def count_terms(text: str, terms: list[list[str]]) -> dict[str, int]:
    """Occurrences of each term, longest first and without overlaps ("C Long" isn't also "Long")."""
    words = normalize(text)
    used = [False] * len(words)
    counts: dict[str, int] = {}
    for t in terms:
        n = len(t)
        for i in range(len(words) - n + 1):
            if words[i:i + n] == t and not any(used[i:i + n]):
                used[i:i + n] = [True] * n
                key = " ".join(t)
                counts[key] = counts.get(key, 0) + 1
    return counts


@dataclass
class AsrScores:
    edits: int = 0
    raw_edits: int = 0
    ref_words: int = 0
    terms_truth: int = 0
    terms_hit: int = 0
    terms_hit_raw: int = 0
    corrections: int = 0
    false_corrections: int = 0
    hyp_words: int = 0

    def summary(self) -> dict[str, Any]:
        return {
            "referenceWords": self.ref_words,
            "wer": _share(self.edits, self.ref_words), "werBeforeCorrection": _share(self.raw_edits, self.ref_words),
            "termRecall": _share(self.terms_hit, self.terms_truth),
            "termRecallBeforeCorrection": _share(self.terms_hit_raw, self.terms_truth), "terms": self.terms_truth,
            "corrections": self.corrections,
            "falseCorrectionsPerToken": _share(self.false_corrections, self.hyp_words),
        }


def _hits(hyp: dict[str, int], ref: dict[str, int]) -> int:
    return sum(min(hyp.get(k, 0), v) for k, v in ref.items())


def score_asr(segments: list[dict], rounds: list[dict], truth: list[dict], terms: list[list[str]],
              into: AsrScores | None = None) -> AsrScores:
    s = into or AsrScores()
    by_number = {r["number"]: r["index"] for r in rounds}
    for t in truth:
        idx = by_number.get(t["number"])
        segs = [x for x in segments if x.get("round") == idx] if idx is not None else []
        hyp = " ".join(x["text"] for x in segs)
        raw = " ".join(x["rawText"] for x in segs)
        e, n = wer(hyp, t["text"])
        s.edits += e
        s.ref_words += n
        s.raw_edits += wer(raw, t["text"])[0]
        ref_terms = count_terms(t["text"], terms)
        s.terms_truth += sum(ref_terms.values())
        s.terms_hit += _hits(count_terms(hyp, terms), ref_terms)
        s.terms_hit_raw += _hits(count_terms(raw, terms), ref_terms)
        truth_words = set(normalize(t["text"]))
        s.hyp_words += len(normalize(hyp))
        for x in segs:
            for c in x.get("corrections", []):
                s.corrections += 1
                if not set(normalize(c["to"])) <= truth_words:
                    s.false_corrections += 1
    return s


# ---------------------------------------------------------------- cli


def _analysis(match_dir: Path, stages: list[str], preset: str) -> dict:
    from .pipeline import run

    match = json.loads((match_dir / "match.json").read_text(encoding="utf-8-sig"))
    ctx = Context("eval", Channel(io.StringIO()))
    result = run.analyze({"vodPath": match["vod"], "map": match["map"], "startingSide": match.get("startingSide"),
                          "options": {"stages": stages, "asrPreset": preset}}, ctx)
    return json.loads(Path(result["path"]).read_text(encoding="utf-8"))


def _matches(root: Path, truth_file: str) -> list[Path]:
    return sorted(d for d in root.iterdir() if (d / "match.json").is_file() and (d / "truth" / truth_file).is_file())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pango_sidecar.eval")
    ap.add_argument("kind", choices=["rounds", "asr"])
    ap.add_argument("--set", default="samples", type=Path)
    ap.add_argument("--preset", default="accurate")
    args = ap.parse_args(argv)
    report: dict[str, Any] = {}
    if args.kind == "rounds":
        for d in _matches(args.set, "rounds.json"):
            truth = json.loads((d / "truth" / "rounds.json").read_text(encoding="utf-8-sig"))["rounds"]
            report[d.name] = score_rounds(_analysis(d, ["rounds"], args.preset)["rounds"], truth).summary()
    else:
        total = AsrScores()
        for d in _matches(args.set, "transcript.json"):
            match = json.loads((d / "match.json").read_text(encoding="utf-8-sig"))
            truth = json.loads((d / "truth" / "transcript.json").read_text(encoding="utf-8-sig"))["rounds"]
            a = _analysis(d, ["rounds", "asr"], args.preset)
            segs = (a.get("transcript") or {}).get("segments", [])
            terms = term_list(V.load(), match["map"])
            report[d.name] = score_asr(segs, a["rounds"], truth, terms).summary()
            score_asr(segs, a["rounds"], truth, terms, total)
        if report:
            report["all"] = total.summary()
    if not report:
        truth_file = "rounds.json" if args.kind == "rounds" else "transcript.json"
        print(f"no matches with truth/{truth_file} under {args.set}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
