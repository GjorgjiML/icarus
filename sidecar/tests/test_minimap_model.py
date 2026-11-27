# Icarus Pango addition — Apache-2.0
"""The detector refuses to run when the file is missing or the hash is not the pin."""

import json

import pytest

from pango_sidecar.pipeline.minimap_model import PIN, load
from pango_sidecar.protocol import SidecarError


def test_a_missing_model_says_so(tmp_path):
    with pytest.raises(SidecarError) as caught:
        load(tmp_path)
    assert caught.value.code == "NO_MODEL"


def test_a_wrong_hash_is_refused(tmp_path):
    directory = tmp_path / "minimap" / f"{PIN['name']}-{PIN['version']}"
    directory.mkdir(parents=True)
    (directory / "model.onnx").write_bytes(b"not a model")
    (directory / "manifest.json").write_text(json.dumps({"sha256": "abc", "agents": []}), encoding="utf-8")
    with pytest.raises(SidecarError) as caught:
        load(tmp_path)
    assert caught.value.code == "MODEL_HASH"
