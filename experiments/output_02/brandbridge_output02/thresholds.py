"""Validation-only top-class precision thresholds with creator support safeguards."""

from __future__ import annotations

import numpy as np

from .config import CLASSES


def tune(
    y: np.ndarray, prob: np.ndarray, groups: list[str], config: dict
) -> tuple[dict, list[dict]]:
    if len(y) != len(prob) or len(groups) != len(y):
        raise ValueError("Threshold alignment mismatch")
    top = prob.argmax(axis=1) if len(prob) else np.array([], int)
    search = []
    selected = {}
    for label in range(3):
        take = top == label
        values = prob[take, label]
        truth = y[take]
        creators = np.asarray(groups)[take]
        candidates = sorted({float(v) for v in values})
        settings = config["thresholds"]
        rows = []
        for threshold in candidates:
            accepted = values >= threshold
            n = int(accepted.sum())
            ng = len(set(creators[accepted]))
            correct = int(np.sum(truth[accepted] == label))
            record = {
                "class_id": label,
                "class": CLASSES[label],
                "threshold": threshold,
                "accepted": n,
                "creators": ng,
                "correct": correct,
                "precision": correct / n if n else None,
                "supported": n >= settings["minimum_predictions"]
                and ng >= settings["minimum_creators"],
            }
            rows.append(record)
            search.append(record)
        chosen = {}
        for name, target in [
            ("high", settings["precision_high"]),
            ("medium", settings["precision_medium"]),
        ]:
            passing = [r for r in rows if r["supported"] and r["precision"] >= target]
            chosen[name] = (
                dict(passing[0])
                if passing
                else {
                    "threshold": settings["unattainable"],
                    "reason": "no_supported_top_predictions_reach_precision_target",
                    "accepted": 0,
                    "creators": 0,
                    "precision": None,
                }
            )
        if chosen["medium"]["threshold"] > chosen["high"]["threshold"]:
            raise ValueError("Threshold ordering violated")
        selected[CLASSES[label]] = chosen
    return selected, search
