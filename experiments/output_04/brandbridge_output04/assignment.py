"""Portable topic assignment, same-category restriction, threshold and duplicate parity."""

import json
from pathlib import Path

import numpy as np

from experiments.output_01.portable.brandbridge_output01.val_io import verified


def assign(vectors, categories, catalog, centroids):
    result = []
    for vector, category in zip(vectors, categories, strict=True):
        available = [i for i, t in enumerate(catalog) if t["category_id"] == category]
        if not available:
            result.append(
                {
                    "topic_id": None,
                    "similarity": None,
                    "second_topic_id": None,
                    "second_similarity": None,
                    "reason_if_none": "no_kept_topics_in_category",
                }
            )
            continue
        scores = centroids[available] @ vector
        order = sorted(
            range(len(available)),
            key=lambda k: (-float(scores[k]), catalog[available[k]]["topic_id"]),
        )
        best = available[order[0]]
        score = float(scores[order[0]])
        second = available[order[1]] if len(order) > 1 else None
        threshold = catalog[best]["threshold"]
        accepted = score >= threshold
        result.append(
            {
                "topic_id": catalog[best]["topic_id"] if accepted else None,
                "similarity": score,
                "second_topic_id": catalog[second]["topic_id"]
                if second is not None
                else None,
                "second_similarity": float(scores[order[1]])
                if second is not None
                else None,
                "reason_if_none": "" if accepted else "below_topic_threshold",
            }
        )
    return result


class TopicAssigner:
    def __init__(self, bundle):
        root = Path(bundle)
        verified(root)
        self.catalog = json.loads((root / "catalog.json").read_text())
        self.centroids = np.load(root / "centroids.npy", allow_pickle=False)
        self.config = json.loads((root / "config.json").read_text())
        if self.centroids.shape != (len(self.catalog), 384):
            raise ValueError("Invalid topic bundle dimensions")

    def predict(self, vectors, categories):
        vectors = np.asarray(vectors, dtype=np.float32)
        if vectors.shape != (len(categories), 384) or not np.isfinite(vectors).all():
            raise ValueError("Require finite 384-d vectors")
        if len(vectors) and not np.allclose(
            np.linalg.norm(vectors, axis=1), 1, atol=1e-3
        ):
            raise ValueError("Require L2-normalized e5 vectors")
        return assign(vectors, categories, self.catalog, self.centroids)
