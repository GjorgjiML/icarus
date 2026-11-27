# Icarus Pango addition — Apache-2.0
"""The comms model's prompt for one round: facts, numbered transcript lines, positions as callouts.

Times are on the round clock: 0:00 is the barrier drop, negative is the buy phase. Silent stretches and
talk-over marks are measured from the timestamps here, so the model reads them instead of guessing.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

from .vocab import Vocab

ASSUMED_BUY_MS = 30000
SILENCE_MS = 15000
OVERLAP_MS = 300
POSITION_STEP_MS = 2500
POSITION_TOKENS = 700
SNAP_TOLERANCE_MS = 1250

EXAMPLE = json.dumps({
    "summary": "Speaker 2 gave a clean count, but Speaker 1 was vague and then flamed a teammate.",
    "issues": [
        {"type": "vague_call", "line": 4, "quote": "they're there", "why_bad": "No place, number or agent.",
         "better_call": "two B Site"},
        {"type": "toxic_or_tilt", "line": 7, "quote": "you're so bad, uninstall",
         "why_bad": "Flaming a teammate mid round tilts the team.", "better_call": "nt, play off me next fight"},
    ],
    "good_moments": [
        {"type": "clear_info", "line": 5, "quote": "two B Site, one lit for 80",
         "why_good": "Number, place and damage in one short call."},
    ],
    "sub_scores": {"clarity": 60, "info_timing": 70, "noise": 55, "leadership": 40},
    "comms_score": 55,
    "takeaway": "Give a place and a number with every enemy call, and keep it calm after a lost fight.",
})


@dataclass(frozen=True)
class Line:
    n: int
    segment: str
    start: int
    end: int
    speaker: str | None
    text: str
    confidence: float
    words: tuple[tuple[str, int], ...] = ()


@dataclass(frozen=True)
class RoundFacts:
    index: int
    number: int
    half: int | None
    side: str | None
    ally: int | None
    enemy: int | None
    winner: str | None
    end_reason: str | None
    barrier_ms: int
    end_ms: int
    plant_ms: int | None = None
    plant_site: str | None = None
    notes: list[str] = field(default_factory=list)


def estimate_tokens(text: str) -> int:
    """About 3.2 characters a token for comms text with timestamps; a budget, not a count."""
    return math.ceil(len(text) / 3.2)


def clock(ms: int) -> str:
    sign = "-" if ms < 0 else ""
    s = abs(ms) / 1000
    return f"{sign}{int(s // 60)}:{int(s % 60):02d}"


def facts_for(rnd: dict) -> RoundFacts:
    score = rnd.get("scoreBefore") or {}
    plant = rnd.get("plant") or {}
    return RoundFacts(
        index=int(rnd["index"]),
        number=int(rnd.get("number", int(rnd["index"]) + 1)),
        half=rnd.get("half"),
        side=rnd.get("side"),
        ally=score.get("ally"),
        enemy=score.get("enemy"),
        winner=rnd.get("winner"),
        end_reason=rnd.get("endReason"),
        barrier_ms=int(rnd.get("vodBuyEndMs") or int(rnd["vodStartMs"]) + ASSUMED_BUY_MS),
        end_ms=int(rnd["vodEndMs"]),
        plant_ms=plant.get("vodMs"),
        plant_site=plant.get("site"),
    )


def lines_for(segments: list[dict]) -> list[Line]:
    rows = sorted(segments, key=lambda s: (int(s["vodStartMs"]), str(s.get("id"))))
    out = []
    for n, seg in enumerate(rows, start=1):
        words = tuple((str(w.get("w", "")), int(w.get("s", seg["vodStartMs"]))) for w in seg.get("words") or [])
        out.append(Line(
            n=n, segment=str(seg.get("id")), start=int(seg["vodStartMs"]), end=int(seg["vodEndMs"]),
            speaker=seg.get("speaker"), text=str(seg.get("text") or "").strip(),
            confidence=float(seg.get("confidence", 0.0)), words=words,
        ))
    return out


def silences(lines: list[Line], facts: RoundFacts, min_ms: int = SILENCE_MS) -> list[tuple[int, int]]:
    """Stretches after the barrier with no line at all, at least `min_ms` long, as round-clock ms."""
    marks = [(line.start, line.end) for line in lines if line.end > facts.barrier_ms]
    cursor = facts.barrier_ms
    out = []
    for start, end in marks:
        if start - cursor >= min_ms:
            out.append((cursor - facts.barrier_ms, start - facts.barrier_ms))
        cursor = max(cursor, end)
    if facts.end_ms - cursor >= min_ms:
        out.append((cursor - facts.barrier_ms, facts.end_ms - facts.barrier_ms))
    return out


def overlaps(lines: list[Line], min_ms: int = OVERLAP_MS) -> dict[int, list[int]]:
    """Line number -> numbers of other speakers' lines it overlaps. Needs speaker labels."""
    out: dict[int, list[int]] = {}
    for i, a in enumerate(lines):
        for b in lines[i + 1:]:
            if b.start >= a.end:
                break
            if not a.speaker or not b.speaker or a.speaker == b.speaker:
                continue
            if min(a.end, b.end) - max(a.start, b.start) >= min_ms:
                out.setdefault(a.n, []).append(b.n)
                out.setdefault(b.n, []).append(a.n)
    return out


def checkable_lines(lines: list[Line], facts: RoundFacts) -> dict[str, set[int]]:
    """Issue types the data can confirm, with the lines they may point at."""
    near_silence: set[int] = set()
    for start, end in silences(lines, facts):
        before = [line.n for line in lines if line.end - facts.barrier_ms <= start]
        after = [line.n for line in lines if line.start - facts.barrier_ms >= end]
        near_silence.update(before[-1:] + after[:1])
    return {"overlapping_talk": set(overlaps(lines)), "silence_in_key_moment": near_silence}


def nearest_callout(x: float, y: float, callouts: list[dict]) -> str | None:
    best, best_d = None, math.inf
    for c in callouts:
        d = (c["x"] - x) ** 2 + (c["y"] - y) ** 2
        if d < best_d:
            best, best_d = c["name"], d
    return best


def _sample_at(rows: list[tuple[int, float, float]], t: int) -> tuple[float, float] | None:
    lo, hi = 0, len(rows)
    while lo < hi:
        mid = (lo + hi) // 2
        if rows[mid][0] < t:
            lo = mid + 1
        else:
            hi = mid
    best = None
    for k in (lo - 1, lo):
        near = 0 <= k < len(rows) and abs(rows[k][0] - t) <= SNAP_TOLERANCE_MS
        if near and (best is None or abs(rows[k][0] - t) < abs(best[0] - t)):
            best = rows[k]
    return (best[1], best[2]) if best else None


def positions(players: list[dict], samples: dict[str, list[tuple[int, float, float]]], callouts: list[dict],
              facts: RoundFacts, budget: int = POSITION_TOKENS) -> list[str]:
    """One line per 2.5 s step where someone's nearest callout changed. Enemies go first when over budget."""
    if not callouts or not players:
        return []
    for keep_enemies, step in ((True, POSITION_STEP_MS), (False, POSITION_STEP_MS), (False, 2 * POSITION_STEP_MS),
                               (False, 4 * POSITION_STEP_MS)):
        rows = _position_rows(players, samples, callouts, facts, keep_enemies, step)
        if estimate_tokens("\n".join(rows)) <= budget:
            return rows
    return rows[: max(1, len(rows) * budget // max(1, estimate_tokens("\n".join(rows))))]


def _position_rows(players, samples, callouts, facts, keep_enemies: bool, step: int) -> list[str]:
    last: dict[str, str | None] = {}
    rows = []
    t = facts.barrier_ms
    while t <= facts.end_ms:
        us, them = [], []
        for p in players:
            ally = p.get("team") == "Blue"
            if not ally and not keep_enemies:
                continue
            spot = _sample_at(samples.get(p["subject"], []), t)
            place = nearest_callout(*spot, callouts) if spot else None
            if place is None or last.get(p["subject"]) == place:
                continue
            last[p["subject"]] = place
            (us if ally else them).append(f"{p.get('name') or 'unknown'} {place}")
        if us or them:
            parts = []
            if us:
                parts.append("us: " + ", ".join(us))
            if them:
                parts.append("enemies seen: " + ", ".join(them))
            rows.append(f"{clock(t - facts.barrier_ms)} " + "; ".join(parts))
        t += step
    return rows


def system_prompt(vocab: Vocab, map_name: str, lobby: dict[str, list[str]]) -> str:
    display = vocab.map_name(map_name) or map_name.title()
    callouts = ", ".join(vocab.callouts(map_name)) or "unknown"
    ours = ", ".join(lobby.get("Blue") or []) or "unknown"
    theirs = ", ".join(lobby.get("Red") or []) or "unknown"
    slang = ", ".join(vocab.slang)
    return f"""You are a VALORANT coach grading one round of a team's voice comms.
You get the round facts and the transcript lines. Each line has a number, the time on the round clock \
(0:00 is the barrier drop, negative times are the buy phase), notes in brackets, the speaker when known, and \
the spoken words in double quotes. The transcript comes from speech recognition and can contain mistakes.

Rules:
- Use only what the lines and facts say. Do not invent calls, players or events.
- Every issue and good moment points at one line by its number. Its quote is a few words copied exactly from \
inside that line's double quotes, never the notes.
- Only flag real problems. A round with clean comms can have no issues. Flag each problem once, on the line \
where it is clearest.
- Every score, comms_score and each sub-score, is a whole number from 0 to 100, higher is better: 50 is \
mediocre, 80 is good, 95 is excellent. Most rounds land between 40 and 85. Go below 30 only when comms broke \
down for the whole round.
- why_bad says what went wrong in one sentence. better_call is what the player could have said, as a short call.

Issue types:
- late_call: information arrives after it could help, such as an enemy called after the fight or a late rotate.
- vague_call: no place, number or agent where one was needed ("they're here", "one there").
- wrong_callout: a callout that is not on this map, or that contradicts the positions.
- no_plan: nobody says what the team will do before or early in the round.
- overlapping_talk: players talk over each other and a call is lost. Only on lines marked "talks over".
- toxic_or_tilt: blame, insults, swearing at a teammate, raging or giving up. Quote rude words as they were \
said. Apologies, hype and celebrations ("let's go", "nice", "K.O.") are not toxic.
- silence_in_key_moment: nobody talks when information was needed. Only for the silent stretches listed in the \
facts; quote the line just before or just after the silence.
- info_overload: long or rambling talk during a fight.
- dead_player_chatter: a dead player talking over the alive ones with things that do not help.

Good moment types: clear_info (exact place, number and status), early_call, good_plan, calm_reset, \
teamwork (trades, utility combos, asking for help).

Sub-scores: clarity (calls are short and exact), info_timing (information arrives in time), call_accuracy \
(callouts match the positions), noise (little useless talk, higher is cleaner), leadership (someone sets a \
plan and adapts). comms_score is the overall grade for the round.

Write the summary first: one to three sentences about this round's comms. Then list each problem the summary \
names as an issue on the line where it happens, and each strength as a good moment. takeaway is one concrete \
thing to do better next round.

Example lines from another round:
L4 0:12 Speaker 1: "they're there"
L5 0:13 Speaker 2: "two B Site, one lit for 80"
L6 0:15 Speaker 3: "ok"
L7 0:21 Speaker 1: "bro you're so bad, uninstall"
L8 0:24 Speaker 3: "sorry, my bad"
Example answer:
{EXAMPLE}

Map: {display}. Callouts on this map: {callouts}.
Agents read from the minimap, approximate: our team {ours}; enemy team {theirs}.
Common VALORANT words, which are not mistakes: {slang}."""


def user_prompt(facts: RoundFacts, lines: list[Line], position_rows: list[str] | None) -> str:
    side = {"attack": "attacking", "defense": "defending"}.get(facts.side or "", "on an unknown side")
    score = (f"us {facts.ally}, them {facts.enemy}" if facts.ally is not None and facts.enemy is not None
             else "unknown")
    result = {"ally": "we won", "enemy": "we lost"}.get(facts.winner or "", "unknown")
    if facts.end_reason and facts.winner:
        result += f" ({facts.end_reason})"
    out = [f"Round {facts.number}. We are {side}. Score before the round: {score}. Result: {result}.",
           f"The round ended at {clock(facts.end_ms - facts.barrier_ms)}."]
    if facts.plant_ms is not None:
        where = f" on {facts.plant_site}" if facts.plant_site else ""
        out.append(f"Spike planted at {clock(int(facts.plant_ms) - facts.barrier_ms)}{where}.")
    quiet = silences(lines, facts)
    if quiet:
        out.append("Silent stretches of 15 s or more after the barrier: "
                   + ", ".join(f"{clock(a)} to {clock(b)}" for a, b in quiet) + ".")
    out.extend(facts.notes)
    if position_rows:
        out.append("")
        out.append("Positions from the minimap, approximate, listed when someone moves to a new callout:")
        out.extend(position_rows)
    out.append("")
    if not lines:
        out.append("Lines: none. Nobody spoke this round.")
    else:
        out.append("Lines:")
        over = overlaps(lines)
        for line in lines:
            who = line.speaker or "unknown speaker"
            marks = []
            if line.start > facts.end_ms:
                marks.append("after the round ended")
            if line.n in over:
                marks.append(f"talks over L{', L'.join(map(str, over[line.n]))}")
            mark = f" ({'; '.join(marks)})" if marks else ""
            out.append(f'L{line.n} {clock(line.start - facts.barrier_ms)}{mark} {who}: "{line.text}"')
    out.append("")
    out.append("Grade this round. Answer with the JSON object only.")
    return "\n".join(out)


def messages(system: str, facts: RoundFacts, lines: list[Line], position_rows: list[str] | None) -> list[dict]:
    return [{"role": "system", "content": system}, {"role": "user", "content": user_prompt(facts, lines, position_rows)}]
