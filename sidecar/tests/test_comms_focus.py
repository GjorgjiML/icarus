# Icarus Pango addition — Apache-2.0
"""The comms word scan: positions, abilities, play calls, agent and place."""

from __future__ import annotations

from pango_sidecar.pipeline import comms_focus as F
from pango_sidecar.pipeline import vocab


def _labels(text: str, kind: str, map_name: str = "haven") -> list[str]:
    hits = F.count_focus(
        [{"id": "s", "text": text, "round": 0, "speaker": "Speaker 1", "start_ms": 10}],
        vocab.load(),
        map_name,
    )
    return [h.label for h in hits if h.kind == kind]


def test_agent_place_ability_and_callout():
    text = "Jett heaven, smoke A main."
    assert _labels(text, "position") == ["Heaven", "A Main"]
    assert _labels(text, "ability") == ["Smoke"]
    assert _labels(text, "agent") == ["Jett at Heaven"]
    assert _labels(text, "play") == []


def test_play_call_is_not_also_a_spotted_site():
    assert _labels("Let's play A.", "play") == ["Let's Play A"]
    assert _labels("Let's play A.", "position") == []
    assert _labels("Let's play A.", "agent") == []


def test_counted_site_call():
    assert _labels("2 A, 2 A.", "position") == ["A", "A"]
    assert _labels("2 A, 2 A.", "play") == []


def test_quiet_line_counts_nothing():
    text = "yeah nothing here"
    assert _labels(text, "position") == []
    assert _labels(text, "ability") == []
    assert _labels(text, "play") == []
    assert _labels(text, "agent") == []


def test_nade_mid_and_default():
    text = "Raze nade mid, then default."
    assert _labels(text, "position") == ["Mid"]
    assert _labels(text, "ability") == ["Nade"]
    assert _labels(text, "agent") == ["Raze at Mid"]
    assert _labels(text, "play") == ["Default"]


def test_official_ability_name():
    assert _labels("Updraft out.", "ability") == ["Updraft"]
    assert _labels("turret down", "ability") == ["Turret"]


def test_longer_ability_name_wins():
    text = "Sky smoke B site"
    assert _labels(text, "ability") == ["Sky Smoke"]
    assert _labels(text, "position") == ["B Site"]


def test_alias_and_callout():
    text = "KJ on C long"
    assert _labels(text, "position") == ["C Long"]
    assert _labels(text, "agent") == ["Killjoy at C Long"]


def test_hit_a_shot_is_not_a_plan():
    assert _labels("hit a shot", "play") == []
    assert _labels("hit B", "play") == ["Hit B"]


def test_english_in_a_is_not_a_site():
    assert _labels("in a second", "position") == []


def test_round_score_fills_then_stops_rising():
    assert F.rate_counts(0, 0, 0, 0).score == 0
    assert F.rate_counts(0, 0, 1, 0).score == 28
    assert F.rate_counts(2, 0, 0, 0).score == 14
    full = F.rate_counts(5, 2, 2, 2)
    assert (full.plan, full.places, full.agents, full.abilities) == (40, 30, 15, 15)
    assert full.score == 100
    assert F.rate_counts(20, 10, 9, 6).score == 100
    assert F.rate_counts(1, 1, 1, 1).score == 52


def test_path_is_a_play_call():
    assert _labels("End goal might be B to A.", "play") == ["B to A"]
    assert _labels("End goal might be B to A.", "position") == []
