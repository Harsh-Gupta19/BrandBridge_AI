"""Build feat-v1 pair rows on the work database, train the ladder, evaluate every rung with
the harness, record experiment_runs and the report table, save the best artifact.

    python scripts/train_ladder.py                       # train on train, evaluate on validation
    python scripts/train_ladder.py --feature-set rubric_blind

Pairs: for every campaign of a split with a current vector and confirmed requirements, the
candidates discovery would retrieve (eligibility, then the top-N by the stored campaign vector,
nothing persisted), restricted to the pool creators (test-only creators never become labels).
Each pair's features are the same ``build_pair_features`` the API serves. Label: weak-v1 grade
> 0.

Rungs evaluated on the evaluation split, ranking each campaign's candidates by the rung's
score:

    E1 rules-v1 · E2 logistic · E3 forest · E4 xgboost · semantic-only ·
    E5 = E4 inside Sb, combined with Sc (harmonic)  ·  E6 = E5 + MMR (λ 0.3, floor 0)

Nothing here activates a model: the saved artifact is registered in model_versions with
is_active = false, and activating it is a decision taken after reading the report.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database.work_session import WorkSessionLocal
from app.ml.evaluation.harness import Evaluation, evaluate_rankings
from app.ml.features.builder import FEATURE_VERSION, build_pair_features
from app.ml.inference.ranker import RulesRanker
from app.ml.inference.reciprocal import brand_side, creator_side, profile_for, reciprocal
from app.ml.inference.rerank import RerankItem, mmr
from app.ml.training import train_ranker
from app.modeldev.harness import DATASET_VERSION, SPLIT_STRATEGY, load_dataset
from app.models.experiment_run import ExperimentRun
from app.models.model_version import ModelVersion
from app.services.discovery import DiscoveryService

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[3]
REPORT_TABLE = ROOT / "docs" / "ml" / "report" / "ranker_runs.md"
ARTIFACTS = ROOT / "backend" / "models" / "ranker"


@dataclass
class Pair:
    campaign_id: UUID
    creator_id: UUID
    features: dict[str, float]
    grade: int
    review: bool
    objective: str | None
    values_fit: float
    active_collaborations: int
    reach_band: str | None
    vector: list[float] | None = None

    @property
    def label(self) -> int:
        return 1 if self.grade > 0 else 0


@dataclass
class PairSet:
    split: str
    pairs: list[Pair] = field(default_factory=list)

    def by_campaign(self) -> dict[UUID, list[Pair]]:
        out: dict[UUID, list[Pair]] = {}
        for p in self.pairs:
            out.setdefault(p.campaign_id, []).append(p)
        return out

    @property
    def grades(self) -> dict[UUID, dict[UUID, int]]:
        return {
            cid: {p.creator_id: p.grade for p in ps if p.grade > 0}
            for cid, ps in self.by_campaign().items()
        }


def build_pairs(db: Session, split: str, *, top_n: int = 75, allow_test: bool = False) -> PairSet:
    data = load_dataset(db, split, allow_test=allow_test)
    pool_ids = {c.facts.creator_id for c in data.creators}
    grades = data.grades
    service = DiscoveryService(db)
    out = PairSet(split=split)
    started = time.perf_counter()
    campaigns = [c for c in data.campaigns if c.vector is not None]
    for i, campaign_row in enumerate(campaigns, start=1):
        cid = campaign_row.need.campaign_id
        try:
            pool = service.retrieve_candidates(cid, top_n=top_n, persist_exclusions=False)
        except Exception as exc:  # noqa: BLE001 - one bad campaign must not stop the build
            logger.warning("pairs %s: skipped (%s)", cid, exc)
            continue
        db.rollback()  # nothing from stage 1 is kept
        ids = [c.creator_id for c in pool.candidates if c.creator_id in pool_ids]
        if not ids:
            continue
        campaign = service._campaigns.get(cid)
        requirements = service._campaigns.get_requirements(cid)
        product = (
            service._campaigns.get_product(campaign.product_id) if campaign.product_id else None
        )
        campaign_bundle = service._campaign_bundle(campaign, requirements, product)
        semantic = {c.creator_id: c.semantic_score for c in pool.candidates}
        review = {c.creator_id for c in pool.candidates if c.eligibility_status.value != "PASS"}
        bundles = service._creator_bundles(ids, semantic, campaign_bundle)
        vectors = service._representations.current_vectors(ids)
        for creator_id in ids:
            bundle = bundles[creator_id]
            out.pairs.append(
                Pair(
                    campaign_id=cid,
                    creator_id=creator_id,
                    features=build_pair_features(campaign_bundle, bundle),
                    grade=int(grades.get(cid, {}).get(creator_id, 0)),
                    review=creator_id in review,
                    objective=campaign.objective,
                    values_fit=float(bundle.extra.get("values_fit", 0.5)),
                    active_collaborations=int(bundle.extra.get("active_collaborations", 0)),
                    reach_band=bundle.extra.get("reach_band"),
                    vector=vectors.get(creator_id),
                )
            )
        if i % 20 == 0:
            logger.info(
                "pairs %s: %d/%d campaigns, %d pairs, %.0fs",
                split,
                i,
                len(campaigns),
                len(out.pairs),
                time.perf_counter() - started,
            )
    logger.info(
        "pairs %s: %d pairs from %d campaigns", split, len(out.pairs), len(out.by_campaign())
    )
    return out


# ---- rungs --------------------------------------------------------------------------------


def _rank(pairs: list[Pair], score: dict[UUID, float]) -> list[UUID]:
    return [
        p.creator_id for p in sorted(pairs, key=lambda p: (-score[p.creator_id], str(p.creator_id)))
    ]


def evaluate_rung(
    name: str, eval_set: PairSet, scorer, *, k: int = 5, top_n: int = 75
) -> Evaluation:
    """``scorer(pairs) -> {creator_id: score}`` per campaign."""
    rankings = {cid: _rank(ps, scorer(ps)) for cid, ps in eval_set.by_campaign().items()}
    return evaluate_rankings(rankings, eval_set.grades, k=k, top_n=top_n)


def reciprocal_scorer(sml_of, *, rerank: bool = False):
    def score(pairs: list[Pair]) -> dict[UUID, float]:
        sml = sml_of(pairs)
        sr: dict[UUID, float] = {}
        for p in pairs:
            profile = profile_for(p.objective)
            sb = brand_side(
                p.features, structured_score=sml[p.creator_id], profile=profile, review=p.review
            )
            sc = creator_side(
                p.features, values_fit=p.values_fit, active_collaborations=p.active_collaborations
            )
            sr[p.creator_id] = reciprocal(sb.score, sc.score)
        if not rerank:
            return sr
        items = [RerankItem(p.creator_id, sr[p.creator_id], p.vector, p.reach_band) for p in pairs]
        order = mmr(items, lam=0.3, floor=0.0)
        return {cid: float(len(order) - i) for i, (cid, _) in enumerate(order)}

    return score


def model_scorer(model: train_ranker.TrainedModel):
    def score(pairs: list[Pair]) -> dict[UUID, float]:
        values = train_ranker.scores_for(model, [p.features for p in pairs])
        return {p.creator_id: v for p, v in zip(pairs, values, strict=True)}

    return score


def rules_scorer(pairs: list[Pair]) -> dict[UUID, float]:
    ranker = RulesRanker()
    return {p.creator_id: ranker.score(p.features) for p in pairs}


def semantic_scorer(pairs: list[Pair]) -> dict[UUID, float]:
    return {p.creator_id: float(p.features["semantic_overall"]) for p in pairs}


# ---- the run -------------------------------------------------------------------------------


def _record(
    db: Session,
    *,
    split: str,
    variant: str,
    evaluation: Evaluation,
    model_version: str | None,
    feature_set: str,
    extra: dict[str, Any],
    notes: str,
) -> None:
    metrics = {
        **evaluation.summary,
        **extra,
        "k": evaluation.k,
        "top_n": evaluation.top_n,
        "feature_set": feature_set,
    }
    db.add(
        ExperimentRun(
            run_name=f"ranker-{split}",
            variant=variant[:48],
            dataset_version=DATASET_VERSION,
            feature_version=FEATURE_VERSION,
            model_version=(model_version or "")[:32] or None,
            split_strategy=SPLIT_STRATEGY,
            metrics=metrics,
            notes=notes or None,
        )
    )
    db.commit()
    REPORT_TABLE.parent.mkdir(parents=True, exist_ok=True)
    if not REPORT_TABLE.exists():
        REPORT_TABLE.write_text(
            "# Ranker ladder runs\n\nAppended by `scripts/train_ladder.py`. Trained on train, "
            "evaluated on validation; candidates are discovery's top-75 per campaign restricted to "
            "pool creators; labels weak-v1 (> 0). `rubric_blind` drops the five features the "
            "rubric is built from.\n\n| when (UTC) | split | feature set | rung | queries | P@5 | R@5 | "
            "NDCG@5 | hit@5 | MAP@75 | R@75 | AUC | model |\n|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|\n",
            encoding="utf-8",
        )
    s = evaluation.summary
    k, n = evaluation.k, evaluation.top_n
    auc = extra.get("auc")
    line = (
        f"| {datetime.now(UTC):%Y-%m-%d %H:%M} | {split} | {feature_set} | {variant} | {int(s['queries'])} | "
        f"{s[f'p@{k}']:.3f} | {s[f'r@{k}']:.3f} | {s[f'ndcg@{k}']:.3f} | {s[f'hit@{k}']:.3f} | "
        f"{s[f'map@{n}']:.3f} | {s[f'r@{n}']:.3f} | {'' if auc is None else f'{auc:.3f}'} | {model_version or ''} |\n"
    )
    with REPORT_TABLE.open("a", encoding="utf-8") as f:
        f.write(line)


def run(
    *,
    train_split: str = "train",
    eval_split: str = "validation",
    feature_set: str = "full",
    top_n: int = 75,
    k: int = 5,
    register: bool = True,
    allow_test: bool = False,
) -> dict[str, Any]:
    with WorkSessionLocal() as db:
        train_set = build_pairs(db, train_split, top_n=top_n)
        eval_set = build_pairs(db, eval_split, top_n=top_n, allow_test=allow_test)
        eval_rows = [p.features for p in eval_set.pairs]
        eval_labels = [p.label for p in eval_set.pairs]
        stamp = datetime.now(UTC).strftime("%Y%m%d")
        results: dict[str, Any] = {}

        def record(variant, evaluation, model_version=None, extra=None, notes=""):
            _record(
                db,
                split=eval_split,
                variant=variant,
                evaluation=evaluation,
                model_version=model_version,
                feature_set=feature_set,
                extra=extra or {},
                notes=notes,
            )
            results[variant] = evaluation.summary | (extra or {})
            logger.info("%s: %s", variant, json.dumps(results[variant]))

        # E1 and the semantic-only reference need no training.
        record(
            "E1-rules",
            evaluate_rung("E1", eval_set, rules_scorer, k=k, top_n=top_n),
            "rules-v1",
            {"auc": train_ranker.auc(eval_labels, [RulesRanker().score(r) for r in eval_rows])},
        )
        record(
            "semantic-only",
            evaluate_rung("sem", eval_set, semantic_scorer, k=k, top_n=top_n),
            None,
            {"auc": train_ranker.auc(eval_labels, [r["semantic_overall"] for r in eval_rows])},
        )

        trained: dict[str, train_ranker.TrainedModel] = {}
        rows = [p.features for p in train_set.pairs]
        labels = [p.label for p in train_set.pairs]
        for rung, algorithm in train_ranker.LADDER:
            model = train_ranker.train(
                rows, labels, rung=rung, algorithm=algorithm, feature_set=feature_set
            )
            trained[rung] = model
            version = f"{algorithm[:8]}-{feature_set[:6]}-{stamp}"[:32]
            evaluation = evaluate_rung(rung, eval_set, model_scorer(model), k=k, top_n=top_n)
            record(
                f"{rung}-{algorithm}",
                evaluation,
                version,
                {
                    "auc": train_ranker.auc(eval_labels, train_ranker.scores_for(model, eval_rows)),
                    "train_rows": model.train_rows,
                    "train_positives": model.positives,
                    "importance": train_ranker.feature_importance(model),
                },
            )

        # E5 / E6: the best trained rung inside the reciprocal combination, then re-ranked.
        best_rung = max(
            ("E2", "E3", "E4"),
            key=lambda r: results[f"{r}-{dict(train_ranker.LADDER)[r]}"][f"ndcg@{k}"],
        )
        best = trained[best_rung]
        sml_of = model_scorer(best)
        record(
            f"E5-reciprocal({best_rung})",
            evaluate_rung("E5", eval_set, reciprocal_scorer(sml_of), k=k, top_n=top_n),
            None,
        )
        record(
            f"E6-rerank({best_rung})",
            evaluate_rung("E6", eval_set, reciprocal_scorer(sml_of, rerank=True), k=k, top_n=top_n),
            None,
        )

        if register:
            version = f"{best.algorithm[:8]}-{feature_set[:6]}-{stamp}"[:32]
            path = train_ranker.save(best, ARTIFACTS / f"{version}.joblib")
            existing = db.execute(
                text("SELECT id FROM model_versions WHERE model_version = :v"), {"v": version}
            ).first()
            if existing is None:
                db.add(
                    ModelVersion(
                        model_version=version,
                        algorithm=best.algorithm,
                        feature_version=FEATURE_VERSION,
                        trained_at=datetime.now(UTC),
                        train_rows=best.train_rows,
                        metrics=results[f"{best_rung}-{best.algorithm}"],
                        artifact_path=str(path),
                        is_active=False,
                    )
                )
                db.commit()
            results["registered"] = {
                "model_version": version,
                "artifact": str(path),
                "is_active": False,
            }
        results["pairs"] = {
            "train": len(train_set.pairs),
            "eval": len(eval_set.pairs),
            "train_positive_share": round(sum(labels) / max(len(labels), 1), 3),
        }
        return results
