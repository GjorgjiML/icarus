# Icarus Pango addition — Apache-2.0
"""Download one pinned file: resume with Range, check size and SHA-256, then rename into place.

The bytes land in `<target>.part`. A paused or interrupted download keeps that file and the next attempt asks
the server for the rest. Nothing is ever written to `<target>` until it matches its pin. A token, when one is
given, goes only to its own host: redirects to a CDN on another host drop the Authorization header.
"""

from __future__ import annotations

import hashlib
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from ..protocol import SidecarError
from .manifest import AssetFile

CHUNK = 1 << 20
USER_AGENT = "icarus-pango (local model download)"
TIMEOUT_S = 60
RETRIES = 4
BACKOFF_S = (2.0, 5.0, 15.0, 30.0)


class Paused(Exception):
    """The user paused or cancelled; the partial file stays unless the caller removes it."""


class Offline(SidecarError):
    def __init__(self, detail: str):
        super().__init__("OFFLINE", detail, "Can't reach the download server. Pango will retry on its own.")


class _SameHostAuth(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urlsplit(newurl).hostname != urlsplit(req.full_url).hostname:
            new.remove_header("Authorization")
        return new


_OPENER = urllib.request.build_opener(_SameHostAuth)


def part_path(target: Path) -> Path:
    return target.with_name(target.name + ".part")


def sha256_of(path: Path, digest=None):
    digest = digest or hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(CHUNK):
            digest.update(block)
    return digest


def _request(url: str, start: int, token: str | None) -> urllib.request.Request:
    headers = {"User-Agent": USER_AGENT}
    if start:
        headers["Range"] = f"bytes={start}-"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return urllib.request.Request(url, headers=headers)


def _http_error(spec: AssetFile, exc: urllib.error.HTTPError) -> SidecarError:
    host = urlsplit(spec.url or "").hostname
    if exc.code in (401, 403):
        return SidecarError("MODEL_GATED", f"{host} answered {exc.code} for {spec.name}",
                            "The server refused this download. The model may need its terms accepted "
                            "on its page, or a valid token.")
    if exc.code == 404:
        return SidecarError("NOT_FOUND", f"{host} answered 404 for {spec.name}",
                            "The file is no longer at its pinned address. Update Pango.")
    return Offline(f"{host} answered {exc.code} for {spec.name}")


def _stream(spec: AssetFile, part: Path, token: str | None, on_bytes: Callable[[int], None],
            should_stop: Callable[[], bool]) -> None:
    start = part.stat().st_size if part.is_file() else 0
    if start > spec.size:
        part.unlink()
        start = 0
    if start == spec.size:
        return
    try:
        with _OPENER.open(_request(spec.url, start, token), timeout=TIMEOUT_S) as r:
            if start and r.status != 206:
                start = 0  # the server ignored Range; take the whole file again
            with part.open("ab" if start else "wb") as out:
                while block := r.read(CHUNK):
                    out.write(block)
                    on_bytes(len(block))
                    if should_stop():
                        raise Paused()
    except urllib.error.HTTPError as exc:
        if exc.code == 416 and part.is_file():
            part.unlink()  # our partial file is longer than the server's; start over
            raise Offline(f"range not satisfiable for {spec.name}") from exc
        raise _http_error(spec, exc) from exc
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise Offline(f"{type(exc).__name__} for {spec.name}") from exc


def fetch(spec: AssetFile, target: Path, *, token: str | None = None,
          on_bytes: Callable[[int], None] = lambda _n: None, should_stop: Callable[[], bool] = lambda: False,
          sleep: Callable[[float], None] = time.sleep) -> Path:
    """Returns `target` once it matches its pin. Network errors retry with backoff, then raise Offline."""
    if spec.url is None:
        raise SidecarError("NO_SOURCE", f"{spec.name} has no download address",
                           "This file isn't published yet, so Pango can't download it.")
    target.parent.mkdir(parents=True, exist_ok=True)
    part = part_path(target)
    mismatches = 0
    attempt = 0
    while True:
        try:
            _stream(spec, part, token, on_bytes, should_stop)
        except Offline:
            if attempt >= RETRIES:
                raise
            if should_stop():
                raise Paused() from None
            sleep(BACKOFF_S[min(attempt, len(BACKOFF_S) - 1)])
            attempt += 1
            continue
        size = part.stat().st_size
        if size == spec.size and (spec.sha256 is None or sha256_of(part).hexdigest() == spec.sha256):
            part.replace(target)
            return target
        part.unlink(missing_ok=True)
        mismatches += 1
        if mismatches > 1:
            raise SidecarError("CHECK_FAILED", f"{spec.name}: size {size} or SHA-256 doesn't match the pin",
                               "The download didn't match its checksum twice, so it was deleted.")
