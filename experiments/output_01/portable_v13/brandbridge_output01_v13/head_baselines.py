"""Balanced TRAIN-only LR heads and portable explicit constant estimators."""

from __future__ import annotations

import warnings

import numpy as np
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression

from .head_data import MULTI
from .schema import HEADS


class ConstantBinary:
    def __init__(self, value):
        self.value = float(value)
        self.classes_ = np.array([0, 1])

    def predict_proba(self, x):
        return np.tile([1 - self.value, self.value], (len(x), 1))


class ConstantMulticlass:
    def __init__(self, label):
        self.classes_ = np.array([int(label)])

    def predict_proba(self, x):
        return np.ones((len(x), 1))


def fit_lr_head(x, y, config, sample_weight=None):
    unique = np.unique(y)
    if len(unique) == 1:
        return ConstantMulticlass(unique[0]), []
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConvergenceWarning)
        estimator = LogisticRegression(
            C=config["C"],
            solver="lbfgs",
            class_weight={
                int(v): len(y) / (len(unique) * int((y == v).sum())) for v in unique
            },
            max_iter=config["max_iter"],
            tol=config["tol"],
            random_state=42,
        )
        estimator.fit(x, y, sample_weight=sample_weight)
    return estimator, [str(w.message) for w in caught]


def fit_baselines(data, config, *, progress=None, existing=None):
    if data["split"] != "train":
        raise ValueError("LR fitting permits TRAIN only")
    bundle = existing or {
        "estimators": {},
        "status": {},
        "warnings": [],
        "labels": data["labels"],
        "binary_weighting": "TRAIN raw-count balanced classes multiplied by v1.1 per-cell weights; constants explicit",
    }
    for h in HEADS:
        k = len(data["labels"][h])
        eligible = data["eligible"][h]
        if h in MULTI:
            estimators = bundle["estimators"].setdefault(h, [])
            supports = []
            for j in range(k):
                observed = eligible & data["mask"][h][:, j]
                y = data["y"][h][observed, j].astype(int)
                supports.append(
                    {
                        "label": data["labels"][h][j],
                        "observed": len(y),
                        "positive": int(y.sum()),
                        "negative": int(len(y) - y.sum()),
                        "status": "unavailable"
                        if not len(y)
                        else "constant"
                        if len(np.unique(y)) < 2
                        else "lr",
                    }
                )
                if j < len(estimators):
                    continue
                if not len(y):
                    estimator = None
                    warn = []
                elif len(np.unique(y)) == 1:
                    estimator = ConstantBinary(y[0])
                    warn = []
                else:
                    estimator, warn = fit_lr_head(
                        data["x"][observed],
                        y,
                        config,
                        sample_weight=data["cell_weights"][h][observed, j],
                    )
                estimators.append(estimator)
                bundle["warnings"].extend(
                    {"head": h, "label": data["labels"][h][j], "message": w}
                    for w in warn
                )
                if progress:
                    progress(bundle)
            bundle["status"][h] = {
                "available": any(e is not None for e in estimators),
                "labels": supports,
            }
        else:
            observed = eligible & (data["y"][h] >= 0)
            y = data["y"][h][observed]
            if h == "subcategory":
                estimators = bundle["estimators"].setdefault(h, {})
                for parent in range(len(data["labels"]["category"])):
                    if parent in estimators:
                        continue
                    selected = observed & (data["y"]["category"] == parent)
                    estimator, warn = (
                        fit_lr_head(data["x"][selected], data["y"][h][selected], config)
                        if selected.any()
                        else (None, [])
                    )
                    estimators[parent] = estimator
                    bundle["warnings"].extend(
                        {
                            "head": h,
                            "true_parent": data["labels"]["category"][parent],
                            "message": w,
                        }
                        for w in warn
                    )
                    if progress:
                        progress(bundle)
            elif h not in bundle["estimators"]:
                estimator, warn = (
                    fit_lr_head(data["x"][observed], y, config)
                    if len(y)
                    else (None, [])
                )
                bundle["estimators"][h] = estimator
                bundle["warnings"].extend({"head": h, "message": w} for w in warn)
            counts = np.bincount(y, minlength=k) if len(y) else np.zeros(k, int)
            bundle["status"][h] = {
                "available": bool(len(y)),
                "observed": len(y),
                "positive_counts": counts.tolist(),
                "unsupported_labels": [
                    data["labels"][h][j] for j in range(k) if not counts[j]
                ],
                "constant": len(np.unique(y)) == 1,
                "training_parent_policy": "true-parent conditional LR family"
                if h == "subcategory"
                else "not_applicable",
            }
        if progress:
            progress(bundle)
    return bundle


def baseline_probabilities(bundle, x):
    result = {}
    for h, labels in bundle["labels"].items():
        result[h] = np.zeros((len(x), len(labels)), dtype=np.float64)
        if h in MULTI:
            for j, estimator in enumerate(bundle["estimators"][h]):
                if estimator is not None:
                    p = estimator.predict_proba(x)
                    result[h][:, j] = p[:, list(estimator.classes_).index(1)]
        else:
            estimators = (
                list(bundle["estimators"][h].values())
                if h == "subcategory"
                else [bundle["estimators"][h]]
            )
            for estimator in estimators:
                if estimator is not None:
                    p = estimator.predict_proba(x)
                    for j, label in enumerate(estimator.classes_):
                        result[h][:, int(label)] = p[:, j]
    return result
