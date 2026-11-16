"""The one-time evaluation against the human pair labels (freeze v2, test campaigns only).

``eval/pair_labels_v2.json`` holds 1,781 labels on the 50 frozen test campaigns:

- ``pairs-v2-human-adj``: 82 adjudicated positives (two people agreed), rubric v2;
- ``pairs-v1-human``: 1,192 team ratings, rubric v1, 243 mutually relevant;
- ``pairs-v2-rubric``: 507 negatives assigned by the rubric and **not** reviewed by a person.

The same pair was often rated by several people, so labels are resolved per pair first:
an adjudicated label wins; otherwise the majority of the human ratings (ties broken by the
mean of the two ratings); a rubric negative counts only when no person rated the pair.

Two label groups are reported, never mixed into one number: ``human`` (adjudicated and
team ratings) and ``human+rubric`` (the rubric negatives added as hard negatives). For each
campaign the candidate pool is its labelled creators, every scorer ranks the same pool, and
the harness metrics (P@k, NDCG@k, hit@k, MAP, AUC) say which ranking people would have
agreed with. Nothing here trains on these labels; the learners are trained on ``train`` as in
the ladder and only *scored* here.
"""

from __future__ import annotations

import json
import logging
import random
import time
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import numpy as np
from sqlalchemy.orm import Session

from app.database.work_session import WorkSessionLocal
from app.ml.evaluation.harness import Evaluation
from app.ml.features.builder import FEATURE_VERSION, build_pair_features
from app.ml.inference.ranker import RulesRanker
from app.ml.training import train_ranker
from app.modeldev.harness import DATASET_VERSION, SPLIT_STRATEGY
from app.modeldev.train_ladder import (
    Pair,
    PairSet,
    build_pairs,
    evaluate_rung,
    model_scorer,
    reciprocal_scorer,
    rules_scorer,
    semantic_scorer,
)
from app.models.experiment_run import ExperimentRun
from app.services.discovery import DiscoveryService

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[3]
REPORT_TABLE = ROOT / "docs" / "ml" / "report" / "human_eval.md"
HUMAN_SOURCES = ("pairs-v2-human-adj", "pairs-v1-human")
ADJUDICATED = "pairs-v2-human-adj"
TEAM = "pairs-v1-human"
RUBRIC_SOURCE = "pairs-v2-rubric"
LABEL_GROUPS = ("human", "human+rubric")
RUN_NAME = "human-test"


@dataclass(frozen=True)
class Label:
    campaign_id: UUID
    creator_id: UUID
    relevant: bool
    source: str
    brand_rating: int
    creator_rating: int


@dataclass(frozen=True)
class Resolved:
    campaign_id: UUID
    creator_id: UUID
    relevant: bool
    source: str  # the source that decided: adjudicated, human majority, or rubric
    raters: int


# ---- labels (pure) ---------------------------------------------------------------------------


def load_labels(path: Path) -> list[Label]:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = doc["pair_labels"] if isinstance(doc, dict) else doc
    labels = []
    for row in rows:
        if row.get("campaign_split", "test") != "test":
            continue  # only test labels exist; anything else would be a mistake in the file
        labels.append(
            Label(
                campaign_id=UUID(row["campaign_id"]),
                creator_id=UUID(row["creator_id"]),
                relevant=bool(row["mutually_relevant"]),
                source=str(row["label_source"]),
                brand_rating=int(row.get("brand_rating") or 0),
                creator_rating=int(row.get("creator_rating") or 0),
            )
        )
    return labels


def resolve_pairs(labels: list[Label]) -> dict[tuple[UUID, UUID], Resolved]:
    """One label per (campaign, creator): adjudication wins, then the human majority, then
    the rubric when nobody rated the pair."""
    by_pair: dict[tuple[UUID, UUID], list[Label]] = {}
    for label in labels:
        by_pair.setdefault((label.campaign_id, label.creator_id), []).append(label)
    out: dict[tuple[UUID, UUID], Resolved] = {}
    for key, rows in by_pair.items():
        adjudicated = [r for r in rows if r.source == ADJUDICATED]
        human = [r for r in rows if r.source in HUMAN_SOURCES]
        if adjudicated:
            relevant, source = any(r.relevant for r in adjudicated), ADJUDICATED
        elif human:
            votes = Counter(r.relevant for r in human)
            if votes[True] != votes[False]:
                relevant = votes[True] > votes[False]
            else:  # a tie: the mean rating decides (2 of 3 is the rubric's "relevant" line)
                mean = sum(r.brand_rating + r.creator_rating for r in human) / (2 * len(human))
                relevant = mean >= 2.0
            source = TEAM
        else:
            relevant, source = any(r.relevant for r in rows), RUBRIC_SOURCE
        out[key] = Resolved(key[0], key[1], relevant, source, raters=len(rows))
    return out


def label_group(resolved: dict[tuple[UUID, UUID], Resolved], group: str) -> list[Resolved]:
    if group == "human":
        return [r for r in resolved.values() if r.source != RUBRIC_SOURCE]
    return list(resolved.values())


def pools_and_grades(
    rows: list[Resolved],
) -> tuple[dict[UUID, list[UUID]], dict[UUID, dict[UUID, int]]]:
    pools: dict[UUID, list[UUID]] = {}
    grades: dict[UUID, dict[UUID, int]] = {}
    for r in rows:
        pools.setdefault(r.campaign_id, []).append(r.creator_id)
        if r.relevant:
            grades.setdefault(r.campaign_id, {})[r.creator_id] = 1
    return pools, grades


def describe(labels: list[Label], resolved: dict[tuple[UUID, UUID], Resolved]) -> dict[str, Any]:
    return {
        "labels": len(labels),
        "by_source": dict(Counter(label.source for label in labels)),
        "pairs": len(resolved),
        "decided_by": dict(Counter(r.source for r in resolved.values())),
        "relevant_pairs": sum(1 for r in resolved.values() if r.relevant),
        "campaigns": len({r.campaign_id for r in resolved.values()}),
        "creators": len({r.creator_id for r in resolved.values()}),
        "multi_rater_pairs": sum(1 for r in resolved.values() if r.raters > 1),
    }


# ---- features for the labelled pairs (database) ----------------------------------------------


def labelled_pairs(
    db: Session, pools: dict[UUID, list[UUID]], grades: dict[UUID, dict[UUID, int]]
) -> tuple[PairSet, dict[str, int]]:
    """feat-v1 features for every labelled (campaign, creator), whatever discovery would have
    retrieved: the same bundles and ``build_pair_features`` the API serves. Also counts how
    many labelled pairs the eligibility rules would exclude or flag."""
    service = DiscoveryService(db)
    out = PairSet(split="test")
    diagnostics = {"relevant_excluded_by_rules": 0, "pairs_flagged_review": 0, "no_vector": 0}
    started = time.perf_counter()
    for i, (cid, creator_ids) in enumerate(pools.items(), start=1):
        campaign = service._campaigns.get(cid)  # noqa: SLF001 - the ladder uses the same internals
        if campaign is None:
            logger.warning("human eval: campaign %s not in the work database", cid)
            continue
        requirements = service._campaigns.get_requirements(cid)  # noqa: SLF001
        product = (
            service._campaigns.get_product(campaign.product_id)  # noqa: SLF001
            if campaign.product_id
            else None
        )
        campaign_bundle = service._campaign_bundle(campaign, requirements, product)  # noqa: SLF001
        representation = service._representations.current_campaign(cid)  # noqa: SLF001
        campaign_vector = (
            np.asarray(list(representation.embedding), dtype=np.float32)
            if representation is not None
            else None
        )
        vectors = service._representations.current_vectors(creator_ids)  # noqa: SLF001
        semantic: dict[UUID, float] = {}
        for creator_id in creator_ids:
            vector = vectors.get(creator_id)
            if vector is None or campaign_vector is None:
                semantic[creator_id] = 0.0
                diagnostics["no_vector"] += 1
            else:
                semantic[creator_id] = float(
                    np.dot(campaign_vector, np.asarray(vector, dtype=np.float32))
                )
        try:
            eligibility = service._eligibility.run_for_campaign(cid, persist=False)  # noqa: SLF001
            excluded, review = set(eligibility.excluded), set(eligibility.review_required)
        except Exception as exc:  # noqa: BLE001 - rules failing must not stop the evaluation
            logger.warning("human eval: eligibility for %s failed (%s)", cid, exc)
            excluded, review = set(), set()
        db.rollback()
        bundles = service._creator_bundles(creator_ids, semantic, campaign_bundle)  # noqa: SLF001
        for creator_id in creator_ids:
            bundle = bundles.get(creator_id)
            if bundle is None:
                continue
            grade = int(grades.get(cid, {}).get(creator_id, 0))
            if grade and creator_id in excluded:
                diagnostics["relevant_excluded_by_rules"] += 1
            if creator_id in review:
                diagnostics["pairs_flagged_review"] += 1
            out.pairs.append(
                Pair(
                    campaign_id=cid,
                    creator_id=creator_id,
                    features=build_pair_features(campaign_bundle, bundle),
                    grade=grade,
                    review=creator_id in review,
                    objective=campaign.objective,
                    values_fit=float(bundle.extra.get("values_fit", 0.5)),
                    active_collaborations=int(bundle.extra.get("active_collaborations", 0)),
                    reach_band=bundle.extra.get("reach_band"),
                    vector=vectors.get(creator_id),
                )
            )
        if i % 10 == 0:
            logger.info(
                "human eval: %d/%d campaigns, %d pairs, %.0fs",
                i,
                len(pools),
                len(out.pairs),
                time.perf_counter() - started,
            )
    return out, diagnostics


# ---- scorers that need no training --------------------------------------------------------


def random_scorer(seed: int = 7):
    rng = random.Random(seed)

    def score(pairs: list[Pair]) -> dict[UUID, float]:
        return {p.creator_id: rng.random() for p in pairs}

    return score


def category_scorer(pairs: list[Pair]) -> dict[UUID, float]:
    return {p.creator_id: float(p.features.get("category_overlap", 0.0)) for p in pairs}


# ---- recording -----------------------------------------------------------------------------


def _record(
    db: Session,
    *,
    group: str,
    variant: str,
    evaluation: Evaluation,
    model_version: str | None,
    extra: dict[str, Any],
) -> dict[str, Any]:
    metrics = {
        **evaluation.summary,
        **extra,
        "k": evaluation.k,
        "top_n": evaluation.top_n,
        "label_group": group,
        "labels": "pair_labels_v2",
    }
    db.add(
        ExperimentRun(
            run_name=RUN_NAME,
            variant=f"{group}/{variant}"[:48],
            dataset_version=DATASET_VERSION,
            feature_version=FEATURE_VERSION,
            model_version=(model_version or "")[:32] or None,
            split_strategy=SPLIT_STRATEGY,
            metrics=metrics,
            notes="final run against the human labels; learners trained on train only",
        )
    )
    db.commit()
    REPORT_TABLE.parent.mkdir(parents=True, exist_ok=True)
    if not REPORT_TABLE.exists():
        REPORT_TABLE.write_text(
            "# Final evaluation against the human pair labels (test campaigns, freeze v2)\n\n"
            "Appended by `scripts/human_eval.py`. Each row ranks every labelled creator of a test "
            "campaign by one scorer and compares the order with the people's labels. `human` = "
            "adjudicated positives and team ratings; `human+rubric` adds the 507 unreviewed rubric "
            "negatives as hard negatives. Learners were trained on `train`, never on these labels.\n\n"
            "| when (UTC) | labels | scorer | campaigns | pairs | P@5 | R@5 | NDCG@5 | hit@5 | "
            "MAP | AUC | model |\n|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|\n",
            encoding="utf-8",
        )
    s = evaluation.summary
    k, n = evaluation.k, evaluation.top_n
    auc = extra.get("auc")
    line = (
        f"| {datetime.now(UTC):%Y-%m-%d %H:%M} | {group} | {variant} | {int(s['queries'])} | "
        f"{int(extra.get('pairs', 0))} | {s[f'p@{k}']:.3f} | {s[f'r@{k}']:.3f} | "
        f"{s[f'ndcg@{k}']:.3f} | {s[f'hit@{k}']:.3f} | {s[f'map@{n}']:.3f} | "
        f"{'' if auc is None else f'{auc:.3f}'} | {model_version or ''} |\n"
    )
    with REPORT_TABLE.open("a", encoding="utf-8") as f:
        f.write(line)
    return metrics


# ---- the run -------------------------------------------------------------------------------


def run(
    labels_path: Path, *, k: int = 5, top_n: int = 75, train_split: str = "train"
) -> dict[str, Any]:
    labels = load_labels(labels_path)
    resolved = resolve_pairs(labels)
    summary: dict[str, Any] = {"labels": describe(labels, resolved), "groups": {}}
    logger.info("human eval: %s", json.dumps(summary["labels"]))
    with WorkSessionLocal() as db:
        # Learners come from the ladder's training set; they never see the human labels.
        train_set = build_pairs(db, train_split, top_n=top_n)
        rows = [p.features for p in train_set.pairs]
        train_labels = [p.label for p in train_set.pairs]
        stamp = datetime.now(UTC).strftime("%Y%m%d")
        learners: dict[str, tuple[train_ranker.TrainedModel, str]] = {}
        for rung, algorithm in train_ranker.LADDER:
            if rung not in ("E2", "E4"):
                continue
            for feature_set in ("rubric_blind", "full"):
                model = train_ranker.train(
                    rows, train_labels, rung=rung, algorithm=algorithm, feature_set=feature_set
                )
                version = f"{algorithm[:8]}-{feature_set[:6]}-{stamp}"[:32]
                learners[f"{rung}-{algorithm}-{feature_set}"] = (model, version)

        for group in LABEL_GROUPS:
            pools, grades = pools_and_grades(label_group(resolved, group))
            pair_set, diagnostics = labelled_pairs(db, pools, grades)
            eval_rows = [p.features for p in pair_set.pairs]
            eval_labels = [p.label for p in pair_set.pairs]
            results: dict[str, Any] = {"diagnostics": diagnostics, "pairs": len(pair_set.pairs)}

            def record(variant, scorer, model_version=None, scores=None, *, _g=group,
                       _set=pair_set, _labels=eval_labels, _diag=diagnostics, _res=results):  # fmt: skip
                evaluation = evaluate_rung(variant, _set, scorer, k=k, top_n=top_n)
                extra: dict[str, Any] = {"pairs": len(_set.pairs), **_diag}
                auc = train_ranker.auc(_labels, scores) if scores is not None else None
                if auc is not None:
                    extra["auc"] = auc
                _res[variant] = _record(
                    db,
                    group=_g,
                    variant=variant,
                    evaluation=evaluation,
                    model_version=model_version,
                    extra=extra,
                )
                logger.info("%s / %s: %s", _g, variant, json.dumps(_res[variant]))

            record("random", random_scorer())
            record("category-overlap", category_scorer, None,
                   [r.get("category_overlap", 0.0) for r in eval_rows])  # fmt: skip
            record("semantic-only", semantic_scorer, None,
                   [r["semantic_overall"] for r in eval_rows])  # fmt: skip
            rules = RulesRanker()
            record("E1-rules", rules_scorer, "rules-v1", [rules.score(r) for r in eval_rows])
            for name, (model, version) in learners.items():
                record(
                    name, model_scorer(model), version, train_ranker.scores_for(model, eval_rows)
                )
            blind = [n for n in learners if n.endswith("rubric_blind")]
            best_blind = max(blind, key=lambda n: results[n][f"ndcg@{k}"])
            best_model = learners[best_blind][0]
            rung = best_blind.split("-")[0]
            record(f"E5-reciprocal({rung} blind)", reciprocal_scorer(model_scorer(best_model)))
            record(
                f"E6-rerank({rung} blind)",
                reciprocal_scorer(model_scorer(best_model), rerank=True),
            )
            summary["groups"][group] = results
    return summary
