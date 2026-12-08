# Icarus Pango addition — Apache-2.0
"""Comms scoring without a model: schema, prompt facts, quote checks, VRAM plans and the queue."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from pango_sidecar import eval_comms
from pango_sidecar.assets.manifest import Asset, AssetFile
from pango_sidecar.pipeline import comms
from pango_sidecar.pipeline import comms_check as C
from pango_sidecar.pipeline import comms_prompt as P
from pango_sidecar.pipeline import comms_schema as S
from pango_sidecar.pipeline.icrp_writer import read_icrp, write_icrp
from pango_sidecar.pipeline.models import Analysis

V2 = Path(__file__).parent / "fixtures" / "analysis_v2.json"
MIB = 1 << 20


def _asset(name: str, size: int, layers: int = 28, kv: int = 57344) -> Asset:
    return Asset(
        id=name, title=name, kind="llm", priority=1, licence="Apache-2.0",
        required_for=("comms",), gpu_tier=("high",), dir=name, family="qwen",
        files=(AssetFile("m.gguf", None, size, "ab"),),
        extra={"layers": layers, "kvBytesPerToken": kv},
    )


def _line(n: int, text: str, start: int, end: int, speaker: str | None = "Speaker 1",
          words: tuple = ()) -> P.Line:
    return P.Line(n=n, segment=f"s{n}", start=start, end=end, speaker=speaker, text=text,
                  confidence=0.8, words=words)


def _facts(**over) -> P.RoundFacts:
    base = {"index": 0, "number": 1, "half": 1, "side": "attack", "ally": 0, "enemy": 0, "winner": "enemy",
            "end_reason": None, "barrier_ms": 100000, "end_ms": 160000}
    base.update(over)
    return P.RoundFacts(**base)


def _answer(**over) -> str:
    doc = {
        "summary": "One vague call, then a clean count.",
        "issues": [{"type": "vague_call", "line": 1, "quote": "they're there",
                    "why_bad": "No place or number.", "better_call": "two A Long"}],
        "good_moments": [],
        "sub_scores": {"clarity": 60, "info_timing": 70, "noise": 80, "leadership": 50},
        "comms_score": 55,
        "takeaway": "Add a place and a number.",
    }
    doc.update(over)
    return json.dumps(doc)


class _FakeWorker:
    def __init__(self, replies: list[dict], n_ctx: int = 8192):
        self.replies = list(replies)
        self.runtime = SimpleNamespace(n_ctx=n_ctx)
        self.schemas: list[dict] = []

    def ask(self, messages: list[dict], schema: dict) -> dict:
        self.schemas.append(schema)
        self.messages = messages
        return self.replies.pop(0)


def test_schema_rejects_a_ten_point_scale_and_unknown_types():
    raw = json.loads(_answer())
    raw["sub_scores"] = {k: 6 for k in raw["sub_scores"]}
    with pytest.raises(ValidationError, match="0 to 100"):
        S.parse(json.dumps(raw))
    raw["comms_score"] = 8
    S.parse(json.dumps(raw))
    raw = json.loads(_answer())
    raw["issues"][0]["type"] = "made_up"
    with pytest.raises(ValidationError):
        S.parse(json.dumps(raw))


def test_schema_puts_the_summary_first_and_drops_call_accuracy_without_positions():
    with_positions = S.json_schema(True)
    assert list(with_positions["properties"]) == [
        "summary", "issues", "good_moments", "sub_scores", "comms_score", "takeaway"]
    assert "call_accuracy" in with_positions["properties"]["sub_scores"]["properties"]
    bare = S.json_schema(False)
    assert "call_accuracy" not in bare["properties"]["sub_scores"]["properties"]


def test_prompt_marks_silence_overlap_and_post_round_talk():
    facts = _facts()
    lines = [
        _line(1, "two mid", 90000, 91000, "Speaker 1"),
        _line(2, "they're there", 120000, 122000, "Speaker 1"),
        _line(3, "one A", 121000, 123000, "Speaker 2"),
        _line(4, "nice try", 170000, 171000, "Speaker 2"),
    ]
    quiet = P.silences(lines, facts)
    assert quiet == [(0, 20000), (23000, 70000)]
    assert P.overlaps(lines) == {2: [3], 3: [2]}
    allowed = P.checkable_lines(lines, facts)
    assert allowed["overlapping_talk"] == {2, 3}
    assert 2 in allowed["silence_in_key_moment"] and 4 in allowed["silence_in_key_moment"]
    text = P.user_prompt(facts, lines, None)
    assert 'L3 0:21 (talks over L2) Speaker 2: "one A"' in text
    assert 'L4 1:10 (after the round ended) Speaker 2: "nice try"' in text
    assert "0:00 to 0:20" in text


def test_positions_name_callouts_and_shrink_to_the_budget():
    callouts = [{"name": "A Site", "x": 0, "y": 0}, {"name": "C Long", "x": 100, "y": 0}]
    players = [{"subject": "Blue:Jett", "team": "Blue", "name": "Jett"},
               {"subject": "Red:Omen", "team": "Red", "name": "Omen"}]
    samples = {
        "Blue:Jett": [(100000, 1.0, 0.0), (110000, 90.0, 0.0)],
        "Red:Omen": [(100000, 95.0, 0.0), (110000, 96.0, 0.0)],
    }
    facts = _facts(end_ms=112000)
    rows = P.positions(players, samples, callouts, facts, budget=20)
    assert rows
    assert all("enemies" not in row for row in rows)
    assert "Jett" in rows[0]


def test_a_quote_must_be_in_the_round_and_a_real_overlap():
    lines = [
        _line(1, "they're there", 110000, 111000, words=(("they're", 110000), ("there", 110400))),
        _line(2, "someone rotated", 112000, 113000),
    ]
    raw = S.parse(_answer(issues=[
        {"type": "vague_call", "line": 1, "quote": '"they\'re there" (after the round ended)',
         "why_bad": "No place.", "better_call": '"two A"'},
        {"type": "vague_call", "line": 2, "quote": "one", "why_bad": "Short.", "better_call": "two A"},
        {"type": "overlapping_talk", "line": 1, "quote": "they're there",
         "why_bad": "Lost.", "better_call": "two A, one at a time"},
        {"type": "late_call", "line": 9, "quote": "rotate now", "why_bad": "Late.", "better_call": "rotating A"},
    ]))
    out = C.check_round(raw, lines, (100000, 160000), False, {"overlapping_talk": set(), "silence_in_key_moment": set()})
    assert [i["type"] for i in out["issues"]] == ["vague_call"]
    assert out["issues"][0]["vodMs"] == 110000
    assert out["issues"][0]["quote"] == "they're there"
    assert out["issues"][0]["betterCall"] == "two A"
    assert out["subScores"]["callAccuracy"] is None
    assert out["dropped"]["quoteNotFound"] == 2
    assert out["dropped"]["unsupported"] == 1
    assert out["rejected"][0]["reason"] == "quoteNotFound"


def test_the_same_advice_on_several_lines_is_kept_once():
    lines = [_line(1, "yeah", 110000, 111000), _line(2, "ok", 112000, 113000)]
    raw = S.parse(_answer(issues=[
        {"type": "vague_call", "line": 1, "quote": "yeah", "why_bad": "No place.", "better_call": "two A Long"},
        {"type": "vague_call", "line": 2, "quote": "ok", "why_bad": "No place.", "better_call": "two A Long"},
    ]))
    out = C.check_round(raw, lines, (0, 200000), True)
    assert len(out["issues"]) == 1
    assert out["dropped"]["repeated"] == 1
    assert out["subScores"]["callAccuracy"] is None or out["subScores"]["callAccuracy"] == raw.sub_scores.call_accuracy


def test_match_rollup_matches_the_v2_fixture():
    doc = json.loads(V2.read_text(encoding="utf-8"))
    got = C.match_summary(doc["comms"]["rounds"], doc["rounds"], doc["transcript"]["segments"])
    assert got == doc["comms"]["match"]


def test_vram_plan_prefers_the_longest_context_that_fits():
    big = _asset("big", 4500 * MIB)
    small = _asset("small", 1800 * MIB, layers=36, kv=36864)
    plans = comms.plan_runtimes([(big, Path("big")), (small, Path("small"))], free_mb=7000)
    assert plans[0].asset_id == "big" and plans[0].n_ctx == 8192 and plans[0].gpu_layers == -1
    assert plans[-1].gpu_layers == 0 and plans[-1].slow and "CPU" in (plans[-1].note or "")
    tight = comms.plan_runtimes([(small, Path("small"))], free_mb=900)
    assert [p.gpu_layers for p in tight] == [0]
    cpu = comms.plan_runtimes([(small, Path("small"))], free_mb=None)
    assert cpu[0].gpu_layers == 0 and cpu[0].backend == "cpu"
    graphics = comms.plan_runtimes([(small, Path("small"))], free_mb=None, integrated=True)
    assert graphics[0].gpu_layers == -1 and graphics[0].backend == "vulkan" and graphics[0].n_ctx == 4096
    assert graphics[-1].backend == "cpu"


def test_lobby_keeps_five_and_sides_fill_from_the_half():
    vocab = SimpleNamespace(agents=["Jett", "Omen"])
    players = [{"team": "Blue", "agent": "jett", "subject": "a", "confidence": 0.9},
               {"team": "Blue", "agent": "omen", "subject": "b", "confidence": 0.2},
               {"team": "Red", "agent": "pheonix", "subject": "c", "confidence": 0.8}]
    samples = {"a": [(0, 1, 1)] * 3, "b": [(0, 1, 1)] * 50, "c": [(0, 1, 1)]}
    assert comms.lobby(players, samples, vocab) == {"Blue": ["Jett"], "Red": ["Phoenix"]}
    rounds = [{"index": 0, "half": 1, "side": "attack"}, {"index": 1, "half": 1, "side": "attack"},
              {"index": 2, "half": 1}, {"index": 3, "half": 2, "side": "defense"}]
    assert comms.fill_sides(rounds) == {2: "attack"}


def test_a_crash_code_becomes_a_plain_reason():
    assert "processor instructions" in comms.crash_reason(0xC000001D, "traceback")
    assert "processor instructions" in comms.crash_reason(-1073741795, None)
    assert comms.crash_reason(1, "boom") == "boom"
    assert "code 3" in comms.crash_reason(3, None)


def test_score_round_retries_once_and_drops_positions_that_do_not_fit():
    lines = [_line(1, "they're there", 110000, 111000)]
    facts = _facts()
    good = {"text": _answer(), "seconds": 1.5, "promptTokens": 100, "completionTokens": 40}
    worker = _FakeWorker([{"text": "{"}, good])
    out = comms.score_round(worker, "system", facts, lines, ["0:00 us: Jett A Site"], (100000, 160000))
    assert out["status"] == "ok" and out["attempts"] == 2 and out["score"] == 55
    assert "not valid" in worker.messages[-1]["content"]
    tight = _FakeWorker([{"error": "context"}, good], n_ctx=1500)
    dropped = comms.score_round(tight, "system", facts, lines, ["0:00 us: Jett A Site"], (100000, 160000))
    assert dropped["positions"] is False
    assert "call_accuracy" not in tight.schemas[-1]["properties"]["sub_scores"]["properties"]
    failed = comms.score_round(_FakeWorker([{"text": "{"}, {"text": "{"}]), "system", facts, lines, None, (0, 1))
    assert failed["status"] == "failed" and failed["attempts"] == 2


def test_queue_round_trip_and_icrp_samples(tmp_path, monkeypatch):
    monkeypatch.setattr(comms.settings, "local_root", lambda: tmp_path)
    one, two = tmp_path / "a", tmp_path / "b"
    comms.enqueue(one)
    comms.enqueue(one)
    comms.enqueue(two)
    assert comms.queued() == [str(one), str(two)]
    comms.dequeue(one)
    assert comms.queued() == [str(two)]
    icrp = tmp_path / "pango.icrp"
    write_icrp(icrp, {"movement": {}}, [{"subject": "pango:0", "ms": 200, "x": 10.5, "y": -3.0}])
    _document, samples = read_icrp(icrp)
    assert samples["pango:0"][0][0] == 200
    assert round(samples["pango:0"][0][1], 1) == 10.5


def test_eval_tally_counts_hits_misses_and_spread():
    graded = [
        {"name": "vague", "expect": [{"type": "vague_call", "quote": "they're here"}],
         "result": {"score": 40, "issues": [
             {"type": "vague_call", "quote": "they're here"},
             {"type": "toxic_or_tilt", "quote": "no"},
         ]}},
        {"name": "vague", "expect": [{"type": "vague_call", "quote": "they're here"}],
         "result": {"score": 55, "issues": []}},
    ]
    out = eval_comms.tally(graded)
    assert out["perType"]["vague_call"] == {"precision": 1.0, "recall": 0.5, "tp": 1, "fp": 0, "fn": 1}
    assert out["perType"]["toxic_or_tilt"]["fp"] == 1
    assert out["scoreSpread"]["vague"] == 15
    worker = _FakeWorker([{"text": _answer(), "seconds": 0.1, "promptTokens": 1, "completionTokens": 1}])
    graded_case = eval_comms.grade_case(worker, eval_comms.CASES[0], "system")
    assert graded_case["result"]["status"] == "ok"
    assert graded_case["name"] == "vague"


def test_v1_and_v2_analyses_both_load():
    v1 = json.loads((Path(__file__).parent / "fixtures" / "analysis_v1.json").read_text(encoding="utf-8"))
    assert Analysis.model_validate(v1).comms is None
    v2 = json.loads(V2.read_text(encoding="utf-8"))
    loaded = Analysis.model_validate(v2)
    assert loaded.schemaVersion == 2
    assert loaded.comms is not None and loaded.comms.status == "partial"
    assert loaded.comms.rounds[0].issues[0].quote == "they're there"
    assert loaded.comms.rounds[1].status == "failed"
    assert loaded.comms.rounds[2].status == "silent"
    assert loaded.to_json()["comms"]["rounds"][0]["score"] == 45
