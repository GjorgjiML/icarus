# Icarus Pango addition — Apache-2.0
"""Write a `pango.icrp` the Icarus replay reader can open.

The container is the same one `native/replay` writes: magic ICRP, version 1, a JSON document padded to 8
bytes, then 24-byte movement records. Positions are Unreal centimetres. Subjects are `pango:<n>`. Ally is
Blue and enemy is Red. Fields the video cannot show, such as kills and economy, are left out.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

RECORD = struct.Struct("<ifffff")


def write_icrp(path: Path, document: dict, samples: list[dict]) -> None:
    """`samples` are dicts with subject, ms, x, y and optional z, yaw, pitch. Times are VOD milliseconds."""
    by_subject: dict[str, list[dict]] = {}
    for sample in samples:
        by_subject.setdefault(sample["subject"], []).append(sample)
    blob = bytearray()
    movement = {}
    for subject, rows in by_subject.items():
        rows.sort(key=lambda row: row["ms"])
        movement[subject] = {"offset": len(blob), "count": len(rows)}
        for row in rows:
            blob += RECORD.pack(
                int(row["ms"]), float(row["x"]), float(row["y"]), float(row.get("z", 0.0)),
                float(row.get("yaw", 0.0)), float(row.get("pitch", 0.0)),
            )
    document = {**document, "movement": movement}
    encoded = json.dumps(document, allow_nan=False, separators=(",", ":")).encode("utf-8")
    blob_start = (12 + len(encoded) + 7) & ~7
    out = bytearray(blob_start + len(blob))
    out[0:4] = b"ICRP"
    out[4:8] = struct.pack("<I", 1)
    out[8:12] = struct.pack("<I", len(encoded))
    out[12:12 + len(encoded)] = encoded
    out[blob_start:] = blob
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out)


def read_icrp(path: Path) -> tuple[dict, dict[str, list[tuple[int, float, float]]]]:
    """The JSON document and each subject's (ms, x, y) rows, sorted by time."""
    data = path.read_bytes()
    if data[:4] != b"ICRP":
        raise ValueError(f"{path.name} is not an ICRP file")
    length = struct.unpack("<I", data[8:12])[0]
    document = json.loads(data[12:12 + length].decode("utf-8"))
    blob = memoryview(data)[(12 + length + 7) & ~7:]
    samples: dict[str, list[tuple[int, float, float]]] = {}
    for subject, span in (document.get("movement") or {}).items():
        rows = []
        for k in range(int(span["count"])):
            ms, x, y, _z, _yaw, _pitch = RECORD.unpack_from(blob, (int(span["offset"]) + k * RECORD.size))
            rows.append((ms, x, y))
        samples[subject] = rows
    return document, samples
