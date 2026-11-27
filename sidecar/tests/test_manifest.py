# Icarus Pango addition — Apache-2.0
"""assets/manifest.json must pin the same files the code checks, so a download is never rejected on arrival."""

from __future__ import annotations

import re
from pathlib import Path

from pango_sidecar.assets import manifest as M
from pango_sidecar.pipeline import asr, diarize, minimap_model

REPO = Path(__file__).resolve().parents[2]
ASSETS = M.load(REPO / "assets" / "manifest.json")
PINNED_URL = re.compile(r"^https://huggingface\.co/[^/]+/[^/]+/resolve/[0-9a-f]{40}/")


def _by_id(asset_id: str) -> M.Asset:
    return M.by_id(ASSETS, asset_id)


def test_whisper_entries_match_asr_pins() -> None:
    for name, spec in asr.MODELS.items():
        a = _by_id(f"whisper-{name}")
        assert a.revision == spec.revision
        assert a.dir == f"models/{asr.model_dir(spec, Path('x')).name}"
        assert [(f.name, f.size, f.sha256) for f in a.files] == [(f.name, f.size, f.sha256) for f in spec.files]
        for f in a.files:
            assert f.url == f"https://huggingface.co/{spec.repo}/resolve/{spec.revision}/{f.name}"


def test_pyannote_entry_matches_diarize_pins() -> None:
    a = _by_id("pyannote-community-1")
    assert a.revision == diarize.REVISION
    assert a.auth == "huggingface"
    assert [(f.name, f.size, f.sha256) for f in a.files] == [(f.name, f.size, f.sha256) for f in diarize.FILES]
    for f in a.files:
        assert f.url == f"https://huggingface.co/{diarize.REPO}/resolve/{diarize.REVISION}/{f.name}"


def test_minimap_entry_matches_the_detector_pin() -> None:
    a = _by_id("minimap-centernet")
    onnx = next(f for f in a.files if f.name == "model.onnx")
    assert onnx.sha256 == minimap_model.PIN["sha256"]
    assert a.dir == f"models/minimap/{minimap_model.PIN['name']}-{minimap_model.PIN['version']}"
    assert not a.downloadable


def test_ffmpeg_entry_matches_the_build_script() -> None:
    script = (REPO / "scripts" / "fetch_ffmpeg.ps1").read_text(encoding="utf-8")
    url = re.search(r'\$FfmpegUrl = "([^"]+)"', script).group(1)
    sha = re.search(r'\$FfmpegSha256 = "([^"]+)"', script).group(1)
    f = _by_id("ffmpeg").files[0]
    assert (f.url, f.sha256) == (url, sha)
    assert "lgpl" in f.name


def test_every_download_is_pinned_and_large_files_are_hashed() -> None:
    for a in ASSETS:
        for f in a.files:
            assert f.size > 0, (a.id, f.name)
            if f.url is None:
                continue
            assert f.url.startswith("https://"), (a.id, f.name)
            if "huggingface.co" in f.url:
                assert PINNED_URL.match(f.url), (a.id, f.url)
            if f.size > 10 * 1024**2 or a.kind in ("tool", "llm"):
                assert f.sha256 and re.fullmatch(r"[0-9a-f]{64}", f.sha256), (a.id, f.name)


def test_licences_tiers_and_priority_order() -> None:
    # uv, then the Python packages, then ffmpeg, Whisper, the LLM, the detector, then extras.
    order = {"tool": {0, 2}, "env": {1}, "whisper": {3}, "llm": {4}, "minimap": {5}, "pyannote": {6},
             "game-assets": {6}}
    for a in ASSETS:
        assert a.licence
        assert "GPL" not in a.licence.replace("LGPL", ""), a.id
        assert a.gpu_tier and set(a.gpu_tier) <= set(M.TIERS), a.id
        assert a.priority in order[a.kind], a.id
    assert [a.priority for a in ASSETS] == sorted(a.priority for a in ASSETS)
    for kind in M.ALTERNATIVE_KINDS:
        for tier in M.TIERS:
            assert any(tier in a.gpu_tier for a in ASSETS if a.kind == kind), (kind, tier)
    for family in ("qwen", "llama"):
        for tier in M.TIERS:
            assert any(tier in a.gpu_tier for a in ASSETS if a.kind == "llm" and a.family == family), (family, tier)


def test_the_bundled_manifest_is_the_one_the_code_reads() -> None:
    assert M.manifest_path() == REPO / "assets" / "manifest.json"
