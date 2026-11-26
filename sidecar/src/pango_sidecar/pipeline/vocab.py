# Icarus Pango addition — Apache-2.0
"""VALORANT vocabulary from `sidecar/vocab/valorant.yaml`, plus the per-map ASR prompt and hotwords."""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

VOCAB_PATH = Path(__file__).resolve().parents[3] / "vocab" / "valorant.yaml"
PROMPT_TOKENS = 150  # initial_prompt and hotwords share Whisper's ~223-token prompt window
HOTWORD_TOKENS = 60
SITES = ("A", "B", "C")


@dataclass(frozen=True)
class Vocab:
    version: str
    agents: dict[str, list[str]]  # name -> abilities
    weapons: list[str]
    maps: dict[str, list[str]]  # display name -> callouts
    aliases: dict[str, list[str]]  # agent -> short forms players use ("brim"); valid terms, never rewritten
    homophones: dict[str, list[str]]  # agent -> English words that sound like it; rewritten only for lobby agents
    misheard: dict[str, list[str]]  # term -> non-words Whisper writes for it ("fenix"); always rewritten
    slang: list[str]

    def map_name(self, name: str) -> str | None:
        """The vocab's display name for an Icarus map value ("haven" -> "Haven")."""
        return next((m for m in self.maps if m.lower() == name.lower()), None)

    def callouts(self, map_name: str) -> list[str]:
        name = self.map_name(map_name)
        return list(self.maps[name]) if name else []


def load(path: Path = VOCAB_PATH) -> Vocab:
    return _load(str(path))


@lru_cache(maxsize=4)
def _load(path: str) -> Vocab:
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    gen = doc["generated"]
    return Vocab(
        version=str(gen.get("at", "")),
        agents={k: list(v.get("abilities") or []) for k, v in gen["agents"].items()},
        weapons=list(gen.get("weapons") or []),
        maps={k: list(v.get("callouts") or []) for k, v in gen["maps"].items()},
        aliases={k: list(v or []) for k, v in (doc.get("aliases") or {}).items()},
        homophones={k: list(v or []) for k, v in (doc.get("homophones") or {}).items()},
        misheard={k: list(v or []) for k, v in (doc.get("misheard") or {}).items()},
        slang=[str(s) for s in doc.get("slang") or []],
    )


def estimate_tokens(text: str) -> int:
    """Rough Whisper BPE count for English (about 3.5 characters a token); keeps budgets without a tokenizer."""
    return math.ceil(len(text) / 3.5)


def _fit(items: list[str], budget: int, sep: str = ", ") -> list[str]:
    out: list[str] = []
    for item in items:
        if estimate_tokens(sep.join([*out, item])) > budget:
            break
        out.append(item)
    return out


def area_words(callouts: list[str]) -> list[str]:
    """Callout names without their site prefix ("C Garage" -> "Garage"), skipping generic ones."""
    generic = {"Site", "Main", "Link", "Lobby", "Long", "Spawn", "Back"}
    out: list[str] = []
    for c in callouts:
        head, _, rest = c.partition(" ")
        word = rest if head in (*SITES, "Mid") and rest else c
        if word not in generic and "Spawn" not in word and word not in out:
            out.append(word)
    return out


def build_prompt(vocab: Vocab, map_name: str, agents: list[str] | None = None) -> str:
    """A natural-sounding initial_prompt: map, agents (the lobby's when known), callouts and common calls."""
    display = vocab.map_name(map_name) or map_name.title()
    callouts = [c for c in vocab.callouts(map_name) if "Spawn" not in c]
    agent_names = agents or sorted(vocab.agents)
    calls = ["one lit", "spike down", "rotate", "full buy", "eco", "plant", "defuse", "flank", "trade"]
    head = f"VALORANT team comms on {display}."
    parts = [head]
    budget = PROMPT_TOKENS - estimate_tokens(head)
    for label, items in (("Callouts", callouts), ("Agents", agent_names), ("Calls", calls)):
        room = budget - estimate_tokens(f" {label}: .")
        picked = _fit(items, room)
        if not picked:
            continue
        part = f"{label}: {', '.join(picked)}."
        parts.append(part)
        budget -= estimate_tokens(" " + part)
    return " ".join(parts)


def build_hotwords(vocab: Vocab, map_name: str, agents: list[str] | None = None) -> str:
    """Comma list of the words Whisper most often misses: the map's distinctive callouts, then agent names."""
    words = area_words(vocab.callouts(map_name)) + (agents or [])
    return ", ".join(_fit(words, HOTWORD_TOKENS))
