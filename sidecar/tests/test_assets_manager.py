# Icarus Pango addition — Apache-2.0
"""The asset manager against a local HTTP server and fake fetchers. No real network."""

from __future__ import annotations

import hashlib
import io
import json
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from pango_sidecar import settings
from pango_sidecar.assets import fetch, hardware, manager
from pango_sidecar.assets import manifest as M
from pango_sidecar.protocol import SidecarError

BODY = bytes(range(256)) * 4096  # 1 MiB
SHA = hashlib.sha256(BODY).hexdigest()


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.seen: list[tuple[str, str | None, str | None]] = []
        self.honour_range = True
        self.fail_first = 0


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def log_message(self, *_args) -> None:
        pass

    def do_GET(self) -> None:
        s = self.server
        s.seen.append((self.path, self.headers.get("Range"), self.headers.get("Authorization")))
        port = s.server_address[1]
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{port}/file")
            self.end_headers()
            return
        if self.path == "/same-host-redirect":
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{port}/file")
            self.end_headers()
            return
        if self.path == "/forbidden":
            self.send_response(403)
            self.end_headers()
            return
        if self.path == "/flaky" and s.fail_first > 0:
            s.fail_first -= 1
            self.send_response(503)
            self.end_headers()
            return
        start = 0
        rng = self.headers.get("Range")
        if rng and s.honour_range:
            start = int(rng.removeprefix("bytes=").rstrip("-"))
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(BODY) - 1}/{len(BODY)}")
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(BODY) - start))
        self.end_headers()
        self.wfile.write(BODY[start:])


@pytest.fixture
def server():
    s = _Server()
    t = threading.Thread(target=s.serve_forever, daemon=True)
    t.start()
    yield s
    s.shutdown()
    s.server_close()


def _url(server: _Server, path: str = "/file") -> str:
    return f"http://127.0.0.1:{server.server_address[1]}{path}"


def _spec(url: str | None, sha: str | None = SHA, name: str = "model.bin") -> M.AssetFile:
    return M.AssetFile(name, url, len(BODY), sha)


def test_fetch_downloads_checks_and_renames(server, tmp_path: Path) -> None:
    target = tmp_path / "m" / "model.bin"
    seen = []
    fetch.fetch(_spec(_url(server)), target, on_bytes=seen.append)
    assert target.read_bytes() == BODY
    assert not fetch.part_path(target).exists()
    assert sum(seen) == len(BODY)


def test_fetch_resumes_a_partial_file_with_range(server, tmp_path: Path) -> None:
    target = tmp_path / "model.bin"
    fetch.part_path(target).write_bytes(BODY[:300_000])
    fetch.fetch(_spec(_url(server)), target)
    assert target.read_bytes() == BODY
    assert server.seen[-1][1] == "bytes=300000-"


def test_fetch_restarts_when_the_server_ignores_range(server, tmp_path: Path) -> None:
    server.honour_range = False
    target = tmp_path / "model.bin"
    fetch.part_path(target).write_bytes(b"x" * 1000)
    fetch.fetch(_spec(_url(server)), target)
    assert target.read_bytes() == BODY


def test_fetch_deletes_a_mismatch_and_gives_up_after_the_second(server, tmp_path: Path) -> None:
    target = tmp_path / "model.bin"
    with pytest.raises(SidecarError) as err:
        fetch.fetch(_spec(_url(server), sha="0" * 64), target)
    assert err.value.code == "CHECK_FAILED"
    assert not target.exists() and not fetch.part_path(target).exists()
    assert len([s for s in server.seen if s[0] == "/file"]) == 2


def test_fetch_drops_the_token_on_a_redirect_to_another_host(server, tmp_path: Path) -> None:
    fetch.fetch(_spec(_url(server, "/redirect")), tmp_path / "a.bin", token="secret")
    assert server.seen[0] == ("/redirect", None, "Bearer secret")
    assert server.seen[1] == ("/file", None, None)


def test_fetch_keeps_the_token_on_a_same_host_redirect(server, tmp_path: Path) -> None:
    fetch.fetch(_spec(_url(server, "/same-host-redirect")), tmp_path / "a.bin", token="secret")
    assert server.seen[1] == ("/file", None, "Bearer secret")


def test_fetch_reports_a_refusal_without_retrying(server, tmp_path: Path) -> None:
    with pytest.raises(SidecarError) as err:
        fetch.fetch(_spec(_url(server, "/forbidden")), tmp_path / "a.bin", sleep=lambda _s: None)
    assert err.value.code == "MODEL_GATED"
    assert len(server.seen) == 1


def test_fetch_retries_server_errors_with_backoff(server, tmp_path: Path) -> None:
    server.fail_first = 2
    waits = []
    fetch.fetch(_spec(_url(server, "/flaky")), tmp_path / "a.bin", sleep=waits.append)
    assert waits == list(fetch.BACKOFF_S[:2])


def test_fetch_raises_offline_after_the_last_retry(tmp_path: Path) -> None:
    waits = []
    with pytest.raises(fetch.Offline):
        fetch.fetch(_spec("http://127.0.0.1:9/nothing"), tmp_path / "a.bin", sleep=waits.append)
    assert len(waits) == fetch.RETRIES


def test_fetch_pause_keeps_the_partial_file(server, tmp_path: Path) -> None:
    target = tmp_path / "model.bin"
    with pytest.raises(fetch.Paused):
        fetch.fetch(_spec(_url(server)), target, should_stop=lambda: True)
    assert fetch.part_path(target).stat().st_size > 0
    assert not target.exists()


def test_tiers_follow_total_vram() -> None:
    assert hardware.tier_for(None) == "low"
    assert hardware.tier_for(hardware.Gpu("x", 2048, 2000, "1")) == "low"
    assert hardware.tier_for(hardware.Gpu("x", 4096, 100, "1")) == "mid"
    assert hardware.tier_for(hardware.Gpu("x", 8192, 1000, "1")) == "high"
    assert hardware.tier_for(hardware.Gpu("Radeon", 8192, 8192, "vulkan", kind="vulkan")) == "low"
    assert hardware.pick_adapter([
        {"Name": "Microsoft Basic Display Adapter", "AdapterRAM": 0},
        {"Name": "AMD Radeon(TM) Graphics", "AdapterRAM": 512 * 1024 * 1024},
    ]) == ("AMD Radeon(TM) Graphics", 512)
    assert hardware.pick_adapter([{"Name": "Microsoft Remote Display Adapter", "AdapterRAM": 0}]) is None


# Manager


def _file(name: str = "model.bin", size: int = len(BODY), sha: str | None = SHA,
          url: str | None = "https://example.test/") -> M.AssetFile:
    return M.AssetFile(name, url + name if url and url.endswith("/") else url, size, sha)


def _asset(asset_id: str, kind: str = "whisper", priority: int = 3, tiers=("high", "mid", "low"), **kw) -> M.Asset:
    files = kw.pop("files", (_file() if kind != "tool" else _file("t.zip", 10, "f" * 64),))
    return M.Asset(id=asset_id, title=asset_id, kind=kind, priority=priority, licence="MIT", required_for=(),
                   gpu_tier=tuple(tiers), dir=kw.pop("dir", f"models/{asset_id}"), files=tuple(files),
                   revision=kw.pop("revision", "rev1"), **kw)


@pytest.fixture
def local(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(manager, "OFFLINE_WAIT_S", (0.05,))
    return tmp_path


def _manager(local: Path, assets: list[M.Asset], fetcher, **kw) -> manager.Manager:
    kw.setdefault("gpu", lambda: hardware.Gpu("RTX", 8192, 6000, "1"))
    kw.setdefault("free_bytes", lambda _p: 100 * 1024**3)
    kw.setdefault("which", lambda _n: None)
    kw.setdefault("token", lambda: None)
    return manager.Manager(assets, storage=lambda: local / "store", models=lambda: local / "store" / "models",
                           cache=lambda: local / "cache", state_file=local / "local" / "downloads.json",
                           fetcher=fetcher, **kw)


def _writer(order: list[str] | None = None, delay: float = 0.0):
    def fake(spec, target, *, token=None, on_bytes, should_stop, sleep):
        if order is not None:
            order.append(target.parent.name)
        time.sleep(delay)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(BODY)
        on_bytes(len(BODY))
        return target
    return fake


def _wait(m: manager.Manager, timeout: float = 10.0) -> None:
    end = time.monotonic() + timeout
    while m.active():
        assert time.monotonic() < end, m.status()
        time.sleep(0.02)


def test_manager_installs_in_priority_order_two_at_a_time(local: Path) -> None:
    order: list[str] = []
    assets = [_asset("a", priority=0), _asset("b", priority=3), _asset("c", kind="llm", priority=4, family="qwen")]
    m = _manager(local, assets, _writer(order, delay=0.2))
    assert m.download(["c", "b", "a"]) == ["c", "b", "a"]
    _wait(m)
    assert set(order[:2]) == {"a", "b"} and order[2] == "c"
    assert all(m.installed(a) for a in assets)
    assert (local / "store" / "models" / "a" / ".verified").read_text() == "rev1"


def test_manager_skips_what_is_installed_and_what_has_no_source(local: Path) -> None:
    unpublished = _asset("mm", kind="minimap", files=(_file("model.onnx", 5, "a" * 64, url=None),))
    m = _manager(local, [_asset("a"), unpublished], _writer())
    m.download(["a"])
    _wait(m)
    assert m.download(["a", "mm"]) == []
    rows = {r["id"]: r for r in m.status()["assets"]}
    assert rows["a"]["state"] == "installed"
    assert rows["mm"]["state"] == "unavailable"


def test_pause_keeps_the_partial_file_and_resume_finishes(local: Path) -> None:
    started = threading.Event()

    def slow(spec, target, *, token=None, on_bytes, should_stop, sleep):
        part = fetch.part_path(target)
        part.parent.mkdir(parents=True, exist_ok=True)
        with part.open("ab") as out:
            while part.stat().st_size < len(BODY):
                out.write(BODY[:1024])
                out.flush()
                started.set()
                if should_stop():
                    raise fetch.Paused()
                time.sleep(0.001)
        part.replace(target)
        return target

    m = _manager(local, [_asset("a")], slow)
    m.download(["a"])
    assert started.wait(5)
    m.pause("a")
    _wait(m)
    row = m.status()["assets"][0]
    assert row["state"] == "paused" and 0 < row["doneBytes"] < len(BODY)
    assert json.loads((local / "local" / "downloads.json").read_text())["paused"] == ["a"]
    m.resume("a")
    _wait(m)
    assert m.status()["assets"][0]["state"] == "installed"


def test_cancel_removes_the_partial_file_and_the_wish(local: Path) -> None:
    m = _manager(local, [_asset("a")], _writer())
    d = local / "store" / "models" / "a"
    d.mkdir(parents=True)
    fetch.part_path(d / "model.bin").write_bytes(b"x" * 10)
    m.pause("a")
    m.cancel("a")
    assert not fetch.part_path(d / "model.bin").exists()
    assert json.loads((local / "local" / "downloads.json").read_text())["wanted"] == []


def test_offline_waits_and_tries_again(local: Path) -> None:
    calls = []

    def flaky(spec, target, **kw):
        calls.append(time.monotonic())
        if len(calls) == 1:
            raise fetch.Offline("no route")
        return _writer()(spec, target, **kw)

    m = _manager(local, [_asset("a")], flaky)
    m.download(["a"])
    _wait(m)
    assert len(calls) == 2 and calls[1] - calls[0] >= 0.04
    assert m.status()["assets"][0]["state"] == "installed"


def test_low_disk_stops_with_a_reason(local: Path) -> None:
    m = _manager(local, [_asset("a")], _writer(), free_bytes=lambda _p: 1024**3)
    m.download(["a"])
    _wait(m)
    row = m.status()["assets"][0]
    assert row["state"] == "failed" and row["error"]["code"] == "LOW_DISK"


def test_a_restart_picks_the_queue_back_up(local: Path) -> None:
    gate = threading.Event()

    def blocked(spec, target, *, should_stop, **kw):
        while not gate.is_set():
            if should_stop():
                raise fetch.Paused()
            time.sleep(0.01)
        return _writer()(spec, target, should_stop=should_stop, **kw)

    settings.save({"autoDownload": True})
    first = _manager(local, [_asset("a")], blocked)
    first.download(["a"])
    first.pause("a")
    first.resume("a")
    gate.set()
    _wait(first)
    second = _manager(local, [_asset("a"), _asset("b")], _writer())
    (local / "local" / "downloads.json").write_text(json.dumps({"wanted": ["a", "b"], "paused": []}))
    second.resume_saved()
    _wait(second)
    assert second.installed(second.assets[1])


def test_auto_download_off_leaves_the_queue_alone_after_a_restart(local: Path) -> None:
    assert settings.load()["autoDownload"] is False
    (local / "local" / "downloads.json").parent.mkdir(parents=True, exist_ok=True)
    (local / "local" / "downloads.json").write_text(json.dumps({"wanted": ["a"], "paused": []}))
    m = _manager(local, [_asset("a")], _writer())
    m.resume_saved()
    assert not m.active()


def test_recommended_follows_the_tier_and_the_llm_family(local: Path) -> None:
    assets = [
        _asset("uv", kind="tool", priority=0, exes=("uv",)),
        _asset("w-big", tiers=("high",)), _asset("w-mid", tiers=("high", "mid")), _asset("w-cpu", tiers=("low",)),
        _asset("q7", kind="llm", priority=4, tiers=("high",), family="qwen"),
        _asset("q3", kind="llm", priority=4, tiers=("mid", "low"), family="qwen"),
        _asset("l8", kind="llm", priority=4, tiers=("high",), family="llama"),
        _asset("p", kind="pyannote", priority=6, auth="huggingface"),
    ]
    high = _manager(local, assets, _writer())
    assert high.recommended() == ["uv", "w-big", "q7"]
    mid = _manager(local, assets, _writer(), gpu=lambda: hardware.Gpu("x", 4096, 3000, "1"))
    assert mid.recommended() == ["uv", "w-mid", "q3"]
    cpu = _manager(local, assets, _writer(), gpu=lambda: None, token=lambda: "t")
    assert cpu.recommended() == ["uv", "w-cpu", "q3", "p"]
    settings.save({"llmFamily": "llama"})
    assert high.recommended() == ["uv", "w-big", "l8"]


def test_a_tool_on_path_counts_as_installed(local: Path) -> None:
    uv = _asset("uv", kind="tool", priority=0, dir="tools/uv", exes=("uv", "uvx"))
    m = _manager(local, [uv], _writer(), which=lambda n: f"C:/bin/{n}.exe")
    assert m.installed(uv)
    assert m.status()["assets"][0]["path"] == "C:/bin/uv.exe"


def test_a_tool_zip_is_unpacked_flat_with_its_licence(local: Path) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("ffmpeg-x/bin/ffmpeg.exe", b"exe")
        z.writestr("ffmpeg-x/bin/ffprobe.exe", b"exe")
        z.writestr("ffmpeg-x/bin/ffplay.exe", b"not needed")
        z.writestr("ffmpeg-x/bin/avcodec.dll", b"dll")
        z.writestr("ffmpeg-x/LICENSE.txt", b"LGPL")
        z.writestr("ffmpeg-x/doc/readme.html", b"no")
    data = buf.getvalue()
    tool = _asset("ffmpeg", kind="tool", priority=2, dir="tools/ffmpeg", exes=("ffmpeg", "ffprobe"),
                  files=(_file("f.zip", len(data), hashlib.sha256(data).hexdigest()),))

    def zipper(spec, target, **_kw):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    m = _manager(local, [tool], zipper)
    m.download(["ffmpeg"])
    _wait(m)
    d = local / "store" / "tools" / "ffmpeg"
    assert sorted(p.name for p in d.iterdir()) == [".verified", "LICENSE.txt", "avcodec.dll", "ffmpeg.exe",
                                                    "ffprobe.exe"]
    assert m.installed(tool)


def test_the_token_goes_only_to_its_own_host(local: Path) -> None:
    sent = {}

    def record(spec, target, *, token=None, **kw):
        sent[spec.name] = token
        return _writer()(spec, target, token=token, **kw)

    hf = _asset("p", kind="pyannote", priority=6, auth="huggingface", files=(
        _file("hf.bin", url="https://huggingface.co/r/m/resolve/" + "a" * 40 + "/"),
        _file("cdn.bin", url="https://cdn.example.test/"),
    ))
    m = _manager(local, [hf], record, token=lambda: "secret")
    m.download(["p"])
    _wait(m)
    assert sent == {"hf.bin": "secret", "cdn.bin": None}
    stamp = json.loads((local / "store" / "models" / "p" / ".verified").read_text())
    assert stamp["revision"] == "rev1" and stamp["hf.bin"] == SHA


def test_verify_finds_a_damaged_file_and_drops_the_stamp(local: Path) -> None:
    m = _manager(local, [_asset("a")], _writer())
    m.download(["a"])
    _wait(m)
    target = local / "store" / "models" / "a" / "model.bin"
    target.write_bytes(b"\0" * len(BODY))
    assert m.verify() == [{"id": "a", "ok": False, "bad": ["model.bin"]}]
    assert not m.installed(m.assets[0])


def test_move_storage_moves_models_and_tools_and_saves_the_setting(local: Path, monkeypatch) -> None:
    monkeypatch.delenv("PANGO_MODELS_DIR", raising=False)
    old = local / "local" / "IcarusPango"
    (old / "models" / "x").mkdir(parents=True)
    (old / "models" / "x" / "f").write_text("1")
    (old / "tools" / "uv").mkdir(parents=True)
    m = manager.Manager([], storage=settings.storage_root, models=lambda: settings.storage_root() / "models",
                        state_file=local / "s.json", gpu=lambda: None)
    new = local / "d" / "Pango"
    m.move_storage(new)
    assert (new / "models" / "x" / "f").read_text() == "1"
    assert (new / "tools" / "uv").is_dir() and not (old / "models").exists()
    assert settings.load()["storageDir"] == str(new)
