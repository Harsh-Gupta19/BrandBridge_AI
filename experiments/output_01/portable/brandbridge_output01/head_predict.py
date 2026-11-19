"""Head-only deployed-parent predictions; no model download or encoder import."""

import numpy as np

from .head_baselines import baseline_probabilities
from .head_hierarchy import constrain, predictions
from .head_mlp import mlp_logits


def decode(probabilities, thresholds, labels):
    predicted = predictions(probabilities, thresholds, labels)
    n = len(probabilities["category"])
    return [
        {
            h: (
                [labels[h][j] for j in np.flatnonzero(value[i])]
                if h in ("subject_tags", "editorial_format")
                else labels[h][int(value[i])]
                if value[i] >= 0
                else None
            )
            for h, value in predicted.items()
        }
        for i in range(n)
    ]


def predict_lr(bundle, x):
    available = {h: s["available"] for h, s in bundle["status"].items()}
    p = constrain(
        baseline_probabilities(bundle, x),
        bundle["labels"],
        bundle["parents"],
        available,
    )
    return decode(p, bundle["thresholds"], bundle["labels"]), p


def predict_mlp(model, bundle, x, device):
    available = {h: s["available"] for h, s in bundle["status"].items()}
    parents = {h: np.asarray(v) for h, v in bundle["parents"].items()}
    p = constrain(
        mlp_logits(model, x, device), bundle["labels"], parents, available, logits=True
    )
    return decode(p, bundle["thresholds"], bundle["labels"]), p
