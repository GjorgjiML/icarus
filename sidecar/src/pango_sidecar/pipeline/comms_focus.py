# Icarus Pango addition — Apache-2.0
"""Count position calls, ability names and play calls in a transcript.

This is a word scan, not a model score. A line counts when it names a callout
or a site, an ability, or a plan such as "play A" or "default". A line that
names an agent and a place is counted again as "agent at place". The same
rules run in the Comms view (`lib/pango/comms/comms_focus.dart`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .vocab import Vocab

# Kept in step with lib/pango/comms/comms_focus.dart.

UTIL = (
    "ult orb",
    "shock dart",
    "owl drone",
    "blast pack",
    "paint shells",
    "recon bolt",
    "smoke",
    "smokes",
    "flash",
    "flashes",
    "molly",
    "mollies",
    "molotov",
    "drone",
    "dart",
    "darts",
    "wall",
    "walls",
    "tp",
    "teleport",
    "dash",
    "updraft",
    "satchel",
    "satchels",
    "nade",
    "nades",
    "stim",
    "orb",
    "orbs",
    "ult",
    "ultimate",
    "util",
    "recon",
    "cam",
    "cams",
    "trip",
    "trips",
    "cage",
    "turret",
    "alarmbot",
    "blind",
    "nearsight",
    "boombot",
    "haunt",
    "prowler",
    "seize",
    "wingman",
    "dizzy",
    "nanoswarm",
)

PLACE_WORDS = (
    "heaven",
    "hell",
    "hookah",
    "garage",
    "showers",
    "lamps",
    "market",
    "pizza",
    "generator",
    "rafters",
    "ct",
    "spawn",
    "elbow",
    "cubby",
    "tube",
    "wine",
    "garden",
    "lobby",
    "long",
    "short",
    "link",
    "window",
    "courtyard",
    "tiles",
    "sewer",
    "sewers",
    "mid",
    "a main",
    "b main",
    "c main",
    "a site",
    "b site",
    "c site",
    "a lobby",
    "b lobby",
    "c lobby",
    "a link",
    "b link",
    "c link",
    "a long",
    "b long",
    "c long",
    "a short",
    "b short",
    "c short",
    "back site",
    "front site",
    "top mid",
    "bottom mid",
)

# A whole callout that is only one of these is too vague to count on its own.
GENERIC = {
    "site",
    "main",
    "link",
    "lobby",
    "long",
    "spawn",
    "back",
    "door",
    "box",
    "wall",
    "top",
    "bottom",
}

_SMALL = {"to", "for", "on", "the"}
_SITES = {"a", "b", "c", "mid"}

# Alternation order matters: a longer plan wins over the bare word "default".
PLAY_RE = re.compile(
    r"\b(?:lets)\s+(?:go|play|hit|rush|default|execute|split)\s+(?:on\s+)?(a|b|c|mid)\b"
    r"|\b(?:play|playing|hold|holding|retake|retaking|stack|stacking|split|splitting|execute|executing|rush|rushing|fake|faking|lurk|lurking)\s+(?:for\s+|on\s+|the\s+)?(a|b|c|mid|default|retake|site)\b"
    r"|\b(?:go|going)\s+(a|b|c|mid)\b"
    r"|\b(?:hit|rush)\s+(a|b|c|mid)\b(?!\s+(?:shot|him|her|me|us|them))"
    r"|\b(a|b|c|mid)\s+to\s+(a|b|c|mid)\b"
    r"|\b(default|execute|retake)\b"
)

SITE_RE = re.compile(
    r"\b(?:one|two|three|four|five|six|all|none|someone|somebody|\d+)\s+(?:on\s+|at\s+|in\s+)?(a|b|c|mid)\b"
    r"|\b(?:on|at)\s+(a|b|c|mid)\b"
)


def normalize(text: str) -> str:
    text = text.lower().replace("'", "")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r" +", " ", text).strip()


def ability_label(name: str) -> str:
    """The API writes a few ability names in capitals ("TURRET")."""
    if name.isupper() and name.isalpha() and len(name) > 3:
        return name.capitalize()
    return name


def pretty(phrase: str) -> str:
    parts: list[str] = []
    for i, word in enumerate(phrase.split()):
        if word in {"a", "b", "c", "ct"}:
            parts.append(word.upper())
        elif word in _SMALL and i:
            parts.append(word)
        else:
            parts.append(word.capitalize())
    label = " ".join(parts)
    if label.startswith("Lets "):
        label = "Let's " + label[5:]
    return label


@dataclass(frozen=True)
class FocusHit:
    kind: str  # position, ability, play, agent
    label: str
    round: int | None
    quote: str
    speaker: str | None
    start_ms: int
    segment_id: str


@dataclass(frozen=True)
class _Lexicon:
    agents: dict[str, str]
    abilities: dict[str, str]
    places: dict[str, str]


def lexicon(vocab: Vocab, map_name: str) -> _Lexicon:
    agents: dict[str, str] = {}
    for name in vocab.agents:
        norm = normalize(name)
        if norm:
            agents[norm] = name
        if norm == "kay o":
            agents["kayo"] = name
        for alias in vocab.aliases.get(name, []):
            alias_norm = normalize(alias)
            if alias_norm:
                agents[alias_norm] = name
    abilities = {normalize(word): pretty(word) for word in UTIL}
    for names in vocab.agents.values():
        for ability in names:
            norm = normalize(ability)
            if norm:
                abilities[norm] = ability_label(ability)
    places = {normalize(word): pretty(word) for word in PLACE_WORDS}
    for callout in vocab.callouts(map_name):
        norm = normalize(callout)
        if norm and norm not in GENERIC:
            places[norm] = callout
    abilities.pop("", None)
    places.pop("", None)
    agents.pop("", None)
    return _Lexicon(agents=agents, abilities=abilities, places=places)


def _find(text: str, phrases: dict[str, str]) -> list[tuple[int, int, str]]:
    """Non-overlapping hits, longest phrase first. Spans index [text]."""
    padded = f" {text} "
    used = [False] * len(padded)
    found: list[tuple[int, int, str]] = []
    for phrase in sorted((p for p in phrases if p), key=len, reverse=True):
        needle = f" {phrase} "
        start = 0
        while True:
            i = padded.find(needle, start)
            if i < 0:
                break
            span_s = i + 1
            span_e = span_s + len(phrase)
            if not any(used[span_s:span_e]):
                for j in range(span_s, span_e):
                    used[j] = True
                # padded has one leading space, so the text index is i.
                found.append((i, i + len(phrase), phrases[phrase]))
            start = i + 1
    found.sort()
    return found


def _inside(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(s <= start and end <= e for s, e in spans)


def _sites(match: re.Match[str]) -> list[tuple[int, int, str]]:
    out: list[tuple[int, int, str]] = []
    for i in range(1, match.re.groups + 1):
        word = match.group(i)
        if word in _SITES:
            out.append((match.start(i), match.end(i), pretty(word)))
    return out


def count_line(
    text: str,
    lex: _Lexicon,
    *,
    round_index: int | None = None,
    speaker: str | None = None,
    start_ms: int = 0,
    segment_id: str = "",
) -> list[FocusHit]:
    norm = normalize(text)
    if not norm:
        return []
    plays = list(PLAY_RE.finditer(norm))
    play_spans = [(m.start(), m.end()) for m in plays]
    play_anchors = [site for m in plays for site in _sites(m)]

    place_hits = [
        hit
        for hit in _find(norm, lex.places)
        if not _inside(hit[0], hit[1], play_spans)
    ]
    place_spans = [(h[0], h[1]) for h in place_hits]
    site_hits: list[tuple[int, int, str]] = []
    for match in SITE_RE.finditer(norm):
        for start, end, label in _sites(match):
            if _inside(start, end, place_spans) or _inside(start, end, play_spans):
                continue
            site_hits.append((start, end, label))

    positions = sorted(place_hits + site_hits)
    ability_hits = [
        hit
        for hit in _find(norm, lex.abilities)
        if not _inside(hit[0], hit[1], place_spans)
    ]
    anchors = positions + play_anchors
    agent_hits: list[tuple[int, int, str]] = []
    if anchors:
        for start, end, name in _find(norm, lex.agents):
            center = (start + end) / 2
            nearest = min(anchors, key=lambda a: abs(((a[0] + a[1]) / 2) - center))
            agent_hits.append((start, end, f"{name} at {nearest[2]}"))

    hits: list[FocusHit] = []

    def add(kind: str, label: str) -> None:
        hits.append(
            FocusHit(
                kind=kind,
                label=label,
                round=round_index,
                quote=text,
                speaker=speaker,
                start_ms=start_ms,
                segment_id=segment_id,
            )
        )

    for _s, _e, label in positions:
        add("position", label)
    for _s, _e, label in ability_hits:
        add("ability", label)
    for match in plays:
        add("play", pretty(match.group(0)))
    for _s, _e, label in agent_hits:
        add("agent", label)
    return hits


# A couple of calls fill a part. Further repeats do not raise the score.
_PLAN_STEPS = ((1, 28), (2, 40))
_PLACE_STEPS = ((1, 8), (2, 14), (3, 20), (4, 25), (5, 30))
_AGENT_STEPS = ((1, 8), (2, 15))
_ABILITY_STEPS = ((1, 8), (2, 15))


def _steps(count: int, steps: tuple[tuple[int, int], ...]) -> int:
    points = 0
    for need, pts in steps:
        if count >= need:
            points = pts
    return points


@dataclass(frozen=True)
class RoundRating:
    """Out of 100: where to play 40, positions 30, agent on a place 15, abilities 15."""

    score: int
    plan: int
    places: int
    agents: int
    abilities: int


def rate_counts(positions: int, abilities: int, plays: int, agents: int) -> RoundRating:
    plan = _steps(plays, _PLAN_STEPS)
    places = _steps(positions, _PLACE_STEPS)
    who = _steps(agents, _AGENT_STEPS)
    util = _steps(abilities, _ABILITY_STEPS)
    return RoundRating(plan + places + who + util, plan, places, who, util)


def count_focus(lines: list[dict], vocab: Vocab, map_name: str) -> list[FocusHit]:
    lex = lexicon(vocab, map_name)
    hits: list[FocusHit] = []
    for line in lines:
        hits.extend(
            count_line(
                str(line.get("text") or ""),
                lex,
                round_index=line.get("round"),
                speaker=line.get("speaker"),
                start_ms=int(line.get("start_ms") or 0),
                segment_id=str(line.get("id") or ""),
            )
        )
    return hits
