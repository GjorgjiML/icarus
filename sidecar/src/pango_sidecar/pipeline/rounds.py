"""Stage 3: round detection from the top HUD bar (scores + round timer).

The top bar is sampled at 2 fps. On the golden VODs a round looks like this on the HUD:

  buy phase   timer jumps up to ~0:30 and counts down          -> round start (vodStartMs)
  combat      timer jumps up to ~1:40 and counts down          -> buy end (vodBuyEndMs)
  spike       a spike icon replaces the timer digits
  round end   one side's score goes up by one                   -> vodEndMs, winner
  post-round  a short countdown (~0:07), then the next buy phase

Score changes anchor everything: a change is only accepted when one side goes up and the new score holds for
most of the next few seconds, which removes single-frame misreads. Round number = ally + enemy before the round
+ 1 (scrims often play all 24 rounds, so 13 isn't treated as the end). Rounds 13-24 are the second half; 25+ are
overtime, where sides swap every round. Side is only known when the user says which side their team started on.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .digits import DigitReader, Reading
from .frames import DecodeReport, iter_crops, white
from .hud_layout import HudLayout

if TYPE_CHECKING:
    from ..protocol import Context

FPS = 2.0
SCORE_WINDOW = 6  # frames (3 s at 2 fps) a new score must hold in
SCORE_SUPPORT = 4
SCORE_MIN_CONF = 0.7
TIMER_STABLE = 2  # frames a timer reset must repeat for
BUY_RANGE = (20, 60)  # seconds the timer shows right after a buy phase starts
COMBAT_RANGE = (80, 120)
POST_ROUND_MS = 7000  # used only when a round's buy start wasn't seen
HALF_ROUNDS = 12


@dataclass(frozen=True)
class Obs:
    t: int  # vodMs
    ally: Reading
    enemy: Reading
    timer: Reading


@dataclass(frozen=True)
class ScoreState:
    t: int
    ally: int
    enemy: int
    support: float  # share of the window agreeing


@dataclass
class DetectedRound:
    index: int
    number: int
    half: int
    vodStartMs: int
    vodBuyEndMs: int | None
    vodEndMs: int
    scoreBefore: dict[str, int]
    winner: str | None
    side: str | None
    sideSource: str | None
    confidence: float
    source: str = "cv"
    warnings: list[str] = field(default_factory=list)

    def to_json(self) -> dict:
        out = {k: v for k, v in self.__dict__.items() if k != "warnings"}
        return {k: v for k, v in out.items() if v is not None}


def _score(o: Obs) -> tuple[int, int] | None:
    if o.ally.value is None or o.enemy.value is None:
        return None
    if min(o.ally.confidence, o.enemy.confidence) < SCORE_MIN_CONF:
        return None
    return o.ally.value, o.enemy.value


def _side_reads(r: Reading, value: int) -> bool:
    return r.value == value and r.confidence >= SCORE_MIN_CONF


def _support(obs: list[Obs], i: int, value: tuple[int, int], cur: tuple[int, int] | None) -> int:
    """Frames in the window agreeing with a new score. For a change only the side(s) that changed must agree:
    the match end screen garbles the other side within a second or two of the final round."""
    window = obs[i:i + SCORE_WINDOW]
    if cur is None:
        return sum(1 for o in window if _score(o) == value)
    checks = [(side, v) for side, v, c in (("ally", value[0], cur[0]), ("enemy", value[1], cur[1])) if v != c]
    return sum(1 for o in window if all(_side_reads(getattr(o, side), v) for side, v in checks))


def stable_scores(obs: list[Obs]) -> tuple[list[ScoreState], list[str]]:
    """The score timeline: the first stable score, then every accepted change."""
    states: list[ScoreState] = []
    warnings: list[str] = []
    for i, o in enumerate(obs):
        s = _score(o)
        if s is None:
            continue
        cur = (states[-1].ally, states[-1].enemy) if states else None
        if s == cur:
            continue
        support = _support(obs, i, s, cur)
        if support < SCORE_SUPPORT:
            continue
        if cur is not None:
            da, de = s[0] - cur[0], s[1] - cur[1]
            if da < 0 or de < 0 or da + de == 0:
                continue
            if da + de > 1:
                warnings.append(f"score jumped from {cur[0]}-{cur[1]} to {s[0]}-{s[1]} at {o.t} ms; "
                                f"the VOD may skip rounds")
        t = o.t if cur is None else _first_read(obs, i, s, cur)
        states.append(ScoreState(t, s[0], s[1], support / SCORE_WINDOW))
    return states, warnings


def _first_read(obs: list[Obs], i: int, value: tuple[int, int], cur: tuple[int, int]) -> int:
    """When an accepted change first showed. The new digit flashes for a moment, so the frame where the change
    became certain can trail it; walk back over frames that read the new value or nothing, up to the window."""
    checks = [(side, v, c) for side, v, c in (("ally", value[0], cur[0]), ("enemy", value[1], cur[1])) if v != c]
    first = i
    for k in range(i - 1, max(-1, i - SCORE_WINDOW), -1):
        reads = [getattr(obs[k], side) for side, _, _ in checks]
        if any(_side_reads(r, c) for r, (_, _, c) in zip(reads, checks)):
            break
        if all(_side_reads(r, v) for r, (_, v, _) in zip(reads, checks)):
            first = k
    return obs[first].t


def timer_resets(obs: list[Obs], boundaries: Iterable[int] = ()) -> list[tuple[int, str]]:
    """(vodMs, "buy" | "combat") for every upward timer jump into the buy or combat range. The VOD's first
    stable reading, and the first one after each boundary (accepted score change), count as jumps, so a
    recording that starts in a buy phase still finds round 1's start.

    A jump is measured against where the last trusted reading would have counted down to by now, not against
    the reading itself: the timer can be hidden for a while (HUD clutter, spectator switches). After a spike
    plant the round ends on the spike's clock instead, which is why score changes reset the history. A
    tactical timeout freezes a visible timer, so the trusted reading keeps moving with it and no jump is
    faked."""
    out: list[tuple[int, str]] = []
    prev: tuple[int, int] | None = None  # (vodMs, seconds) of the last trusted reading
    pending = sorted(boundaries)
    readable = [o for o in obs if o.timer.value is not None]
    for i, o in enumerate(readable):
        v = o.timer.value
        assert v is not None
        if pending and o.t >= pending[0]:
            while pending and o.t >= pending[0]:
                pending.pop(0)
            prev = None
        nxt = readable[i + 1:i + TIMER_STABLE]
        stable = len(nxt) == TIMER_STABLE - 1 and all(
            n.timer.value is not None and 0 <= v - n.timer.value <= 2 for n in nxt)
        projected = None if prev is None else prev[1] - (o.t - prev[0]) / 1000
        if (projected is None or v > projected + 5) and stable:
            if BUY_RANGE[0] <= v <= BUY_RANGE[1]:
                out.append((o.t, "buy"))
            elif COMBAT_RANGE[0] <= v <= COMBAT_RANGE[1]:
                out.append((o.t, "combat"))
        if projected is None or stable or abs(v - projected) <= 2:
            prev = (o.t, v)
    return out


def side_for(number: int, starting_side: str | None) -> str | None:
    if starting_side not in ("attack", "defense"):
        return None
    other = "defense" if starting_side == "attack" else "attack"
    if number <= HALF_ROUNDS:
        return starting_side
    if number <= 2 * HALF_ROUNDS:
        return other
    return starting_side if (number - 2 * HALF_ROUNDS) % 2 == 1 else other


def half_for(number: int) -> int:
    return 1 if number <= HALF_ROUNDS else 2 if number <= 2 * HALF_ROUNDS else 3


def assemble(obs: list[Obs], vod_end_ms: int, starting_side: str | None = None) -> tuple[list[DetectedRound],
                                                                                         list[str]]:
    states, warnings = stable_scores(obs)
    if not states:
        return [], ["no readable score on the top bar; is this a VALORANT VOD with the default HUD?"]
    resets = timer_resets(obs, [s.t for s in states[1:]])
    buys = [t for t, k in resets if k == "buy"]
    combats = [t for t, k in resets if k == "combat"]
    rounds: list[DetectedRound] = []

    for k, state in enumerate(states):
        end_state = states[k + 1] if k + 1 < len(states) else None
        # The round played at this score begins after the score became this (the previous round's end) and
        # starts at the last buy phase seen before it is decided.
        lo = state.t if k > 0 else -1
        hi = end_state.t if end_state else vod_end_ms
        starts = [t for t in buys if lo <= t < hi]
        round_warnings: list[str] = []
        if starts:
            start, start_conf = starts[-1], 1.0
        elif k > 0:
            start, start_conf = state.t + POST_ROUND_MS, 0.6
            round_warnings.append("buy phase start not seen; start estimated from the previous round's end")
        else:
            start, start_conf = state.t, 0.5
            round_warnings.append("buy phase start not seen; start is the first readable score")
        if end_state is None:
            # After the last change: either the match is over, or the VOD stops inside a round.
            if not starts:
                break
            round_warnings.append("the VOD ends before this round is decided")
        buy_end = next((t for t in combats if start < t < hi), None)
        if buy_end is None:
            round_warnings.append("barrier drop not seen")
        number = state.ally + state.enemy + 1
        winner = None
        if end_state is not None:
            winner = "ally" if end_state.ally > state.ally else "enemy"
        conf = min(start_conf, state.support, end_state.support if end_state else 0.5)
        if buy_end is None:
            conf = min(conf, 0.8)
        rounds.append(DetectedRound(
            index=0, number=number, half=half_for(number), vodStartMs=start, vodBuyEndMs=buy_end,
            vodEndMs=end_state.t if end_state else vod_end_ms,
            scoreBefore={"ally": state.ally, "enemy": state.enemy}, winner=winner,
            side=side_for(number, starting_side), sideSource="user" if starting_side else None,
            confidence=round(conf, 3), warnings=round_warnings,
        ))

    for i, r in enumerate(rounds):
        r.index = i
        if i and r.number != rounds[i - 1].number + 1:
            warnings.append(f"round numbers jump from {rounds[i - 1].number} to {r.number}; "
                            f"rounds in between aren't in the VOD")
        warnings += [f"round {r.number}: {w}" for w in r.warnings]
    return rounds, warnings


def observe(reader: DigitReader, t: int, rgb) -> Obs:
    w = white(rgb)
    return Obs(t, reader.read_score(w, "ally"), reader.read_score(w, "enemy"), reader.read_timer(w))


def scan(vod: str, layout: HudLayout, duration_ms: int, ctx: Context | None = None,
         on_progress: Callable[[float, list[Obs]], None] | None = None,
         report: DecodeReport | None = None) -> list[Obs]:
    reader = DigitReader(layout)
    obs: list[Obs] = []
    for t, rgb in iter_crops(vod, layout.top_bar, FPS, ctx, report=report):
        obs.append(observe(reader, t, rgb))
        if on_progress and len(obs) % 120 == 0:
            on_progress(t / max(duration_ms, 1), obs)
    return obs


def obs_to_rows(obs: Iterable[Obs]) -> list[list]:
    return [[o.t, o.ally.value, round(o.ally.confidence, 3), o.enemy.value, round(o.enemy.confidence, 3),
             o.timer.value, round(o.timer.confidence, 3)] for o in obs]


def obs_from_rows(rows: Iterable[list]) -> list[Obs]:
    return [Obs(r[0], Reading(r[1], r[2]), Reading(r[3], r[4]), Reading(r[5], r[6])) for r in rows]
