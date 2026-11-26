# Icarus Pango addition — Apache-2.0
"""Stage 7: deterministic VALORANT vocabulary post-correction.

Runs on each ASR segment's text and keeps the raw text next to it. Rules, in order:

  site        "a main" -> "A main" when "a" is followed by an A-site area word (b/c are always sites).
  term        exact (case and punctuation-insensitive) or fuzzy matches against the map's callouts, the
              agents, abilities and weapons. Fuzzy needs a rapidfuzz ratio >= min_ratio and the same phonetic
              key (or >= strong_ratio), never touches common English words, and only compares phrases of the
              same length in words.
  misheard    non-words Whisper writes for a term ("fenix" -> "Phoenix"), listed in the vocab; always on.
  homophone   English words that sound like an agent ("sky" -> "Skye"), only for agents known to be in the
              lobby. With no lobby this rule is off. These three run in one pass; "'s" is kept ("Oman's" ->
              "Omen's").
  numbers     "two B" -> "2 B", "for eighty" -> "for 80", "one thirty" -> "1:30". Calls like "one shot",
              "one hp" and "one lit" keep their words.

Case-only fixes ("jett" -> "Jett") are applied without being listed; every other change is recorded as
{from, to, rule}. Aliases such as "brim" are valid comms and are left alone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz, process

from .vocab import SITES, Vocab, area_words

MIN_RATIO = 88.0
STRONG_RATIO = 94.0
MIN_FUZZY_LEN = 4
MAX_NGRAM = 3

WORD = re.compile(r"[A-Za-z0-9]+(?:['\u2019/.][A-Za-z0-9]+)*")


def _words(s: str) -> list[str]:
    return s.split()


ONES = {w: i for i, w in enumerate(_words(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen"))}
TENS = {w: 10 * i for i, w in enumerate(_words("_ _ twenty thirty forty fifty sixty seventy eighty ninety")) if i >= 2}
# A number word before these stays a word: they are calls in their own right ("one shot", "one lit").
NUMBER_CALLS = {"shot", "hp", "tap", "lit", "tagged", "deep", "way", "more", "sec", "second", "of", "and", "or"}
# "a long time" is not A Long.
NOT_AFTER_SITE = {"time", "way", "while", "as", "one", "game", "round", "shot", "bit", "lot"}
SITE_AREA_GENERIC = {"main", "site", "short", "long", "link", "lobby", "heaven", "hell", "default", "ramp", "ramps",
                     "rafters", "plant", "spot", "door", "doors", "back", "elbow", "alley"}
# Common words never fuzzy-matched or re-cased, even when they look like a term.
COMMON = set(_words("""
a about after again all also am an and any are around as at back be because been before behind being big both
but by can can't come could did do does doing don't down each even every fade few find for from get go going
gonna good got guy guys had has have he her here him his hold how i i'm if in into is it it's just keep know
last left let let's like little look lot low made make many may me might mine more most move much must my need
never new nice no not now of off oh ok okay on once one only or other our out over peek play please push put
quick ready really right round run same say see she should shot show side so some still stop such sure take
than thank that that's the their them then there they thing think this those though through time to too top
turn two under up us very wait want was watch way we well went were what when where which while who why will
with won't would yeah yes yet you your classic melee judge ghost guardian sheriff phantom vandal short shorts
long main site high fast slow trade trades flash flashes smoke smokes wall walls trap traps drone drones dart darts
"""))


@dataclass(frozen=True)
class Correction:
    from_: str
    to: str
    rule: str

    def to_json(self) -> dict[str, str]:
        return {"from": self.from_, "to": self.to, "rule": self.rule}


@dataclass
class Corrected:
    text: str
    corrections: list[Correction] = field(default_factory=list)


def squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def phonetic(s: str) -> str:
    """A small sound-alike key: first letter, then consonant sounds with doubled letters collapsed."""
    s = re.sub(r"[^a-z]", "", s.lower())
    if not s:
        return ""
    for a, b in (("ph", "f"), ("ck", "k"), ("qu", "kw"), ("x", "ks"), ("z", "s"), ("y", "i"), ("c(?=[eiy])", "s"),
                 ("c", "k"), ("gh", "g"), ("wh", "w")):
        s = re.sub(a, b, s)
    s = re.sub(r"(.)\1+", r"\1", s)
    return s[0] + re.sub(r"[aeiouh]", "", s[1:])


class _Tokens:
    """Words and the separators before each of them, so phrases can be replaced without losing punctuation."""

    def __init__(self, text: str):
        self.words: list[str] = []
        self.seps: list[str] = []
        pos = 0
        for m in WORD.finditer(text):
            self.seps.append(text[pos:m.start()])
            self.words.append(m.group())
            pos = m.end()
        self.tail = text[pos:]

    def text(self) -> str:
        return "".join(s + w for s, w in zip(self.seps, self.words, strict=True)) + self.tail

    def joinable(self, i: int, n: int) -> bool:
        return i + n <= len(self.words) and all(self.seps[k].isspace() for k in range(i + 1, i + n))

    def phrase(self, i: int, n: int) -> str:
        return " ".join(self.words[i:i + n])

    def replace(self, i: int, n: int, word: str) -> None:
        self.words[i:i + n] = [word]
        self.seps[i + 1:i + n] = []

    def lower(self, i: int) -> str:
        return self.words[i].lower() if 0 <= i < len(self.words) else ""


class Corrector:
    def __init__(self, vocab: Vocab, map_name: str, lobby: list[str] | None = None, min_ratio: float = MIN_RATIO,
                 strong_ratio: float = STRONG_RATIO):
        self.min_ratio = min_ratio
        self.strong_ratio = strong_ratio
        callouts = vocab.callouts(map_name)
        terms = [*callouts, *area_words(callouts), *vocab.agents, *vocab.weapons]
        terms += [a for abilities in vocab.agents.values() for a in abilities]
        terms += [a for aliases in vocab.aliases.values() for a in aliases]
        self.terms: dict[str, str] = {}
        for t in terms:
            self.terms.setdefault(squash(t), t)
        self.by_words: dict[int, dict[str, str]] = {}
        for t in self.terms.values():
            self.by_words.setdefault(len(t.split()), {})[t.lower()] = t
        sited = [(c.split(" ", 1)[0], c.split(" ", 1)[1].split()[0].lower()) for c in callouts
                 if " " in c and c.split(" ", 1)[0] in SITES]
        self.site_words = SITE_AREA_GENERIC | {w for _, w in sited}
        self.a_words = SITE_AREA_GENERIC | {w for site, w in sited if site == "A"}
        lobby_set = {a.lower() for a in lobby or []}
        self.homophones = {squash(h): agent for agent, hs in vocab.homophones.items() if agent.lower() in lobby_set
                           for h in hs}
        self.misheard = {squash(m): term for term, ms in vocab.misheard.items() for m in ms}

    def correct(self, text: str) -> Corrected:
        out = Corrected(text)
        tok = _Tokens(text)
        self._sites(tok, out)
        self._terms(tok, out)
        self._numbers(tok, out)
        out.text = tok.text()
        return out

    def _sites(self, tok: _Tokens, out: Corrected) -> None:
        for i, w in enumerate(tok.words):
            low = w.lower()
            if low in ("b", "c") and w != w.upper():
                tok.words[i] = w.upper()
            elif low == "a" and w == "a" and tok.lower(i + 1) in self.a_words \
                    and tok.lower(i + 2) not in NOT_AFTER_SITE and tok.joinable(i, 2):
                tok.words[i] = "A"
                out.corrections.append(Correction(f"a {tok.words[i + 1]}", f"A {tok.words[i + 1]}", "site"))

    def _numbers(self, tok: _Tokens, out: Corrected) -> None:
        i = 0
        while i < len(tok.words):
            low = tok.lower(i)
            nxt = tok.lower(i + 1)
            value, n, kind = None, 1, ""
            if low in TENS:
                value = TENS[low]
                if tok.joinable(i, 2) and nxt in ONES and 0 < ONES[nxt] < 10:
                    value, n = value + ONES[nxt], 2
                kind = "count"
            elif low in ONES and ONES[low] >= 10:
                value, kind = ONES[low], "count"
            elif low == "hundred" or (low in ("a", "one") and nxt == "hundred" and tok.joinable(i, 2)):
                value, n, kind = 100, 1 if low == "hundred" else 2, "count"
            elif low in ONES and 1 <= ONES[low] <= 2 and tok.joinable(i, 2) and (nxt in TENS or (
                    nxt in ONES and ONES[nxt] >= 10)):
                secs = TENS.get(nxt, ONES.get(nxt, 0))
                n = 2
                if nxt in TENS and tok.joinable(i, 3) and tok.lower(i + 2) in ONES and 0 < ONES[tok.lower(i + 2)] < 10:
                    secs, n = secs + ONES[tok.lower(i + 2)], 3
                if secs < 60:
                    value, kind = ONES[low] * 60 + secs, "clock"
                else:
                    n = 1
            elif low in ONES and ONES[low] < 10 and tok.joinable(i, 2) and self._count_context(tok, i + 1):
                value, kind = ONES[low], "count"
            if value is None or (kind == "count" and tok.lower(i + n) in NUMBER_CALLS and value < 10):
                i += 1
                continue
            to = f"{value // 60}:{value % 60:02d}" if kind == "clock" else str(value)
            raw = tok.phrase(i, n)
            tok.replace(i, n, to)
            out.corrections.append(Correction(raw, to, "numbers"))
            i += 1

    def _count_context(self, tok: _Tokens, j: int) -> bool:
        """A small number counts players when a place follows: "two B", "three mid", "one on A"."""
        w = tok.words[j] if j < len(tok.words) else ""
        if w in SITES or w.lower() in ("mid", *self.site_words) or squash(w) in self.terms:
            return w.lower() not in NUMBER_CALLS
        if w.lower() in ("on", "in", "at") and tok.joinable(j, 2):
            return self._count_context(tok, j + 1) and tok.words[j + 1].lower() not in ("on", "in", "at")
        return False

    def _terms(self, tok: _Tokens, out: Corrected) -> None:
        i = 0
        while i < len(tok.words):
            step = 1
            for n in range(min(MAX_NGRAM, len(tok.words) - i), 0, -1):
                if not tok.joinable(i, n):
                    continue
                phrase = tok.phrase(i, n)
                if n == 1 and phrase.lower() in COMMON:
                    continue
                if n > 1 and tok.lower(i + n) in NOT_AFTER_SITE:
                    continue
                to, rule = self._match(phrase, n)
                if to is None:
                    continue
                if to != phrase:
                    tok.replace(i, n, to)
                    if rule:
                        out.corrections.append(Correction(phrase, to, rule))
                else:
                    step = n
                break
            i += step

    def _match(self, phrase: str, n: int) -> tuple[str | None, str]:
        for apostrophe in ("'s", "\u2019s"):
            if phrase.lower().endswith(apostrophe) and len(phrase) > 2:
                to, rule = self._match(phrase[:-2], n)
                return (to + phrase[-2:], rule) if to is not None else (None, "")
        key = squash(phrase)
        if not key or key.isdigit():
            return None, ""
        if key in self.misheard:
            return self.misheard[key], "misheard"
        if key in self.homophones:
            return self.homophones[key], "homophone"
        if key in self.terms:
            term = self.terms[key]
            same = term.lower() == phrase.lower()
            return term, "" if same else "term"
        if len(key) < MIN_FUZZY_LEN or any(w.lower() in COMMON for w in phrase.split()):
            return None, ""
        pool = self.by_words.get(n, {})
        hit = process.extractOne(phrase.lower(), pool.keys(), scorer=fuzz.ratio, score_cutoff=self.min_ratio)
        if hit is None:
            return None, ""
        cand, score = hit[0], hit[1]
        if cand[0] != phrase[0].lower():
            return None, ""
        if score >= self.strong_ratio or phonetic(cand) == phonetic(phrase):
            return pool[cand], "fuzzy"
        return None, ""
