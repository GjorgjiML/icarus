import io
import json

from pango_sidecar.protocol import serve


def run(lines: list[dict]) -> list[dict]:
    inp = io.StringIO("".join(json.dumps(l) + "\n" for l in lines))
    out = io.StringIO()
    serve(inp, out)
    return [json.loads(l) for l in out.getvalue().splitlines()]


def test_ping():
    [resp] = run([{"id": "1", "method": "ping"}])
    assert resp["id"] == "1" and "version" in resp["result"]


def test_unknown_method():
    [resp] = run([{"id": "2", "method": "nope"}])
    assert resp["error"]["code"] == "UNKNOWN_METHOD"


def test_bad_json_does_not_kill_server():
    inp = io.StringIO('not json\n{"id":"3","method":"ping"}\n')
    out = io.StringIO()
    serve(inp, out)
    resps = [json.loads(l) for l in out.getvalue().splitlines()]
    assert resps[0]["error"]["code"] == "BAD_JSON" and resps[1]["id"] == "3"
