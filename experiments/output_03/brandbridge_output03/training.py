"""Three balanced multinomial LR candidates, eligible Train sparse features only."""

from __future__ import annotations

import time
import warnings

import numpy as np
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.utils.class_weight import compute_class_weight
from threadpoolctl import threadpool_limits

from .config import numeric_names
from .features import Features


def fit_candidates(rows, config):
    train = [r for r in rows if r["train"]]
    targets = np.array([r["target"] for r in train])
    if set(targets.tolist()) != {0, 1, 2, 3}:
        raise ValueError("Eligible classifier Train must contain all four classes 0..3")
    features = Features(numeric_names(config)).fit(train)
    matrix = features.transform(train)
    sample_weights = np.array([r["source_weight"] for r in train])
    balanced = compute_class_weight("balanced", classes=np.arange(4), y=targets)
    weight_audit = {
        "rows": len(train),
        "class_counts": np.bincount(targets, minlength=4).tolist(),
        "class_weights": balanced.tolist(),
        "source_weights": {
            str(w): int((sample_weights == w).sum())
            for w in sorted(set(sample_weights))
        },
        "effective_weight_sum_by_class": [
            float((sample_weights[targets == i] * balanced[i]).sum()) for i in range(4)
        ],
        "application": "class_weight balanced inside LR; source sample_weight exactly once",
        "shape": list(matrix.shape),
        "sparse_nnz": matrix.nnz,
    }
    for C in config["C_candidates"]:
        model = LogisticRegression(
            C=C,
            class_weight="balanced",
            solver=config["solver"],
            max_iter=config["max_iter"],
            tol=config["tol"],
            random_state=config["seed"],
        )
        started = time.monotonic()
        with (
            warnings.catch_warnings(record=True) as caught,
            threadpool_limits(limits=1),
        ):
            warnings.simplefilter("always")
            model.fit(matrix, targets, sample_weight=sample_weights)
        converged = (
            not any(issubclass(w.category, ConvergenceWarning) for w in caught)
            and int(model.n_iter_.max()) < config["max_iter"]
        )
        yield (
            features,
            model,
            {
                "C": C,
                "converged": converged,
                "warnings": [str(w.message) for w in caught],
                "n_iter": model.n_iter_.tolist(),
                "seconds": time.monotonic() - started,
                "weights": weight_audit,
            },
        )
