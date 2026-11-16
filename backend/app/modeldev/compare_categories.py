"""Category classifiers for the probe, compared on the same creators (Part 10, step 8).

    python scripts/compare_category_models.py            # work database, all current vectors

Task: predict a creator's declared categories (multi-label, 20 classes) from their stored
representation. Every method is scored leave-one-out or by grouped 5-fold cross-validation
over the same creators, with P@1 (top prediction is declared) and Recall@3 (share of declared
categories in the top 3), plus the majority-class baseline.

    knn         the probe's kNN vote over the creator vectors (k = 15)
    centroid    cosine to each category's mean vector
    logreg      one-vs-rest logistic regression on the 384-d vector (5-fold, grouped by creator)
    tfidf+lr    one-vs-rest logistic regression on TF-IDF of the stored source text (5-fold)

Note the circularity the manual warns about: the stored source text contains the declared
category words (the profile passage lists them), so every method is flattered; the earlier
caption-only measurement (72.5 % P@1 from one caption) is the number to quote for new text.
Rows go to experiment_runs (run_name category-classifiers) and docs/ml/report/category_runs.md.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from app.database.work_session import WorkSessionLocal
from app.ml.inference.category_similarity import CategoryIndex
from app.modeldev.harness import DATASET_VERSION, SPLIT_STRATEGY
from app.models.experiment_run import ExperimentRun
from app.repositories.representation_repo import RepresentationRepository

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[3]
REPORT_TABLE = ROOT / "docs" / "ml" / "report" / "category_runs.md"
K = 15
TOP = 3


def _scores_to_metrics(
    scores: np.ndarray, labels: list[list[str]], categories: list[str], top: int = TOP
) -> dict[str, float]:
    """scores: (n, c) per-creator class scores. P@1 and Recall@top against the labels."""
    p1 = 0.0
    recall = 0.0
    n = 0
    for row, truth in zip(scores, labels, strict=True):
        if not truth:
            continue
        n += 1
        order = np.argsort(-row)
        ranked = [categories[i] for i in order]
        if ranked[0] in truth:
            p1 += 1
        recall += len(set(truth) & set(ranked[:top])) / len(truth)
    return {"p_at_1": p1 / n, f"recall_at_{top}": recall / n, "creators": n}


def _grouped_cv_scores(X, Y: np.ndarray, make_model, groups, folds: int = 5) -> np.ndarray:
    """Out-of-fold decision scores for a one-vs-rest classifier."""
    from sklearn.model_selection import GroupKFold
    from sklearn.multiclass import OneVsRestClassifier

    out = np.zeros(Y.shape, dtype=float)
    for train_idx, test_idx in GroupKFold(n_splits=folds).split(X, Y, groups):
        clf = OneVsRestClassifier(make_model(), n_jobs=-1)
        y_train = Y[train_idx]
        keep = y_train.sum(axis=0) > 0  # classes absent from a fold cannot be fitted
        clf.fit(X[train_idx], y_train[:, keep])
        proba = clf.predict_proba(X[test_idx])
        full = np.zeros((len(test_idx), Y.shape[1]))
        full[:, keep] = proba
        out[test_idx] = full
    return out


def run(*, k: int = K, top: int = TOP) -> dict[str, Any]:
    with WorkSessionLocal() as db:
        rows = RepresentationRepository(db).list_current_with_profiles()
        source_text = dict(
            db.execute(
                __import__("sqlalchemy").text(
                    "SELECT creator_id, source_text FROM creator_representations WHERE is_current"
                )
            ).all()
        )
        index = CategoryIndex.from_rows(
            (cid, name, cats, _vec(vector)) for cid, name, cats, vector in rows
        )
        results: dict[str, dict[str, float]] = {}

        # 1 + 2: the probe's two methods, leave-one-out.
        loo = index.leave_one_out(k=k, top=top)
        results["majority"] = {
            "p_at_1": loo["baseline_majority"]["p_at_1"],
            f"recall_at_{top}": float("nan"),
            "creators": loo["creators"],
        }
        results["knn"] = {**loo["knn"], "creators": loo["creators"]}
        results["centroid"] = {**loo["centroid"], "creators": loo["creators"]}

        # 3: logistic regression on the vectors.
        from sklearn.linear_model import LogisticRegression
        from sklearn.preprocessing import MultiLabelBinarizer

        mlb = MultiLabelBinarizer(classes=index.categories)
        Y = mlb.fit_transform(index.labels)
        groups = np.arange(len(index.labels))
        scores = _grouped_cv_scores(
            index.vectors,
            Y,
            lambda: LogisticRegression(max_iter=2000, C=2.0, class_weight="balanced"),
            groups,
        )
        results["logreg_vectors"] = _scores_to_metrics(scores, index.labels, index.categories, top)

        # 4: TF-IDF of the stored text.
        from sklearn.feature_extraction.text import TfidfVectorizer

        texts = [str(source_text.get(cid, "")) for cid in index.ids]
        tfidf = TfidfVectorizer(
            min_df=2, max_features=50_000, ngram_range=(1, 2), sublinear_tf=True
        )
        X_text = tfidf.fit_transform(texts)
        scores = _grouped_cv_scores(
            X_text,
            Y,
            lambda: LogisticRegression(max_iter=2000, C=4.0, class_weight="balanced"),
            groups,
        )
        results["tfidf_logreg"] = _scores_to_metrics(scores, index.labels, index.categories, top)

        for variant, metrics in results.items():
            db.add(
                ExperimentRun(
                    run_name="category-classifiers",
                    variant=variant[:48],
                    dataset_version=DATASET_VERSION,
                    feature_version=None,
                    model_version="multilingual-e5-small/src-v2"[:32],
                    split_strategy=SPLIT_STRATEGY if "logreg" in variant else "leave-one-out",
                    metrics={
                        **{
                            m: (None if isinstance(v, float) and np.isnan(v) else v)
                            for m, v in metrics.items()
                        },
                        "k": k,
                        "top": top,
                    },
                    notes="declared categories as labels; source text includes the category words",
                )
            )
        db.commit()
        _append_report(results, top)
        logger.info("%s", json.dumps(results, default=str))
        return results


def _append_report(results: dict[str, dict[str, float]], top: int) -> None:
    REPORT_TABLE.parent.mkdir(parents=True, exist_ok=True)
    if not REPORT_TABLE.exists():
        REPORT_TABLE.write_text(
            "# Category classifier runs\n\nAppended by `scripts/compare_category_models.py`. All methods "
            "score the same current creator vectors against the declared categories (20 classes, "
            "multi-label). kNN and centroid are leave-one-out; the logistic regressions are grouped "
            "5-fold. The stored text contains the category words, so these numbers are a ceiling; the "
            "caption-only probe measurement (72.5 % P@1) is the number for new text.\n\n"
            f"| when (UTC) | method | creators | P@1 | Recall@{top} |\n|---|---|---:|---:|---:|\n",
            encoding="utf-8",
        )
    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M")
    with REPORT_TABLE.open("a", encoding="utf-8") as f:
        for method, m in results.items():
            r = m.get(f"recall_at_{top}")
            r_text = "" if r is None or (isinstance(r, float) and np.isnan(r)) else f"{r:.3f}"
            f.write(
                f"| {stamp} | {method} | {int(m['creators'])} | {m['p_at_1']:.3f} | {r_text} |\n"
            )


def _vec(value: Any) -> list[float]:
    if isinstance(value, str):
        return json.loads(value)
    return [float(x) for x in value]
