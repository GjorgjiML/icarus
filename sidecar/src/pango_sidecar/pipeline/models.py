# Icarus Pango addition — Apache-2.0
"""pydantic models for analysis.json (SPEC.md section 5). lib/pango/model/analysis.dart mirrors them.

Unknown keys are kept (`extra="allow"`) so a newer sidecar's additive fields survive a round trip. Optional fields
that are None are left out of the file, except `positions`, which M1 writes as an explicit null.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = 1


class _Model(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


class AudioTrack(_Model):
    index: int
    label: str | None = None
    codec: str | None = None
    channels: int | None = None


class Vod(_Model):
    path: str
    id: str
    durationMs: int
    fps: float | None = None
    width: int | None = None
    height: int | None = None
    audioTracks: list[AudioTrack] = []


class Pipeline(_Model):
    sidecarVersion: str
    models: dict[str, str | None] = {}
    createdAt: str


class Score(_Model):
    ally: int
    enemy: int


class Round(_Model):
    index: int
    number: int
    half: int
    side: Literal["attack", "defense"] | None = None
    sideSource: Literal["user", "replay", "cv"] | None = None
    vodStartMs: int
    vodBuyEndMs: int | None = None
    vodEndMs: int
    scoreBefore: Score
    winner: Literal["ally", "enemy"] | None = None
    endReason: str | None = None
    economy: list[dict[str, Any]] = []
    plant: dict[str, Any] | None = None
    source: Literal["replay", "cv"]
    confidence: float = Field(ge=0, le=1)


class Word(_Model):
    w: str
    s: int
    e: int
    p: float = Field(ge=0, le=1)


class Correction(_Model):
    from_: str = Field(alias="from")
    to: str
    rule: str


class Segment(_Model):
    id: str
    round: int | None = None
    vodStartMs: int
    vodEndMs: int
    speaker: str | None = None
    text: str
    rawText: str
    words: list[Word] = []
    corrections: list[Correction] = []
    confidence: float = Field(ge=0, le=1)
    source: Literal["asr"] = "asr"


class Transcript(_Model):
    language: str = "en"
    asrModel: str
    vocabVersion: str
    audioTrack: int | None = None
    separation: str | None = None  # "none" in M1; "demucs" only in dev runs
    diarization: dict[str, Any] | None = None
    segments: list[Segment] = []


class Quality(_Model):
    roundsDetected: int
    roundsExpected: int | None = None
    minimapCoverage: float | None = None
    warnings: list[str] = []


class Analysis(_Model):
    schemaVersion: int = SCHEMA_VERSION
    pipeline: Pipeline
    vod: Vod
    replay: dict[str, Any] | None = None
    map: str
    perspective: dict[str, Any] | None = None
    players: list[dict[str, Any]] = []
    rounds: list[Round] = []
    events: list[dict[str, Any]] = []
    positions: dict[str, Any] | None = None
    transcript: Transcript | None = None
    quality: Quality

    def to_json(self) -> dict[str, Any]:
        out = self.model_dump(by_alias=True, exclude_none=True, mode="json")
        out.setdefault("positions", None)
        return out
