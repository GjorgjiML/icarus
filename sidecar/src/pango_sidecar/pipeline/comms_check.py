# Icarus Pango addition — Apache-2.0
"""Hallucination checks on the model's answer for one round, and the match rollup computed from the rounds.

A quote counts when its words appear in order in a line of the round, ignoring case and punctuation. An
item whose quote is empty or found nowhere in the round is dropped and counted. The timestamp and speaker
come from the line the quote was found in, and that time must fall inside the round's audio window.
"""

from __future__ import annotations

import re
from collections import Counter
from statistics import mean
from typing import Any

from .comms_prompt import Line
from .comms_schema import LlmRound

_PUNCT = re.compile(r"[^\w\s']+")
_SPACE = re.compile(r"\s+")
_NOTES = re.compile(r"\((?:after the round ended|talks over[^)]*)[^)]*\)")
MAX_REJECTED = 8

SUB_KEYS = {"clarity": "clarity", "info_timing": "infoTiming", "call_accuracy": "callAccuracy",
            "noise": "noise", "leadership": "leadership"}

PRACTICE = {
    "late_call": "Call what you see the moment you see it, before you peek again or trade.",
    "vague_call": "Every call gets a place and a number: 'two B main, one lit' instead of 'they're here'.",
    "wrong_callout": "Learn this map's callout names and use them exactly, so nobody has to translate.",
    "no_plan": "Say the plan in the buy phase: site, roles and the first utility, in one sentence.",
    "overlapping_talk": "One voice during fights. Wait for a gap, and let the alive player with info talk first.",
    "toxic_or_tilt": "Keep it to information and the next round. Save the review for after the match.",
    "silence_in_key_moment": "Keep talking during the key seconds: what you hear, where the spike is, who is "
                             "pushing.",
    "info_overload": "Short calls during fights. Details can wait until the fight ends.",
    "dead_player_chatter": "When dead, stay quiet unless you have info the alive players can use.",
}
SUB_PRACTICE = {
    "clarity": "Shorter, exact calls: place, number, damage.",
    "infoTiming": "Give information earlier, while it can still change the fight.",
    "callAccuracy": "Match callouts to where enemies really are; check the minimap before calling.",
    "noise": "Cut talk that carries no information during the round.",
    "leadership": "Have one player set the plan each round and change it out loud when it fails.",
}


def normalize(text: str) -> str:
    return _SPACE.sub(" ", _PUNCT.sub(" ", text.lower())).strip()


def clean_quote(quote: str) -> str:
    """The model's quote without the prompt's own notes or the double quotes around the spoken words."""
    return _NOTES.sub("", quote).strip().strip('"').strip()


def locate(quote: str, lines: list[Line], hint: int) -> Line | None:
    """The line holding the quote: the pointed line first, else the nearest line that has it."""
    q = normalize(clean_quote(quote))
    if len(q) < 2:
        return None
    padded = f" {q} "
    if 1 <= hint <= len(lines) and padded in f" {normalize(lines[hint - 1].text)} ":
        return lines[hint - 1]
    found = [line for line in lines if padded in f" {normalize(line.text)} "]
    return min(found, key=lambda line: abs(line.n - hint)) if found else None


def quote_time(line: Line, quote: str) -> int:
    """The first word of the quote when word times exist, else the line start."""
    target = normalize(quote).split()
    words = [normalize(w) for w, _ in line.words]
    if target and words:
        for i in range(len(words) - len(target) + 1):
            if words[i:i + len(target)] == target:
                return line.words[i][1]
        head = target[0]
        for (raw, start), word in zip(line.words, words, strict=True):
            if word == head:
                return start
    return line.start


def empty_drops() -> dict[str, int]:
    return {"noQuote": 0, "quoteNotFound": 0, "outsideRound": 0, "unsupported": 0, "duplicate": 0, "repeated": 0,
            "repointed": 0}


def _items(raw: list, lines: list[Line], window: tuple[int, int], drops: dict[str, int], good: bool,
           rejected: list[dict], allowed: dict[str, set[int]]) -> list[dict]:
    out, seen = [], set()

    def reject(item, reason: str) -> None:
        drops[reason] += 1
        if len(rejected) < MAX_REJECTED:
            rejected.append({"type": item.type, "line": item.line, "quote": item.quote[:160], "reason": reason})

    for item in raw:
        quote = clean_quote(item.quote)
        if not quote:
            reject(item, "noQuote")
            continue
        line = locate(quote, lines, item.line)
        if line is None:
            reject(item, "quoteNotFound")
            continue
        if line.n != item.line:
            drops["repointed"] += 1
        ms = quote_time(line, quote)
        if not window[0] <= ms <= window[1]:
            reject(item, "outsideRound")
            continue
        if item.type in allowed and line.n not in allowed[item.type]:
            reject(item, "unsupported")
            continue
        key = (item.type, line.segment)
        if key in seen:
            reject(item, "duplicate")
            continue
        advice = (item.type, normalize(item.why_good if good else item.better_call))
        if advice[1] and advice in seen:
            reject(item, "repeated")
            continue
        seen.update((key, advice))
        row = {"type": item.type, "segment": line.segment, "line": line.n, "vodMs": ms, "speaker": line.speaker,
               "quote": quote}
        if good:
            row["whyGood"] = item.why_good.strip()
        else:
            row["whyBad"] = item.why_bad.strip()
            row["betterCall"] = item.better_call.strip().strip('"').strip()
        row["confidence"] = round(line.confidence, 3)
        row["source"] = "llm"
        out.append(row)
    return out


def line_confidence(lines: list[Line]) -> float | None:
    """Duration-weighted ASR confidence of the round's lines: the analysis is only as sure as the transcript."""
    weights = [(max(1, line.end - line.start), line.confidence) for line in lines]
    total = sum(w for w, _ in weights)
    return round(sum(w * c for w, c in weights) / total, 3) if total else None


def check_round(raw: LlmRound, lines: list[Line], window: tuple[int, int], with_positions: bool,
                allowed: dict[str, set[int]] | None = None) -> dict[str, Any]:
    """Keeps items whose quote is on a real line inside the round; `allowed` limits issue types the data can
    confirm (talking over, silences) to the lines that show them."""
    drops = empty_drops()
    rejected: list[dict] = []
    issues = _items(raw.issues, lines, window, drops, False, rejected, allowed or {})
    good = _items(raw.good_moments, lines, window, drops, True, rejected, {})
    subs = raw.sub_scores.model_dump()
    if not with_positions:
        subs["call_accuracy"] = None
    return {
        "status": "ok",
        "score": raw.comms_score,
        "subScores": {SUB_KEYS[k]: v for k, v in subs.items()},
        "issues": sorted(issues, key=lambda row: row["vodMs"]),
        "goodMoments": sorted(good, key=lambda row: row["vodMs"]),
        "summary": raw.summary.strip(),
        "takeaway": raw.takeaway.strip(),
        "dropped": drops,
        "rejected": rejected,
        "source": "llm",
        "confidence": line_confidence(lines),
    }


def _avg(values: list[float]) -> float | None:
    return round(mean(values), 1) if values else None


def _group(rows: list[dict]) -> dict[str, Any]:
    return {"rounds": len(rows), "averageScore": _avg([r["score"] for r in rows])}


def match_summary(results: list[dict], rounds: list[dict], segments: list[dict]) -> dict[str, Any]:
    """Average, worst five, issue counts, speakers, win/loss and side splits, and a coach list."""
    by_index = {int(r["index"]): r for r in rounds}
    ok = [r for r in results if r.get("status") == "ok" and r.get("score") is not None]
    issues = [issue for r in ok for issue in r.get("issues") or []]
    counts = Counter(issue["type"] for issue in issues)
    speakers: dict[str | None, dict[str, Any]] = {}
    for seg in segments:
        row = speakers.setdefault(seg.get("speaker"), {"speaker": seg.get("speaker"), "talkSeconds": 0.0,
                                                        "lines": 0, "issues": 0, "goodMoments": 0})
        row["talkSeconds"] += max(0, int(seg["vodEndMs"]) - int(seg["vodStartMs"])) / 1000
        row["lines"] += 1
    for r in ok:
        for key, field in (("issues", "issues"), ("goodMoments", "goodMoments")):
            for item in r.get(key) or []:
                row = speakers.setdefault(item.get("speaker"), {"speaker": item.get("speaker"), "talkSeconds": 0.0,
                                                                 "lines": 0, "issues": 0, "goodMoments": 0})
                row[field] += 1
    for row in speakers.values():
        row["talkSeconds"] = round(row["talkSeconds"], 1)
    won = [r for r in ok if by_index.get(r["round"], {}).get("winner") == "ally"]
    lost = [r for r in ok if by_index.get(r["round"], {}).get("winner") == "enemy"]
    attack = [r for r in ok if by_index.get(r["round"], {}).get("side") == "attack"]
    defense = [r for r in ok if by_index.get(r["round"], {}).get("side") == "defense"]
    return {
        "averageScore": _avg([r["score"] for r in ok]),
        "roundsScored": len(ok),
        "roundsFailed": sum(1 for r in results if r.get("status") == "failed"),
        "worstRounds": [r["round"] for r in sorted(ok, key=lambda r: (r["score"], r["round"]))[:5]],
        "issueCounts": dict(counts.most_common()),
        "speakers": sorted(speakers.values(), key=lambda row: -row["talkSeconds"]),
        "byResult": {"won": _group(won), "lost": _group(lost)},
        "bySide": {"attack": _group(attack), "defense": _group(defense)},
        "coach": coach_list(ok, counts),
    }


def coach_list(ok: list[dict], counts: Counter, size: int = 5, minimum: int = 3) -> list[dict]:
    """The most repeated issue types with a practice line and an example from the lowest-scoring round.
    Topped up from the weakest sub-scores when fewer than `minimum` issue types came up."""
    out = []
    for kind, count in counts.most_common(size):
        example = None
        for r in sorted(ok, key=lambda r: r["score"]):
            hit = next((i for i in r.get("issues") or [] if i["type"] == kind), None)
            if hit:
                example = {"round": r["round"], "quote": hit["quote"], "betterCall": hit.get("betterCall")}
                break
        out.append({"type": kind, "count": count, "practice": PRACTICE[kind], "example": example})
    if len(out) < minimum and ok:
        subs: dict[str, list[int]] = {}
        for r in ok:
            for key, value in (r.get("subScores") or {}).items():
                if value is not None:
                    subs.setdefault(key, []).append(value)
        for key, values in sorted(subs.items(), key=lambda kv: mean(kv[1])):
            if len(out) >= minimum:
                break
            out.append({"type": key, "count": 0, "practice": SUB_PRACTICE[key], "example": None,
                        "averageSubScore": round(mean(values), 1)})
    return out
