# Icarus Pango addition — Apache-2.0
"""Vocab correction rules (table-driven, including must-not-correct cases) and the ASR prompt builder."""

from __future__ import annotations

import pytest

from pango_sidecar.pipeline import vocab as V
from pango_sidecar.pipeline.vocab_correct import Corrector, phonetic, squash


@pytest.fixture(scope="module")
def vocab() -> V.Vocab:
    return V.load()


# (map, lobby, raw, expected text, expected rules in order)
CASES = [
    # site letters and player counts
    ("haven", None, "two b", "2 B", ["numbers"]),
    ("sunset", None, "two a main", "2 A Main", ["site", "numbers"]),
    ("haven", None, "three on c", "3 on C", ["numbers"]),
    ("haven", None, "one garage", "1 Garage", ["numbers"]),
    # damage, time, compound numbers
    ("haven", None, "one lit for eighty", "one lit for 80", ["numbers"]),
    ("haven", None, "hit him twenty five", "hit him 25", ["numbers"]),
    ("haven", None, "a hundred on him", "100 on him", ["numbers"]),
    ("haven", None, "spike down one thirty", "spike down 1:30", ["numbers"]),
    # terms
    ("haven", None, "c long", "C Long", []),
    ("haven", None, "kayo flash", "KAY/O flash", ["term"]),
    ("haven", None, "harbour wall", "Harbor wall", ["fuzzy"]),
    ("sunset", None, "two bobba", "2 Boba", ["fuzzy", "numbers"]),
    ("haven", None, "sova dart mid window", "Sova dart Mid Window", []),
    ("sunset", None, "a market", "a Market", []),  # Market is a B callout on Sunset, so "a" stays
    # homophones only for lobby agents
    ("haven", ["Skye", "Jett"], "sky flash then jet dash", "Skye flash then Jett dash", ["homophone", "homophone"]),
    # mishearings that aren't words, always fixed; possessives kept
    ("haven", None, "raina is low", "Reyna is low", ["misheard"]),
    ("haven", None, "Jett and Fenix pushed", "Jett and Phoenix pushed", ["misheard"]),
    ("haven", None, "for Oman's contact", "for Omen's contact", ["misheard"]),
    ("haven", None, "specter", "Spectre", ["misheard"]),
]

MUST_NOT = [
    ("haven", None, "one shot"),
    ("haven", None, "he's one hp"),
    ("haven", None, "one lit"),
    ("haven", None, "it took a long time"),
    ("haven", None, "a lot of util"),
    ("haven", None, "the sky is falling"),
    ("haven", None, "jet dash"),
    ("haven", None, "raise your crosshair"),
    ("haven", None, "save next round"),
    ("haven", None, "I'll fade back"),
    ("haven", None, "brim smokes"),
    ("haven", None, "nice one guys"),
    ("haven", ["Jett"], "the sky is falling"),
    ("haven", None, "Phoenix short, Phoenix short."),  # not the Shorty
    ("haven", None, "I'm short."),
    ("haven", None, "K.O. K.O."),  # KAY/O only when she's in the lobby
]


@pytest.mark.parametrize(("map_name", "lobby", "raw", "text", "rules"), CASES)
def test_corrects(vocab: V.Vocab, map_name, lobby, raw, text, rules):
    got = Corrector(vocab, map_name, lobby).correct(raw)
    assert got.text == text
    assert [c.rule for c in got.corrections] == rules
    for c in got.corrections:
        assert set(c.to_json()) == {"from", "to", "rule"}


@pytest.mark.parametrize(("map_name", "lobby", "raw"), MUST_NOT)
def test_must_not_correct(vocab: V.Vocab, map_name, lobby, raw):
    got = Corrector(vocab, map_name, lobby).correct(raw)
    assert got.text == raw
    assert got.corrections == []


def test_keeps_punctuation(vocab: V.Vocab):
    got = Corrector(vocab, "haven").correct("Two B, one lit for eighty!")
    assert got.text == "2 B, one lit for 80!"


def test_threshold_is_configurable(vocab: V.Vocab):
    assert Corrector(vocab, "haven", min_ratio=99).correct("harbour wall").text == "harbour wall"


def test_other_maps_callouts_are_not_used(vocab: V.Vocab):
    assert Corrector(vocab, "haven").correct("bobba").text == "bobba"


def test_phonetic_and_squash():
    assert phonetic("bobba") == phonetic("Boba")
    assert phonetic("raina") == phonetic("Reyna")
    assert squash("KAY/O") == squash("kay o") == "kayo"


def test_vocab_loads_maps_and_hand_sections(vocab: V.Vocab):
    assert vocab.map_name("HAVEN") == "Haven"
    assert "C Garage" in vocab.callouts("haven")
    assert "B Boba" in vocab.callouts("sunset")
    assert vocab.callouts("nowhere") == []
    assert "brim" in vocab.aliases["Brimstone"]
    assert "sky" in vocab.homophones["Skye"]
    assert "one shot" in vocab.slang


def test_prompt_and_hotwords_fit_the_budget(vocab: V.Vocab):
    prompt = V.build_prompt(vocab, "haven")
    assert prompt.startswith("VALORANT team comms on Haven.")
    assert "C Garage" in prompt and "Jett" in prompt
    assert "Spawn" not in prompt
    assert V.estimate_tokens(prompt) <= V.PROMPT_TOKENS
    hot = V.build_hotwords(vocab, "sunset")
    assert "Boba" in hot.split(", ") and "Site" not in hot.split(", ")
    assert V.estimate_tokens(hot) <= V.HOTWORD_TOKENS


def test_prompt_prefers_the_lobby(vocab: V.Vocab):
    prompt = V.build_prompt(vocab, "sunset", ["Omen", "Raze"])
    assert "Agents: Omen, Raze." in prompt
    assert "Jett" not in prompt


def test_area_words():
    assert V.area_words(["C Garage", "A Long", "Mid Window", "Attacker Side Spawn", "B Site"]) == ["Garage", "Window"]
