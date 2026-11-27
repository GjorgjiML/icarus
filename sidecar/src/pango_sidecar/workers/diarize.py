# Icarus Pango addition — Apache-2.0
"""Run speaker diarization in its own process, after ASR has released the GPU.

Telemetry is forced off before pyannote is imported. The model is loaded from the local folder.
Nothing in this process reads or prints the Hugging Face token.
"""

from __future__ import annotations

import json
import os
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore", module=r"pyannote\.audio\.core\.io")

os.environ["PYANNOTE_METRICS_ENABLED"] = "0"
os.environ["OTEL_SDK_DISABLED"] = "true"
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"


def _note(message: str) -> None:
    print(f"progress {message}", file=sys.stderr, flush=True)


def _turns(annotation) -> list[dict]:
    rows = []
    tracks = getattr(annotation, "itertracks", None)
    if tracks is None:
        for turn, speaker in annotation:
            rows.append(_row(turn, speaker))
        return rows
    for turn, _, speaker in annotation.itertracks(yield_label=True):
        rows.append(_row(turn, speaker))
    return rows


def _row(turn, speaker: str) -> dict:
    return {
        "startMs": round(float(turn.start) * 1000),
        "endMs": round(float(turn.end) * 1000),
        "speaker": str(speaker),
    }


def _audio(path: str) -> dict:
    """16-bit WAV as a waveform dict. torchcodec cannot load FFmpeg 8, which is what this machine has."""
    import wave

    import numpy as np
    import torch

    with wave.open(path, "rb") as handle:
        rate = handle.getframerate()
        channels = handle.getnchannels()
        frames = handle.readframes(handle.getnframes())
    samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return {"waveform": torch.from_numpy(samples).unsqueeze(0), "sample_rate": rate}


def _vector(value) -> list[float] | None:
    if value is None:
        return None
    try:
        import numpy as np
    except ImportError:
        return None
    array = np.asarray(value, dtype=np.float64).reshape(-1)
    if array.size == 0:
        return None
    return array.tolist()


def _turn_embeddings(pipeline, audio: dict, annotation, speaker: str) -> list[list[float]]:
    """A few long turns, so the parent can compare same-speaker and different-speaker scores."""
    embedder = getattr(pipeline, "_embedding", None)
    if embedder is None or annotation is None:
        return []
    wave = audio["waveform"]
    rate = int(audio["sample_rate"])
    chosen = []
    for turn, _, label in annotation.itertracks(yield_label=True):
        if str(label) == speaker and float(turn.end) - float(turn.start) >= 1.0:
            chosen.append(turn)
    chosen.sort(key=lambda turn: float(turn.end) - float(turn.start), reverse=True)
    vectors = []
    for turn in chosen[:6]:
        start = max(0, int(float(turn.start) * rate))
        end = min(int(wave.shape[-1]), int(float(turn.end) * rate))
        if end - start < rate:
            continue
        chunk = wave[:, start:end].unsqueeze(0)
        cropped = None
        try:
            cropped = embedder(chunk)
        except Exception as exc:  # noqa: BLE001  # one bad crop should not drop the whole file
            print(f"crop skipped: {type(exc).__name__}", file=sys.stderr)
        vector = _vector(cropped[0] if getattr(cropped, "ndim", 0) == 2 else cropped)
        if vector is not None:
            vectors.append(vector)
    return vectors


def _device():
    import torch

    if torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("cpu")


def run(wav: str, model: str) -> dict:
    import torch
    from pyannote.audio import Pipeline

    audio = _audio(wav)
    _note("Loading the speaker model")
    pipeline = Pipeline.from_pretrained(model)
    # Keep the published batch of 32. The worker drops to CPU if that runs out of GPU memory.
    device = _device()
    try:
        pipeline.to(device)
    except Exception:  # noqa: BLE001  # a GPU move falls back to the CPU the pipeline already loaded
        device = torch.device("cpu")
        pipeline.to(device)
    _note(f"Separating speakers on {device.type}")

    def hook(step, *_args, **_kwargs):
        _note(str(step).replace("_", " "))

    try:
        output = pipeline(audio, hook=hook)
    except RuntimeError as exc:
        if device.type != "cuda" or "out of memory" not in str(exc).lower():
            raise
        _note("GPU ran out of memory, continuing on CPU")
        torch.cuda.empty_cache()
        device = torch.device("cpu")
        pipeline.to(device)
        output = pipeline(audio, hook=hook)
    exclusive = getattr(output, "exclusive_speaker_diarization", None) or output
    regular = getattr(output, "speaker_diarization", exclusive)
    labels = list(regular.labels()) if hasattr(regular, "labels") else []
    matrix = getattr(output, "speaker_embeddings", None)
    speakers = []
    for index, label in enumerate(labels):
        embedding = None
        if matrix is not None and index < len(matrix):
            embedding = _vector(matrix[index])
        speakers.append(
            {
                "raw": str(label),
                "embedding": embedding,
                "turnEmbeddings": _turn_embeddings(pipeline, audio, exclusive, str(label)),
            }
        )
    return {"device": device.type, "turns": _turns(exclusive), "speakers": speakers}


def main() -> int:
    if len(sys.argv) != 4:
        print("usage: diarize wav out.json model_dir", file=sys.stderr)
        return 2
    wav, out, model = sys.argv[1:]
    try:
        payload = run(wav, model)
    except Exception as exc:  # noqa: BLE001  # the parent reads the last stderr line
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    Path(out).write_text(json.dumps(payload), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
