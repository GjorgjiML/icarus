# Icarus Pango addition — Apache-2.0
"""The writer matches the layout the Dart reader expects: magic, version, padded JSON, 24-byte records."""

import json
import struct

from pango_sidecar.pipeline.icrp_writer import write_icrp


def test_round_trip_of_one_track(tmp_path):
    path = tmp_path / "pango.icrp"
    write_icrp(
        path,
        {
            "decoder": {"name": "pango", "version": "0.1.0"},
            "match": {
                "id": "vod",
                "mapPath": "/Game/Maps/Triad/Triad",
                "build": "pango",
                "durationMs": 1000,
            },
            "players": [{"subject": "pango:0", "agentId": "abc", "team": "Blue"}],
            "rounds": [{"index": 0, "startMs": 0, "combatStartMs": 200, "endMs": 1000, "attackingTeam": "Blue"}],
            "quality": {"transformVerified": False, "decodeErrors": 0},
        },
        [
            {"subject": "pango:0", "ms": 200, "x": 10.5, "y": -3.0},
            {"subject": "pango:0", "ms": 300, "x": 12.0, "y": -3.5, "yaw": 90.0},
        ],
    )
    data = path.read_bytes()
    assert data[:4] == b"ICRP"
    version, length = struct.unpack_from("<II", data, 4)
    assert version == 1
    document = json.loads(data[12:12 + length])
    assert document["movement"]["pango:0"] == {"offset": 0, "count": 2}
    assert isinstance(document["match"]["durationMs"], int)
    blob_start = (12 + length + 7) & ~7
    ms, x, y, z, yaw, pitch = struct.unpack_from("<ifffff", data, blob_start)
    assert (ms, round(x, 1), round(y, 1), z, yaw, pitch) == (200, 10.5, -3.0, 0.0, 0.0, 0.0)
