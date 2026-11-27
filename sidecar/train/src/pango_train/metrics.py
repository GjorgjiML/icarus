# Icarus Pango addition — Apache-2.0
"""Detection scores for the minimap model.

A prediction matches a label when the class agrees and the centres are within `tol_frac` of the crop width
(the spec's 2%). Matching is greedy, highest confidence first, and each label is used once. Average precision
is the area under the precision-recall curve of that matching. Position error is reported only for matches.
"""

from __future__ import annotations

import math


def average_precision(rows: list[tuple[float, bool]], n_gt: int) -> float:
    """`rows` is (confidence, true positive), highest confidence first. `n_gt` is the label count."""
    if n_gt == 0:
        return 0.0
    tp = fp = 0
    area = 0.0
    prev_recall = 0.0
    for _, hit in rows:
        if hit:
            tp += 1
        else:
            fp += 1
        precision = tp / (tp + fp)
        recall = tp / n_gt
        area += precision * (recall - prev_recall)
        prev_recall = recall
    return area


def score_frame(
    preds: list[dict], labels: list[dict], tol_px: float
) -> tuple[list[tuple[float, bool]], list[float], int, int]:
    """Returns ranked (confidence, matched) rows, position errors in px, correct agent ids, and the label count."""
    used = [False] * len(labels)
    rows = []
    errors = []
    ids = 0
    for pred in sorted(preds, key=lambda p: -p["confidence"]):
        best, best_d = None, tol_px
        for i, label in enumerate(labels):
            if used[i] or label["class"] != pred["class"]:
                continue
            d = math.hypot(pred["x"] - label["x"], pred["y"] - label["y"])
            if d <= best_d:
                best, best_d = i, d
        if best is None:
            rows.append((pred["confidence"], False))
            continue
        used[best] = True
        rows.append((pred["confidence"], True))
        errors.append(best_d)
        label = labels[best]
        if label.get("agent") and pred.get("agent") == label["agent"]:
            ids += 1
    return rows, errors, ids, len(labels)


def summarise(frames: list[tuple[list[dict], list[dict]]], tol_px: float) -> dict:
    rows: list[tuple[float, bool]] = []
    errors: list[float] = []
    ids = n_gt = n_with_agent = 0
    for preds, labels in frames:
        frame_rows, frame_errors, frame_ids, count = score_frame(preds, labels, tol_px)
        rows.extend(frame_rows)
        errors.extend(frame_errors)
        ids += frame_ids
        n_gt += count
        n_with_agent += sum(1 for label in labels if label.get("agent"))
    rows.sort(key=lambda row: -row[0])
    matched = sum(1 for _, hit in rows if hit)
    return {
        "ap": round(average_precision(rows, n_gt), 4),
        "positionPx": None if not errors else round(sorted(errors)[len(errors) // 2], 2),
        "idAccuracy": None if n_with_agent == 0 else round(ids / n_with_agent, 4),
        "matched": matched,
        "labels": n_gt,
    }
