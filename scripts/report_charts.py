"""Charts for the model report, from experiment_runs on the work database (Part 10, step 10).

    python scripts/report_charts.py            # writes docs/ml/report/charts/*.png

One chart per comparison table, drawn the same way: horizontal bars, one hue per family in a
fixed order, direct value labels, a single axis, no gridlines louder than the data. Needs
matplotlib (requirements-ml.txt) and WORK_DATABASE_URL: run it in the ML container.
"""

from __future__ import annotations

import logging
import sys
from collections import OrderedDict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from sqlalchemy import text  # noqa: E402

import app.models  # noqa: E402, F401
from app.database.work_session import WorkSessionLocal  # noqa: E402

OUT = ROOT_DIR / "docs" / "ml" / "report" / "charts"
# The reference categorical palette (dataviz skill, light surface), fixed order per family.
SERIES = {"baseline": "#52514e", "rules": "#eb6834", "semantic": "#2a78d6", "learned": "#1baf7a",
          "reciprocal": "#6250d6", "rerank": "#eda100", "encoder": "#2a78d6", "category": "#1baf7a"}  # fmt: skip
TEXT = "#0b0b0b"
MUTED = "#52514e"
SURFACE = "#fcfcfb"

logger = logging.getLogger(__name__)


def _style(ax, title: str, xlabel: str) -> None:
    ax.set_title(title, loc="left", fontsize=12, color=TEXT, pad=12)
    ax.set_xlabel(xlabel, color=MUTED, fontsize=9)
    ax.set_xlim(0, 1.0)
    ax.tick_params(colors=MUTED, labelsize=9, length=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color("#d8d7d2")
    ax.xaxis.grid(True, color="#e9e8e3", linewidth=0.6)
    ax.set_axisbelow(True)
    ax.set_facecolor(SURFACE)


def hbar(path: Path, title: str, xlabel: str, rows: OrderedDict[str, tuple[float, str]]) -> None:
    """rows: label -> (value, family)."""
    fig, ax = plt.subplots(figsize=(7.5, 0.5 * len(rows) + 1.4), dpi=160)
    fig.patch.set_facecolor(SURFACE)
    labels = list(rows)[::-1]
    values = [rows[k][0] for k in labels]
    colors = [SERIES[rows[k][1]] for k in labels]
    bars = ax.barh(labels, values, color=colors, height=0.55)
    for bar, v in zip(bars, values, strict=True):
        ax.text(min(v + 0.01, 0.98), bar.get_y() + bar.get_height() / 2, f"{v:.3f}",
                va="center", ha="left" if v < 0.9 else "right", fontsize=9, color=TEXT)  # fmt: skip
    _style(ax, title, xlabel)
    fig.tight_layout()
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    logger.info("wrote %s", path)


def _family(variant: str) -> str:
    v = variant.lower()
    for prefix in ("human+rubric/", "human/"):  # the human-label rows carry their group
        if v.startswith(prefix):
            v = v[len(prefix) :]
    if v.startswith("random") or v == "majority" or v == "category-overlap":
        return "baseline"
    if "rules" in v or v == "category":
        return "rules"
    if v.startswith("e5-") or "reciprocal" in v:
        return "reciprocal"
    if v.startswith("e6-") or "rerank" in v:
        return "rerank"
    if v.startswith("semantic/"):
        return "encoder"
    if v.startswith("semantic"):
        return "semantic"
    if (
        v.startswith("e2")
        or v.startswith("e3")
        or v.startswith("e4")
        or "logreg" in v
        or "tfidf" in v
    ):
        return "learned"
    if v in {"knn", "centroid"}:
        return "category"
    return "learned"


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    with WorkSessionLocal() as db:
        runs = db.execute(
            text(
                "SELECT run_name, variant, metrics, created_at FROM experiment_runs ORDER BY created_at"
            )
        ).all()
    latest: dict[tuple[str, str, str], dict] = {}
    for run_name, variant, metrics, _at in runs:
        fs = str(metrics.get("feature_set", ""))
        latest[(run_name, variant, fs)] = metrics  # the newest wins

    def pick(
        run_name: str, metric: str, fs: str | None = None, group: str | None = None
    ) -> OrderedDict[str, tuple[float, str]]:
        rows: OrderedDict[str, tuple[float, str]] = OrderedDict()
        for (name, variant, f), m in latest.items():
            if name != run_name or (fs is not None and f != fs):
                continue
            if group is not None and m.get("label_group") != group:
                continue
            value = m.get(metric)
            if value is None:
                continue
            label = variant.split("/", 1)[1] if group is not None and "/" in variant else variant
            rows[label] = (float(value), _family(variant))
        return rows

    charts = [
        ("retrieval_validation_p5.png", "Retrieval on validation: precision at 5", "P@5",
         pick("retrieval-validation", "p@5")),
        ("retrieval_validation_ndcg5.png", "Retrieval on validation: NDCG at 5", "NDCG@5",
         pick("retrieval-validation", "ndcg@5")),
        ("ranker_full_ndcg5.png", "Ranker ladder, full features: NDCG at 5", "NDCG@5",
         pick("ranker-validation", "ndcg@5", "full")),
        ("ranker_rubric_blind_ndcg5.png", "Ranker ladder, rubric-blind: NDCG at 5", "NDCG@5",
         pick("ranker-validation", "ndcg@5", "rubric_blind")),
        ("ranker_rubric_blind_auc.png", "Ranker ladder, rubric-blind: AUC", "AUC",
         pick("ranker-validation", "auc", "rubric_blind")),
        ("category_p1.png", "Category classifiers: precision at 1", "P@1",
         pick("category-classifiers", "p_at_1")),
        ("human_test_ndcg5.png", "Human labels, test campaigns: NDCG at 5", "NDCG@5",
         pick("human-test", "ndcg@5", group="human")),
        ("human_test_auc.png", "Human labels, test campaigns: AUC", "AUC",
         pick("human-test", "auc", group="human")),
        ("human_rubric_test_ndcg5.png", "Human + rubric negatives, test: NDCG at 5", "NDCG@5",
         pick("human-test", "ndcg@5", group="human+rubric")),
        ("retrieval_test_p5.png", "Retrieval on test (weak labels): precision at 5", "P@5",
         pick("retrieval-test", "p@5")),
        ("ranker_test_rubric_blind_ndcg5.png", "Ranker ladder on test, rubric-blind: NDCG at 5",
         "NDCG@5", pick("ranker-test", "ndcg@5", "rubric_blind")),
    ]  # fmt: skip
    written = 0
    for file, title, xlabel, rows in charts:
        if rows:
            hbar(OUT / file, title, xlabel, rows)
            written += 1
    # feature importance of the registered model, when present
    for (name, variant, fs), m in latest.items():
        if (
            name == "ranker-validation"
            and fs == "rubric_blind"
            and variant.startswith("E4")
            and m.get("importance")
        ):
            imp = OrderedDict(
                (k, (float(v), "learned")) for k, v in list(m["importance"].items())[:12]
            )
            fig, ax = plt.subplots(figsize=(7.5, 0.4 * len(imp) + 1.4), dpi=160)
            fig.patch.set_facecolor(SURFACE)
            labels = list(imp)[::-1]
            ax.barh(labels, [imp[k][0] for k in labels], color=SERIES["learned"], height=0.55)
            _style(ax, "XGBoost, rubric-blind: feature importance (share)", "share of importance")
            ax.set_xlim(0, max(v for v, _ in imp.values()) * 1.15)
            fig.tight_layout()
            fig.savefig(OUT / "ranker_rubric_blind_importance.png", facecolor=SURFACE)
            plt.close(fig)
            written += 1
    print(f"{written} charts in {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
