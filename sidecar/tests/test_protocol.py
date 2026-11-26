import io
import json
import threading

from pango_sidecar.protocol import Context, Server, method, serve

started = threading.Event()


@method("test_slow")
def _slow(params, ctx: Context):
    started.set()
    for i in range(1000):
        ctx.check_cancelled()
        ctx.emit("round", round={"index": i})
        threading.Event().wait(0.005)
    return {"done": True}


@method("test_events")
def _events(params, ctx: Context):
    ctx.progress("rounds", 0.5, "half way")
    ctx.emit("segments", round=0, segments=[{"id": "s1"}])
    return {"ok": True}


@method("test_boom")
def _boom(params, ctx: Context):
    raise RuntimeError("boom")


def run(lines: list[dict]) -> list[dict]:
    inp = io.StringIO("".join(json.dumps(line) + "\n" for line in lines))
    out = io.StringIO()
    serve(inp, out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_ping():
    [resp] = run([{"id": "1", "method": "ping"}])
    assert resp["id"] == "1" and "version" in resp["result"]


def test_unknown_method():
    [resp] = run([{"id": "2", "method": "nope"}])
    assert resp["error"]["code"] == "UNKNOWN_METHOD"


def test_bad_json_does_not_kill_server():
    inp = io.StringIO('not json\n[1,2]\n{"id":"3","method":"ping"}\n')
    out = io.StringIO()
    serve(inp, out)
    resps = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [r.get("error", {}).get("code") for r in resps[:2]] == ["BAD_JSON", "BAD_JSON"]
    assert resps[2]["id"] == "3"


def test_events_precede_result():
    resps = run([{"id": "4", "method": "test_events"}])
    assert [r.get("event", "result" if "result" in r else None) for r in resps] == [
        "progress", "segments", "result"]
    assert resps[0] == {"id": "4", "event": "progress", "stage": "rounds", "pct": 0.5, "message": "half way"}
    assert resps[1]["round"] == 0 and resps[1]["segments"] == [{"id": "s1"}]


def test_worker_exception_becomes_internal_error():
    [resp] = run([{"id": "5", "method": "test_boom"}])
    assert resp["error"]["code"] == "INTERNAL" and "boom" in resp["error"]["message"]


def test_cancel_stops_running_request():
    out = io.StringIO()
    server = Server(out)
    started.clear()
    server.handle_line(json.dumps({"id": "6", "method": "test_slow"}))
    assert started.wait(5)
    server.handle_line(json.dumps({"id": "7", "method": "cancel", "params": {"id": "6"}}))
    server.wait()
    resps = [json.loads(line) for line in out.getvalue().splitlines()]
    cancel_ack = next(r for r in resps if r["id"] == "7")
    assert cancel_ack["result"] == {"id": "6", "cancelled": True}
    final = [r for r in resps if r["id"] == "6" and "event" not in r]
    assert len(final) == 1 and final[0]["error"]["code"] == "CANCELLED"
    assert any(r.get("event") == "round" for r in resps)


def test_cancel_unknown_request_is_harmless():
    [resp] = run([{"id": "8", "method": "cancel", "params": {"id": "nope"}}])
    assert resp["result"] == {"id": "nope", "cancelled": False}
