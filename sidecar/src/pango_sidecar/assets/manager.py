# Icarus Pango addition — Apache-2.0
"""Downloads in the background while the app is in use.

Two files at most download at once, lowest `priority` first. What the user asked for is kept in
`<local>/downloads.json`, so a restart picks the queue back up and `fetch` resumes each partial file. A
network failure waits and tries again on its own; a refused or mismatched file stops with a reason. A
download that would leave less than 2 GB free doesn't start.
"""

from __future__ import annotations

import json
import logging
import shutil
import sys
import threading
import time
import urllib.error
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .. import settings
from ..pipeline import assets as game_cache
from ..protocol import SidecarError
from . import fetch, game_assets, hardware
from . import manifest as M

log = logging.getLogger("pango_sidecar")

STATE_NAME = "downloads.json"
RESERVE_BYTES = 2 * 1024**3
WORKERS = 2
OFFLINE_WAIT_S = (30.0, 60.0, 120.0, 300.0)
FILE_KINDS = ("whisper", "llm", "pyannote", "minimap")
TOKEN_HOSTS = {"huggingface": "huggingface.co"}


@dataclass
class Job:
    asset: M.Asset
    state: str = "queued"  # queued, downloading, paused, waiting, failed
    error: dict[str, str] | None = None
    not_before: float = 0.0
    offline: int = 0
    stop: str | None = None  # "pause" or "cancel" while downloading
    speed: float = 0.0
    window_start: float = 0.0
    window_bytes: int = 0
    files_done: int = 0
    files_total: int = 0


def _error(exc: SidecarError) -> dict[str, str]:
    return {"code": exc.code, "message": str(exc), "userMessage": exc.user_message}


class Manager:
    def __init__(self, assets: list[M.Asset] | None = None, *, storage: Callable[[], Path] = settings.storage_root,
                 models: Callable[[], Path] | None = None, cache: Callable[[], Path] = game_cache.assets_root,
                 state_file: Path | None = None, token: Callable[[], str | None] | None = None,
                 fetcher: Callable[..., Path] = fetch.fetch, game_fetch: Callable[..., dict] = game_assets.fetch,
                 gpu: Callable[[], hardware.Gpu | None] = hardware.gpu,
                 free_bytes: Callable[[Path], int] = hardware.free_bytes, clock: Callable[[], float] = time.monotonic,
                 which: Callable[[str], str | None] = shutil.which):
        self.assets = assets if assets is not None else M.load()
        self._storage = storage
        self._models = models or _models_root
        self._cache = cache
        self._state_file = state_file or settings.local_root() / STATE_NAME
        self._token = token or _hf_token
        self._fetch = fetcher
        self._game_fetch = game_fetch
        self._gpu = gpu
        self._card: hardware.Gpu | None = None
        self._card_read = False
        self._free = free_bytes
        self._clock = clock
        self._which = which
        self._jobs: dict[str, Job] = {}
        self._threads: list[threading.Thread] = []
        self._cv = threading.Condition()
        self._resumed = False
        self.on_installed: list[Callable[[M.Asset], None]] = []

    # Paths and checks

    def path(self, asset: M.Asset) -> Path | None:
        if asset.dir is None:
            return None
        head, _, rest = asset.dir.partition("/")
        if head == "models":
            return self._models() / rest
        if head == "tools":
            return self._storage() / "tools" / rest
        if head == "assets_cache":
            return self._cache()
        return self._storage() / asset.dir

    def on_path(self, asset: M.Asset) -> str | None:
        """For a tool: the copy already on PATH, which Pango uses instead of downloading its own."""
        if asset.kind != "tool" or not asset.exes:
            return None
        found = [self._which(exe) for exe in asset.exes]
        return found[0] if all(found) else None

    def installed(self, asset: M.Asset) -> bool:
        d = self.path(asset)
        if asset.kind == "env" or self.on_path(asset):
            return True
        if d is None or not d.is_dir():
            return False
        if asset.kind == "game-assets":
            return (d / "manifest.json").is_file() and game_cache.available(d)
        if asset.kind == "tool":
            exe = ".exe" if sys.platform == "win32" else ""
            return _read(d / ".verified") == asset.files[0].sha256 and all(
                (d / (name + exe)).is_file() for name in asset.exes)
        sizes = all((d / f.name).is_file() and (d / f.name).stat().st_size == f.size for f in asset.files)
        if asset.kind == "minimap":
            return sizes
        if asset.kind == "pyannote":
            try:
                stamp = json.loads(_read(d / ".verified") or "{}")
            except json.JSONDecodeError:
                return False
            return sizes and isinstance(stamp, dict) and stamp.get("revision") == asset.revision
        return sizes and _read(d / ".verified") == asset.revision

    def on_disk(self, asset: M.Asset) -> int:
        d = self.path(asset)
        if d is None or not d.is_dir() or asset.kind == "env":
            return 0
        if asset.kind == "game-assets":
            return sum(p.stat().st_size for p in d.rglob("*") if p.is_file())
        total = 0
        for f in asset.files:
            target = d / f.name
            if asset.kind == "tool":
                target = d / "_download" / f.name
            part = fetch.part_path(target)
            total += target.stat().st_size if target.is_file() else part.stat().st_size if part.is_file() else 0
        if asset.kind == "tool" and self.installed(asset):
            return sum(p.stat().st_size for p in d.iterdir() if p.is_file())
        return total

    def card(self) -> hardware.Gpu | None:
        if not self._card_read:
            self._card, self._card_read = self._gpu(), True
        return self._card

    def recommended(self) -> list[str]:
        """Per kind, the first asset suited to this PC's tier; the LLM follows the chosen family."""
        tier = hardware.tier_for(self.card())
        family = settings.load()["llmFamily"]
        picked: dict[str, str] = {}
        for a in self.assets:
            if tier not in a.gpu_tier or (a.kind == "llm" and a.family != family):
                continue
            if a.auth and not self._token():
                continue
            picked.setdefault(a.kind if a.kind in M.ALTERNATIVE_KINDS else a.id, a.id)
        return [a.id for a in self.assets if a.id in picked.values()]

    def pick(self, kind: str, family: str | None = None) -> M.Asset | None:
        """The installed asset of `kind` this PC should use, preferring the recommended one."""
        rec = set(self.recommended())
        mine = [a for a in self.assets if a.kind == kind and (family is None or a.family == family)]
        for a in sorted(mine, key=lambda a: a.id not in rec):
            if self.installed(a):
                return a
        return None

    # Queue

    def _wanted(self) -> dict[str, list[str]]:
        try:
            data = json.loads(self._state_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        return {"wanted": list(data.get("wanted", [])), "paused": list(data.get("paused", []))}

    def _save(self, wanted: list[str], paused: list[str]) -> None:
        self._state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._state_file.with_suffix(".json.partial")
        tmp.write_text(json.dumps({"wanted": wanted, "paused": paused}, indent=1), encoding="utf-8")
        tmp.replace(self._state_file)

    def _remember(self, add: list[str] = (), drop: list[str] = (), pause: list[str] = (),
                  unpause: list[str] = ()) -> None:
        s = self._wanted()
        wanted = [i for i in s["wanted"] if i not in drop] + [i for i in add if i not in s["wanted"]]
        paused = [i for i in s["paused"] if i not in unpause and i not in drop] + [
            i for i in pause if i not in s["paused"]]
        self._save(wanted, paused)

    def resume_saved(self) -> None:
        """Once per process: put back what was wanted and not paused, when auto-download is on."""
        if self._resumed:
            return
        self._resumed = True
        s = self._wanted()
        with self._cv:
            for asset_id in s["wanted"]:
                asset = self._find(asset_id)
                if asset is None or self.installed(asset):
                    continue
                paused = asset_id in s["paused"]
                if paused or settings.load()["autoDownload"]:
                    self._jobs.setdefault(asset_id, Job(asset, state="paused" if paused else "queued"))
            self._wake()

    def download(self, ids: list[str] | None = None) -> list[str]:
        """Queue `ids` (default: what's recommended for this PC). Returns the ids that were queued."""
        self.resume_saved()
        chosen = self.recommended() if ids is None else ids
        queued = []
        with self._cv:
            for asset_id in chosen:
                asset = self._find(asset_id)
                if asset is None:
                    raise SidecarError("BAD_PARAMS", f"unknown asset {asset_id!r}", "That download isn't known.")
                if self.installed(asset) or not asset.downloadable and asset.kind != "game-assets":
                    continue
                if asset.auth and not self._token():
                    continue
                job = self._jobs.get(asset_id)
                if job is None or job.state in ("failed", "paused"):
                    self._jobs[asset_id] = Job(asset)
                queued.append(asset_id)
            self._remember(add=queued, unpause=queued)
            self._wake()
        return queued

    def pause(self, asset_id: str) -> None:
        with self._cv:
            job = self._jobs.get(asset_id)
            if job is None:
                return
            if job.state == "downloading":
                job.stop = "pause"
            else:
                job.state = "paused"
            self._remember(pause=[asset_id])

    def resume(self, asset_id: str) -> None:
        with self._cv:
            job = self._jobs.get(asset_id)
            if job is not None and job.state in ("paused", "failed", "waiting"):
                job.state, job.stop, job.error, job.not_before = "queued", None, None, 0.0
            self._remember(unpause=[asset_id])
            self._wake()

    def cancel(self, asset_id: str) -> None:
        with self._cv:
            job = self._jobs.get(asset_id)
            if job is not None and job.state == "downloading":
                job.stop = "cancel"
            else:
                self._jobs.pop(asset_id, None)
                asset = self._find(asset_id)
                if asset is not None:
                    self._drop_parts(asset)
            self._remember(drop=[asset_id])

    def active(self) -> bool:
        with self._cv:
            return any(j.state in ("queued", "downloading", "waiting") for j in self._jobs.values())

    def wait_idle(self, poll_s: float = 0.5, on_tick: Callable[[], None] = lambda: None) -> None:
        while self.active():
            on_tick()
            time.sleep(poll_s)

    # Status

    def status(self) -> dict[str, Any]:
        self.resume_saved()
        storage = self._storage()
        rec = set(self.recommended())
        rows = []
        for a in self.assets:
            installed = self.installed(a)
            with self._cv:
                job = self._jobs.get(a.id)
                state = job.state if job else None
                error, speed = (job.error, job.speed) if job else (None, 0.0)
                files = (job.files_done, job.files_total) if job else (0, 0)
            if installed and state not in ("downloading",):
                state = "installed"
            elif state is None:
                state = ("unavailable" if not a.downloadable and a.kind not in ("game-assets", "env")
                         else "needs_token" if a.auth and not self._token() else "idle")
            disk = self.on_disk(a)
            done = disk if a.kind != "game-assets" else (files[0] / files[1] * a.size if files[1] else 0)
            rows.append({
                "id": a.id, "title": a.title, "kind": a.kind, "family": a.family, "licence": a.licence,
                "priority": a.priority, "requiredFor": list(a.required_for), "gpuTier": list(a.gpu_tier),
                "bytes": a.size, "doneBytes": min(done, a.size) if a.size else 0, "onDiskBytes": disk,
                "speed": round(speed), "etaS": round((a.size - done) / speed) if speed > 0 and a.size else None,
                "filesDone": files[0], "filesTotal": files[1], "state": state, "installed": installed,
                "recommended": a.id in rec, "downloadable": a.downloadable or a.kind == "game-assets",
                "auth": a.auth, "note": a.note, "error": error,
                "path": self.on_path(a) or str(self.path(a) or ""),
            })
        return {"assets": rows, "hardware": hardware.describe(self.card(), storage), "settings": settings.load(),
                "recommended": [r["id"] for r in rows if r["recommended"]], "active": self.active(),
                "storageBytes": sum(r["onDiskBytes"] for r in rows if r["kind"] != "env")}

    # Verify and move

    def verify(self, ids: list[str] | None = None, on_progress: Callable[[float, str], None] = lambda _p, _m: None
               ) -> list[dict[str, Any]]:
        """Re-hash installed files against their pins. A broken asset loses its stamp so it reads as missing."""
        targets = [a for a in self.assets if (ids is None or a.id in ids) and a.kind in (*FILE_KINDS, "tool")
                   and self.installed(a)]
        total = sum(a.size for a in targets) or 1
        seen = 0
        out = []
        for a in targets:
            d = self.path(a)
            bad = []
            for f in a.files if a.kind != "tool" else ():
                path = d / f.name
                on_progress(seen / total, f"Checking {a.title}")
                ok = path.is_file() and path.stat().st_size == f.size and (
                    f.sha256 is None or fetch.sha256_of(path).hexdigest() == f.sha256)
                seen += f.size
                if not ok:
                    bad.append(f.name)
            if a.kind == "tool":
                seen += a.size
                if not any(d.glob("*.exe")):
                    bad.append("*.exe")
            if bad:
                (d / ".verified").unlink(missing_ok=True)
                for name in bad:
                    (d / name).unlink(missing_ok=True)
            out.append({"id": a.id, "ok": not bad, "bad": bad})
        on_progress(1.0, "Checked")
        return out

    def move_storage(self, new_root: Path, on_progress: Callable[[float, str], None] = lambda _p, _m: None) -> Path:
        """Move models and tools to `new_root`, then point settings there. Downloads must be paused first."""
        if self.active():
            raise SidecarError("BUSY", "downloads are running", "Pause the downloads before moving them.")
        old_root = self._storage()
        new_root = Path(new_root)
        if new_root.resolve() == old_root.resolve():
            return new_root
        new_root.mkdir(parents=True, exist_ok=True)
        names = ("tools",) if _models_env() else ("models", "tools")
        moves = [(old_root / n, new_root / n) for n in names if (old_root / n).is_dir()]
        for i, (src, dst) in enumerate(moves):
            on_progress(i / max(len(moves), 1), f"Moving {src.name}")
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                for child in src.iterdir():
                    if not (dst / child.name).exists():
                        shutil.move(str(child), str(dst / child.name))
            else:
                shutil.move(str(src), str(dst))
        settings.save({"storageDir": str(new_root)})
        on_progress(1.0, "Moved")
        return new_root

    # Workers

    def _find(self, asset_id: str) -> M.Asset | None:
        return next((a for a in self.assets if a.id == asset_id), None)

    def _wake(self) -> None:
        while len(self._threads) < WORKERS and any(j.state in ("queued", "waiting") for j in self._jobs.values()):
            t = threading.Thread(target=self._work, name=f"assets-{len(self._threads)}", daemon=True)
            self._threads.append(t)
            t.start()
        self._cv.notify_all()

    def _next(self) -> Job | None:
        """Under the lock: the queued job to start now, sleeping until a waiting one is due."""
        while True:
            now = self._clock()
            ready = [j for j in self._jobs.values() if j.state == "queued"
                     or j.state == "waiting" and j.not_before <= now]
            if ready:
                job = min(ready, key=lambda j: (j.asset.priority, j.asset.id))
                job.state, job.stop, job.error = "downloading", None, None
                return job
            pending = [j.not_before for j in self._jobs.values() if j.state == "waiting"]
            if not pending:
                return None
            self._cv.wait(timeout=max(0.05, min(pending) - now))

    def _work(self) -> None:
        me = threading.current_thread()
        while True:
            with self._cv:
                job = self._next()
                if job is None:
                    if me in self._threads:
                        self._threads.remove(me)
                    return
            try:
                self._install(job)
            except fetch.Paused:
                with self._cv:
                    if job.stop == "cancel":
                        self._jobs.pop(job.asset.id, None)
                        self._drop_parts(job.asset)
                    else:
                        job.state = "paused"
                continue
            except fetch.Offline as exc:
                with self._cv:
                    job.state, job.error = "waiting", _error(exc)
                    job.not_before = self._clock() + OFFLINE_WAIT_S[min(job.offline, len(OFFLINE_WAIT_S) - 1)]
                    job.offline += 1
                    job.speed = 0.0
                    self._cv.notify_all()
                continue
            except SidecarError as exc:
                with self._cv:
                    job.state, job.error, job.speed = "failed", _error(exc), 0.0
                continue
            except OSError as exc:
                with self._cv:
                    job.state, job.speed = "failed", 0.0
                    job.error = {"code": "DISK", "message": f"{type(exc).__name__}: {exc}",
                                 "userMessage": "Pango couldn't write the download to disk."}
                continue
            with self._cv:
                self._jobs.pop(job.asset.id, None)
                self._cv.notify_all()
            for listener in list(self.on_installed):
                try:
                    listener(job.asset)
                except Exception:  # a listener must not stop the download queue
                    log.exception("installed listener failed for %s", job.asset.id)

    def _install(self, job: Job) -> None:
        asset = job.asset
        d = self.path(asset)
        if d is None:
            return
        remaining = asset.size - self.on_disk(asset)
        free = self._free(d)
        if asset.size and free - remaining < RESERVE_BYTES:
            gb = (remaining + RESERVE_BYTES - free) / 1024**3
            raise SidecarError("LOW_DISK", f"{free} bytes free, {remaining} needed plus the reserve",
                               f"Not enough disk space for {asset.title}. Free {gb:.1f} GB, or pick another "
                               "storage folder in Downloads.")
        job.window_start = self._clock()
        if asset.kind == "game-assets":
            try:
                self._game_fetch(d, on_file=lambda done, total: self._files(job, done, total),
                                 should_stop=lambda: job.stop is not None)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                raise fetch.Offline(type(exc).__name__) from exc
            return
        if asset.kind == "tool":
            self._install_tool(job, d)
            return
        d.mkdir(parents=True, exist_ok=True)
        (d / ".verified").unlink(missing_ok=True)
        token = self._token_for(asset)
        for f in asset.files:
            target = d / f.name
            if target.is_file() and target.stat().st_size == f.size:
                continue
            own_host = urlsplit(f.url or "").hostname == TOKEN_HOSTS.get(asset.auth or "")
            self._fetch(f, target, token=token if own_host else None, **self._hooks(job))
        if asset.kind == "pyannote":
            stamp = json.dumps({"revision": asset.revision, **{f.name: f.sha256 for f in asset.files}}, indent=1)
        else:
            stamp = asset.revision or ""
        (d / ".verified").write_text(stamp, encoding="utf-8")

    def _install_tool(self, job: Job, d: Path) -> None:
        spec = job.asset.files[0]
        archive = d / "_download" / spec.name
        if not archive.is_file():
            self._fetch(spec, archive, **self._hooks(job))
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                path = Path(info.filename)
                base = path.name
                keep = (path.stem in job.asset.exes and path.suffix.lower() in ("", ".exe")
                        or path.suffix.lower() == ".dll" or base.upper().startswith("LICENSE"))
                if info.is_dir() or not keep:
                    continue
                with z.open(info) as src, (d / base).open("wb") as dst:
                    shutil.copyfileobj(src, dst)
        (d / ".verified").write_text(spec.sha256 or "", encoding="utf-8")
        shutil.rmtree(d / "_download", ignore_errors=True)

    def _token_for(self, asset: M.Asset) -> str | None:
        if not asset.auth:
            return None
        token = self._token()
        if not token:
            raise SidecarError("NO_TOKEN", "no Hugging Face token", "Add a Hugging Face token to download this model.")
        return token

    def _hooks(self, job: Job) -> dict[str, Callable]:
        def sleep(seconds: float) -> None:
            end = self._clock() + seconds
            while job.stop is None and self._clock() < end:
                time.sleep(0.2)

        return {"on_bytes": lambda n: self._bytes(job, n), "should_stop": lambda: job.stop is not None,
                "sleep": sleep}

    def _bytes(self, job: Job, n: int) -> None:
        job.window_bytes += n
        now = self._clock()
        elapsed = now - job.window_start
        if elapsed >= 1.0:
            rate = job.window_bytes / elapsed
            job.speed = rate if job.speed == 0 else 0.7 * job.speed + 0.3 * rate
            job.window_start, job.window_bytes = now, 0
            job.offline = 0

    def _files(self, job: Job, done: int, total: int) -> None:
        job.files_done, job.files_total = done, total

    def _drop_parts(self, asset: M.Asset) -> None:
        d = self.path(asset)
        if d is None or not d.is_dir():
            return
        for f in asset.files:
            fetch.part_path(d / f.name).unlink(missing_ok=True)
        if asset.kind == "tool":
            shutil.rmtree(d / "_download", ignore_errors=True)


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _models_root() -> Path:
    from ..pipeline.asr import models_root

    return models_root()


def _models_env() -> bool:
    import os

    from ..pipeline.asr import MODELS_DIR_ENV

    return bool(os.environ.get(MODELS_DIR_ENV))


def _hf_token() -> str | None:
    from ..pipeline.diarize import read_token

    return read_token()


_SHARED: Manager | None = None
_SHARED_LOCK = threading.Lock()


def shared() -> Manager:
    global _SHARED
    with _SHARED_LOCK:
        if _SHARED is None:
            _SHARED = Manager()
        return _SHARED
