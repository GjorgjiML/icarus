# Icarus Pango addition — Apache-2.0
"""Stage 9: write analysis.json into the analysis cache dir (SPEC.md section 5). Never writes into the Icarus library."""

from __future__ import annotations

import json
from pathlib import Path

from .models import SCHEMA_VERSION, Analysis

FILE_NAME = "analysis.json"


def write(analysis: Analysis, directory: Path) -> Path:
    """Atomic: the file is written beside its final name and swapped in, so a reader never sees half of it."""
    path = directory / FILE_NAME
    tmp = path.with_suffix(".json.partial")
    tmp.write_text(json.dumps(analysis.to_json(), ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
    return path


def read(directory: Path) -> Analysis | None:
    """The cached analysis, or None when there is none or it is from a newer major schema."""
    path = directory / FILE_NAME
    if not path.is_file():
        return None
    doc = json.loads(path.read_text(encoding="utf-8"))
    if int(doc.get("schemaVersion", 0)) > SCHEMA_VERSION:
        return None
    return Analysis.model_validate(doc)
