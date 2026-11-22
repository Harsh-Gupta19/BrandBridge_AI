"""Six declared CPU candidates; scaling/class weights fit eligible Train only."""

from __future__ import annotations

import warnings

import numpy as np
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from .features import matrix


def weights(rows: list[dict]) -> tuple[np.ndarray, dict]:
    if not rows or any(
        r["split"] != "train"
        or not r["_train"]
        or r["_rule"].class_id is not None
        or r["_pre"]["gate_unclear"]
        for r in rows
    ):
        raise ValueError("Only eligible classifier-routed TRAIN rows may fit a model")
    y = np.array([r["_target"] for r in rows], dtype=int)
    counts = np.bincount(y, minlength=4)
    if len(counts) != 4 or np.any(counts == 0):
        raise ValueError("Required four-class training coverage is absent")
    cw = len(y) / (4 * counts)
    source = np.array([r["_weight"] for r in rows])
    effective = cw[y] * source
    return effective, {
        "class_counts": counts.tolist(),
        "class_weights": cw.tolist(),
        "source_weights": source.tolist(),
        "effective_weights": effective.tolist(),
        "post_ids": [r["post_id"] for r in rows],
        "class_weight_application": "balanced weights multiplied once into fit sample_weight; estimator class_weight=None",
    }


def fit(
    model: str,
    variant: str,
    rows: list[dict],
    validation: list[dict],
    cache,
    config: dict,
):
    effective, summary = weights(rows)
    x = matrix(rows, variant, cache)
    y = np.array([r["_target"] for r in rows])
    if any(
        r["split"] != "validation" or not r["_eval"] or r["_rule"].class_id is not None
        for r in validation
    ):
        raise ValueError("Early stopping permits only eligible routed Validation rows")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConvergenceWarning)
        if model == "lr":
            lr = config["lr"]
            estimator = Pipeline(
                [
                    ("scaler", StandardScaler()),
                    (
                        "model",
                        LogisticRegression(
                            C=lr["C"],
                            solver=lr["solver"],
                            max_iter=lr["max_iter"],
                            tol=lr["tol"],
                            class_weight=None,
                            random_state=config["seed"],
                        ),
                    ),
                ]
            )
            estimator.fit(x, y, model__sample_weight=effective)
        elif model == "lightgbm":
            try:
                import lightgbm as lgb
            except ImportError as exc:
                raise RuntimeError(
                    "Install optional pinned LightGBM environment; no replacement model is used"
                ) from exc
            if not validation:
                raise ValueError(
                    "LightGBM requires eligible classifier-routed Validation for early stopping"
                )
            settings = dict(config["lightgbm"])
            patience = settings.pop("early_stopping_rounds")
            metric = settings.pop("stopping_metric")
            estimator = lgb.LGBMClassifier(
                **settings,
                class_weight=None,
                random_state=config["seed"],
                verbosity=-1,
                deterministic=True,
                force_col_wise=True,
            )
            estimator.fit(
                x,
                y,
                sample_weight=effective,
                eval_set=[
                    (
                        matrix(validation, variant, cache),
                        np.array([r["_target"] for r in validation]),
                    )
                ],
                eval_metric=metric,
                callbacks=[lgb.early_stopping(patience, verbose=False)],
            )
        else:
            raise ValueError("Unknown model")
    if list(estimator.classes_) != [0, 1, 2, 3]:
        raise ValueError("Incomplete class order")
    summary["convergence_warnings"] = [str(w.message) for w in caught]
    summary["scaler_fit_population"] = "eligible classifier-routed Train only"
    return estimator, summary
