# Icarus Pango addition — Apache-2.0
"""analysis.json models: the shared fixture round-trips, unknown fields survive, newer majors are refused."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from pango_sidecar.pipeline import export
from pango_sidecar.pipeline.models import SCHEMA_VERSION, Analysis

FIXTURE = Path(__file__).parent / "fixtures" / "analysis_v1.json"


def load() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_fixture_round_trips_exactly():
    doc = load()
    assert Analysis.model_validate(doc).to_json() == doc


def test_corrections_use_the_from_key():
    a = Analysis.model_validate(load())
    c = a.transcript.segments[1].corrections[0]
    assert c.from_ == "Two"
    assert a.to_json()["transcript"]["segments"][1]["corrections"][0] == {"from": "Two", "to": "2", "rule": "numbers"}


def test_unknown_fields_survive():
    doc = load()
    doc["rounds"][0]["buyType"] = "pistol"
    doc["newTopLevel"] = {"x": 1}
    out = Analysis.model_validate(doc).to_json()
    assert out["rounds"][0]["buyType"] == "pistol"
    assert out["newTopLevel"] == {"x": 1}


def test_positions_is_an_explicit_null_and_optionals_drop():
    doc = load()
    out = Analysis.model_validate(doc).to_json()
    assert "positions" in out and out["positions"] is None
    assert "winner" not in out["rounds"][2] and "side" not in out["rounds"][2]


def test_confidence_must_be_a_share():
    doc = load()
    doc["rounds"][0]["confidence"] = 1.5
    with pytest.raises(ValidationError):
        Analysis.model_validate(doc)


def test_export_writes_and_reads(tmp_path: Path):
    a = Analysis.model_validate(load())
    path = export.write(a, tmp_path)
    assert path.name == "analysis.json"
    assert not list(tmp_path.glob("*.partial"))
    assert export.read(tmp_path).to_json() == a.to_json()


def test_export_refuses_a_newer_major(tmp_path: Path):
    doc = load()
    doc["schemaVersion"] = SCHEMA_VERSION + 1
    (tmp_path / "analysis.json").write_text(json.dumps(doc), encoding="utf-8")
    assert export.read(tmp_path) is None
    assert export.read(tmp_path / "missing") is None
