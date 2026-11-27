# Icarus Pango addition — Apache-2.0
"""What the comms model must return for one round, as a JSON schema for llama.cpp and a pydantic check.

The model answers in snake_case and points at transcript lines by number. Code turns that into the stored
camelCase `comms` object: the timestamp and speaker come from the line, never from the model.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

PROMPT_VERSION = "comms-2"

ISSUE_TYPES = (
    "late_call",
    "vague_call",
    "wrong_callout",
    "no_plan",
    "overlapping_talk",
    "toxic_or_tilt",
    "silence_in_key_moment",
    "info_overload",
    "dead_player_chatter",
)
GOOD_TYPES = ("clear_info", "early_call", "good_plan", "calm_reset", "teamwork")
SUB_SCORES = ("clarity", "info_timing", "call_accuracy", "noise", "leadership")

MAX_ISSUES = 8
MAX_GOOD = 4
QUOTE_CHARS = 160
WHY_CHARS = 220
SUMMARY_CHARS = 420
TAKEAWAY_CHARS = 200

IssueType = Literal[ISSUE_TYPES]  # type: ignore[valid-type]
GoodType = Literal[GOOD_TYPES]  # type: ignore[valid-type]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LlmIssue(_Strict):
    type: IssueType
    line: int = Field(ge=1)
    quote: str = Field(max_length=QUOTE_CHARS)
    why_bad: str = Field(max_length=WHY_CHARS)
    better_call: str = Field(max_length=QUOTE_CHARS)


class LlmGood(_Strict):
    type: GoodType
    line: int = Field(ge=1)
    quote: str = Field(max_length=QUOTE_CHARS)
    why_good: str = Field(max_length=WHY_CHARS)


class LlmSubScores(_Strict):
    clarity: int = Field(ge=0, le=100)
    info_timing: int = Field(ge=0, le=100)
    call_accuracy: int | None = Field(default=None, ge=0, le=100)
    noise: int = Field(ge=0, le=100)
    leadership: int = Field(ge=0, le=100)


class LlmRound(_Strict):
    summary: str = Field(max_length=SUMMARY_CHARS)
    issues: list[LlmIssue] = Field(max_length=MAX_ISSUES)
    good_moments: list[LlmGood] = Field(max_length=MAX_GOOD)
    sub_scores: LlmSubScores
    comms_score: int = Field(ge=0, le=100)
    takeaway: str = Field(max_length=TAKEAWAY_CHARS)

    @model_validator(mode="after")
    def _same_scale(self) -> LlmRound:
        subs = [v for v in self.sub_scores.model_dump().values() if v is not None]
        if self.comms_score > 10 and subs and max(subs) <= 10:
            raise ValueError("sub_scores use 0 to 10, but every score must use 0 to 100 like comms_score")
        return self


def _text(limit: int) -> dict[str, Any]:
    return {"type": "string", "maxLength": limit}


def _score() -> dict[str, Any]:
    return {"type": "integer"}


def json_schema(with_positions: bool) -> dict[str, Any]:
    """Property order is generation order: the summary first, so the issue list follows from it, then scores."""
    subs = {name: _score() for name in SUB_SCORES if with_positions or name != "call_accuracy"}
    issue = {
        "type": "object",
        "properties": {
            "type": {"enum": list(ISSUE_TYPES)},
            "line": {"type": "integer"},
            "quote": _text(QUOTE_CHARS),
            "why_bad": _text(WHY_CHARS),
            "better_call": _text(QUOTE_CHARS),
        },
        "required": ["type", "line", "quote", "why_bad", "better_call"],
    }
    good = {
        "type": "object",
        "properties": {
            "type": {"enum": list(GOOD_TYPES)},
            "line": {"type": "integer"},
            "quote": _text(QUOTE_CHARS),
            "why_good": _text(WHY_CHARS),
        },
        "required": ["type", "line", "quote", "why_good"],
    }
    return {
        "type": "object",
        "properties": {
            "summary": _text(SUMMARY_CHARS),
            "issues": {"type": "array", "items": issue, "maxItems": MAX_ISSUES},
            "good_moments": {"type": "array", "items": good, "maxItems": MAX_GOOD},
            "sub_scores": {"type": "object", "properties": subs, "required": list(subs)},
            "comms_score": _score(),
            "takeaway": _text(TAKEAWAY_CHARS),
        },
        "required": ["summary", "issues", "good_moments", "sub_scores", "comms_score", "takeaway"],
    }


def parse(text: str) -> LlmRound:
    """Raises pydantic.ValidationError (or ValueError on broken JSON)."""
    return LlmRound.model_validate_json(text)
