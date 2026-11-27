# Icarus Pango addition — Apache-2.0
"""Speaker labels. The download is a separate step from labelling, and labelling never fetches anything.

A line takes the speaker whose turn overlaps it the most. No overlap leaves the speaker empty.
Voice profiles stay under the local IcarusPango folder. The token file is read and never written to a log.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from ..protocol import SidecarError
from .ingest import analyses_root

SKIP_NO_TOKEN = (
    "Speaker labels were skipped. Diarization needs a Hugging Face token and an agreement "
    "to download the model. Neither is set, so lines stay unlabelled."
)
SKIP_NO_MODEL = (
    "A Hugging Face token is set, but the diarization model has not been downloaded. Lines stay unlabelled."
)
SKIP_NO_AUDIO = "Speaker labels were skipped because the comms audio file is missing."

REPO = "pyannote/speaker-diarization-community-1"
REVISION = "3533c8cf8e369892e6b79ff1bf80f7b0286a54ee"
MODEL_PAGE = "https://huggingface.co/pyannote/speaker-diarization-community-1"


@dataclass(frozen=True)
class _File:
    name: str
    size: int
    sha256: str | None


# config.yaml is small and its digest is recorded at download time. The weight files are pinned.
FILES = (
    _File("config.yaml", 444, "5ce2bfa9a938dc132cec1172592d65173cbb8f444ea1e4133f10f9391de155be"),
    _File("embedding/pytorch_model.bin", 26_646_242, "6f10ff60898a1d185fa22e1d11e0bfa8a92efec811f11bca48cb8cafebefd929"),
    _File("plda/plda.npz", 133_852, "9b77bcd840692710dd3496f62ecfeed8d8e5f002fd991b785079b244eab7d255"),
    _File("plda/xvec_transform.npz", 134_376, "325f1ce8e48f7e55e9c8aa47e05d2766b7c48c4b25b8de8dd751e7a4cc5fbe8f"),
    _File("segmentation/pytorch_model.bin", 5_906_507, "7ad24338d844fb95985486eb1a464e32d229f6d7a03c9abe60f978bacf3f816e"),
)


def local_root() -> Path:
    """The folder Forget voices deletes, and the folder the token file lives in."""
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "IcarusPango"
    base = os.environ.get("HOME") or os.environ.get("USERPROFILE") or "."
    return Path(base) / ".local" / "share" / "IcarusPango"


def models_root() -> Path:
    env = os.environ.get("PANGO_MODELS_DIR")
    return Path(env) if env else analyses_root().parent / "models"


def model_dir() -> Path:
    return models_root() / "pyannote-speaker-diarization-community-1"


def voices_dir() -> Path:
    return local_root() / "voices"


def token_file() -> Path:
    return local_root() / "hf_token"


def read_token() -> str | None:
    for key in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"):
        value = os.environ.get(key)
        if value and value.strip():
            return value.strip()
    path = token_file()
    if path.is_file():
        text = path.read_text(encoding="utf-8").strip()
        if text:
            return text
    return None


def token_present() -> bool:
    return read_token() is not None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _stamp() -> dict[str, str]:
    path = model_dir() / ".verified"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def model_present() -> bool:
    root = model_dir()
    recorded = _stamp()
    if not recorded:
        return False
    for spec in FILES:
        path = root / spec.name
        if not path.is_file() or path.stat().st_size != spec.size:
            return False
        expected = spec.sha256 or recorded.get(spec.name)
        if not expected or _sha256(path) != expected:
            return False
    return recorded.get("revision") == REVISION


def download_model(ctx: Any | None = None) -> Path:
    """Fetch the pinned pipeline after the caller has already decided to download. label() does not call this."""
    token = read_token()
    if not token:
        raise SidecarError(
            "NO_TOKEN",
            "no Hugging Face token",
            "Add a Hugging Face token before downloading the speaker model.",
        )
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HUB_OFFLINE"] = "0"
    from huggingface_hub import hf_hub_download
    from huggingface_hub.errors import GatedRepoError

    root = model_dir()
    root.mkdir(parents=True, exist_ok=True)
    (root / ".verified").unlink(missing_ok=True)
    digests: dict[str, str] = {}
    try:
        for index, spec in enumerate(FILES):
            if ctx is not None:
                ctx.check_cancelled()
                ctx.progress("model", index / len(FILES), "Downloading the speaker model")
            target = root / spec.name
            try:
                hf_hub_download(
                    repo_id=REPO,
                    filename=spec.name,
                    revision=REVISION,
                    token=token,
                    local_dir=str(root),
                )
            except GatedRepoError as exc:
                target.unlink(missing_ok=True)
                raise SidecarError(
                    "MODEL_GATED",
                    "the speaker model is gated",
                    f"Open {MODEL_PAGE} and accept the model terms, then retry the download.",
                ) from exc
            except Exception as exc:  # hub errors are not one type, and the text can contain the request
                target.unlink(missing_ok=True)
                raise SidecarError(
                    "MODEL_DOWNLOAD_FAILED",
                    type(exc).__name__,
                    "The speaker model could not be downloaded. Check the connection and retry.",
                ) from exc
            if not target.is_file() or target.stat().st_size != spec.size or (
                spec.sha256 and _sha256(target) != spec.sha256
            ):
                target.unlink(missing_ok=True)
                raise SidecarError(
                    "MODEL_CHECK_FAILED",
                    f"{spec.name} failed the size or SHA-256 check",
                    "The downloaded speaker model did not match its checksum, so it was deleted.",
                )
            digests[spec.name] = spec.sha256 or _sha256(target)
    finally:
        os.environ["HF_HUB_OFFLINE"] = "1"
    (root / ".verified").write_text(
        json.dumps({"revision": REVISION, **digests}),
        encoding="utf-8",
    )
    return root


def _field(segment: Any, key: str) -> Any:
    if isinstance(segment, dict):
        return segment.get(key)
    return getattr(segment, key)


def _set_speaker(segment: Any, speaker: str | None) -> None:
    if isinstance(segment, dict):
        segment["speaker"] = speaker
    else:
        segment.speaker = speaker


def assign_speakers(segments: list, turns: list[dict]) -> list:
    """Set speaker from the turn with the largest overlap. Turns use startMs, endMs, speaker."""
    for segment in segments:
        best = None
        best_overlap = 0
        start = int(_field(segment, "vodStartMs"))
        end = int(_field(segment, "vodEndMs"))
        for turn in turns:
            overlap = min(end, int(turn["endMs"])) - max(start, int(turn["startMs"]))
            if overlap > best_overlap:
                best = str(turn["speaker"])
                best_overlap = overlap
        _set_speaker(segment, best)
    return segments


def cosine(a: list[float] | np.ndarray, b: list[float] | np.ndarray) -> float:
    left = np.asarray(a, dtype=np.float64)
    right = np.asarray(b, dtype=np.float64)
    denom = float(np.linalg.norm(left) * np.linalg.norm(right))
    if denom < 1e-12:
        return 0.0
    return float(np.dot(left, right) / denom)


def pairwise(vectors: list[list[float]]) -> list[float]:
    scores = []
    for i in range(len(vectors)):
        for j in range(i + 1, len(vectors)):
            scores.append(cosine(vectors[i], vectors[j]))
    return scores


def separating_threshold(within: list[float], between: list[float]) -> float | None:
    """Midpoint when the closest same-speaker pair still beats the closest different-speaker pair."""
    if len(within) < 1 or len(between) < 1:
        return None
    low = min(within)
    high = max(between)
    if low <= high:
        return None
    return (low + high) / 2


def _profiles_path() -> Path:
    return voices_dir() / "profiles.json"


def _threshold_path() -> Path:
    return voices_dir() / "threshold.json"


def load_profiles() -> list[dict]:
    path = _profiles_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    speakers = data.get("speakers") if isinstance(data, dict) else None
    return list(speakers) if isinstance(speakers, list) else []


def load_threshold() -> float | None:
    path = _threshold_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    value = data.get("value") if isinstance(data, dict) else None
    return float(value) if isinstance(value, (int, float)) else None


def _save_profiles(speakers: list[dict]) -> None:
    folder = voices_dir()
    folder.mkdir(parents=True, exist_ok=True)
    _profiles_path().write_text(json.dumps({"speakers": speakers}), encoding="utf-8")


def _save_threshold(payload: dict) -> None:
    folder = voices_dir()
    folder.mkdir(parents=True, exist_ok=True)
    _threshold_path().write_text(json.dumps(payload), encoding="utf-8")


def _next_label(profiles: list[dict]) -> int:
    highest = 0
    for profile in profiles:
        label = str(profile.get("label", ""))
        if label.startswith("Speaker "):
            try:
                highest = max(highest, int(label.split()[-1]))
            except ValueError:
                continue
    return highest + 1


def _mean(old: list[float], new: list[float], count: int) -> list[float]:
    left = np.asarray(old, dtype=np.float64)
    right = np.asarray(new, dtype=np.float64)
    return ((left * count + right) / (count + 1)).tolist()


def match_speakers(
    found: list[dict], profiles: list[dict], threshold: float | None
) -> tuple[dict[str, str], list[dict]]:
    """Map raw cluster ids onto stable Speaker N labels. A match has to clear the saved threshold."""
    profiles = [dict(row) for row in profiles]
    mapping: dict[str, str] = {}
    used: set[int] = set()
    if threshold is not None and profiles:
        pairs = []
        for item in found:
            for index, profile in enumerate(profiles):
                pairs.append((cosine(item["embedding"], profile["embedding"]), item["raw"], index))
        pairs.sort(key=lambda row: row[0], reverse=True)
        taken: set[str] = set()
        for score, raw, index in pairs:
            if score < threshold or raw in taken or index in used:
                continue
            taken.add(raw)
            used.add(index)
            mapping[raw] = str(profiles[index]["label"])
            count = int(profiles[index].get("count") or 1)
            profiles[index]["embedding"] = _mean(profiles[index]["embedding"], item["embedding"], count)
            profiles[index]["count"] = count + 1
    number = _next_label(profiles)
    for item in found:
        raw = item["raw"]
        if raw in mapping:
            continue
        label = f"Speaker {number}"
        number += 1
        mapping[raw] = label
        profiles.append({"id": f"speaker-{number - 1}", "label": label, "embedding": item["embedding"], "count": 1})
    return mapping, profiles


def cluster_scores(speakers: list[dict]) -> tuple[list[float], list[float]]:
    """Same-cluster scores are the median of each crop against its centroid.

    A cluster whose crops miss its own centroid is left out. Different-cluster scores are
    the centroids against each other. One bad crop then cannot close a gap the other
    clusters still show.
    """
    centroids = [row["embedding"] for row in speakers if row.get("embedding")]
    between = pairwise(centroids)
    ceiling = max(between) if between else 1.0
    within: list[float] = []
    for row in speakers:
        centroid = row.get("embedding")
        turns = [turn for turn in (row.get("turnEmbeddings") or []) if turn]
        if not centroid or len(turns) < 2:
            continue
        mid = float(np.median([cosine(turn, centroid) for turn in turns]))
        if mid > ceiling:
            within.append(mid)
    return within, between


def _run_worker(wav: Path, ctx: Any | None) -> dict:
    fd, name = tempfile.mkstemp(prefix="pango-diarize-", suffix=".json")
    os.close(fd)
    out = Path(name)
    env = os.environ.copy()
    env["PYANNOTE_METRICS_ENABLED"] = "0"
    env["OTEL_SDK_DISABLED"] = "true"
    env["HF_HUB_OFFLINE"] = "1"
    env["HF_HUB_DISABLE_TELEMETRY"] = "1"
    env.pop("HF_TOKEN", None)
    env.pop("HUGGING_FACE_HUB_TOKEN", None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "pango_sidecar.workers.diarize", str(wav), str(out), str(model_dir())],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    notes: list[str] = []
    try:
        assert proc.stderr is not None
        while proc.poll() is None:
            if ctx is not None and ctx.cancelled:
                proc.kill()
                proc.wait()
                ctx.check_cancelled()
            line = proc.stderr.readline()
            if not line:
                continue
            text = line.strip()
            if text.startswith("progress "):
                if ctx is not None:
                    ctx.progress("asr", 0.95, text.removeprefix("progress ").strip() or "Separating speakers")
            elif text and "hf_" not in text.lower():
                notes.append(text[-300:])
                del notes[:-8]
        # Drain the rest of stderr after exit.
        rest = proc.stderr.read() or ""
        for line in rest.splitlines():
            text = line.strip()
            if text and "hf_" not in text.lower() and not text.startswith("progress "):
                notes.append(text[-300:])
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    if proc.returncode != 0 or not out.is_file():
        out.unlink(missing_ok=True)
        detail = notes[-1] if notes else f"exit {proc.returncode}"
        raise SidecarError(
            "DIARIZE_FAILED",
            detail,
            "Speaker labels failed, so the lines stay unlabelled.",
        )
    try:
        return json.loads(out.read_text(encoding="utf-8"))
    finally:
        out.unlink(missing_ok=True)


def label(segments: list, wav: Path | None = None, ctx: Any | None = None) -> tuple[list, str | None, dict]:
    """Returns the segments, a warning or None, and a small status dict for the transcript.

    This function does not download. A missing token or a missing checked model leaves every speaker empty.
    """
    if not token_present():
        return segments, SKIP_NO_TOKEN, {"status": "skipped", "reason": "no-token"}
    if not model_present():
        return segments, SKIP_NO_MODEL, {"status": "skipped", "reason": "no-model"}
    if wav is None or not Path(wav).is_file():
        return segments, SKIP_NO_AUDIO, {"status": "skipped", "reason": "no-audio"}
    if ctx is not None:
        ctx.progress("asr", 0.9, "Separating speakers")
    try:
        data = _run_worker(Path(wav), ctx)
    except SidecarError as exc:
        return segments, exc.user_message, {"status": "skipped", "reason": "failed"}
    found = [row for row in data.get("speakers") or [] if row.get("embedding")]
    within, between = cluster_scores(found)
    measured = separating_threshold(within, between)
    saved = load_threshold()
    if saved is None and measured is not None:
        saved = measured
        _save_threshold(
            {
                "value": measured,
                "withinMin": min(within),
                "betweenMax": max(between),
                "withinCount": len(within),
                "betweenCount": len(between),
            }
        )
    existing = {str(row.get("label")) for row in load_profiles()}
    mapping, profiles = match_speakers(found, load_profiles(), saved)
    if profiles:
        _save_profiles(profiles)
    matched = sorted({name for name in mapping.values() if name in existing})
    fresh = sorted({name for name in mapping.values() if name not in existing})
    turns = []
    seconds: dict[str, float] = {}
    for turn in data.get("turns") or []:
        label_name = mapping.get(str(turn.get("speaker")))
        if not label_name:
            continue
        start = int(turn["startMs"])
        end = int(turn["endMs"])
        turns.append({"startMs": start, "endMs": end, "speaker": label_name})
        seconds[label_name] = seconds.get(label_name, 0.0) + max(0, end - start) / 1000
    assign_speakers(segments, turns)
    return segments, None, {
        "status": "ok",
        "reason": None,
        "model": REPO,
        "revision": REVISION,
        "device": data.get("device"),
        "threshold": saved,
        "withinMin": min(within) if within else None,
        "betweenMax": max(between) if between else None,
        "matched": matched,
        "new": fresh,
        "speakers": [{"label": name, "seconds": round(seconds[name], 1)} for name in sorted(seconds)],
    }
