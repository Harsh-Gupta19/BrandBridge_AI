"""Learned weights for the pair engine (Phase 9): fit on TRAIN, tune the L2 strength on
VALIDATION, compare with the hand weights on VALIDATION. Never touches eligibility-v4 (rule
thresholds, R5) or the gate; only brand_side and creator_side change.

The features are the engine's own (PairResult components) under the hand configuration: the
values do not depend on the weights, so one scoring pass gives the training rows.
Validation numbers measure agreement with the AI rater, not with people.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.core.matching.config import BRAND_COMPONENTS, CREATOR_COMPONENTS, MatchingConfig
from app.ml.evaluation import metrics as m
from app.ml.training.weights import Row, SideWeights, learn_brand, learn_creator
from app.schemas.matching import PairResult
from app.services.matching_evaluation import (
    Case,
    Variant,
    evaluate,
    feature_rows,
    score_case,
    with_scoring,
)

L2_GRID = (1e-4, 1e-3, 1e-2, 1e-1, 1.0)
PRIMARY = "ndcg5_mutual"
# deal_model_fit is flagged when its learned weight is this many times its hand weight, or the
# largest creator-side weight: the card deal types are partly synthetic (Phase 1a).
DEAL_FLAG_RATIO = 2.0


def rows_for(rows: Sequence[Mapping[str, Any]], side: str) -> list[Row]:
    rating = "brand_rating" if side == "brand" else "creator_rating"
    out = []
    for r in rows:
        feats = r[side]
        out.append(Row(values={f: float(v) for f, (v, _) in feats.items()},
                       missing={f: bool(miss) for f, (_, miss) in feats.items()},
                       y=int(r[rating] >= m.POSITIVE),
                       objective=r["objective"] if side == "brand" else ""))
    return out


def learned_config(base: MatchingConfig, brand: SideWeights, creator: SideWeights,
                   learned_from: dict[str, Any]) -> MatchingConfig:
    """scoring-v2: learned brand weights for the objectives with labels (the others keep their
    hand weights), learned creator weights (hand weights if the fit gave none)."""
    brand_side = {o: dict(w) for o, w in base.scoring.brand_side.items()}
    brand_side.update({o: dict(w) for o, w in brand.weights.items()})
    creator_side = dict(creator.weights.get("", base.scoring.creator_side))
    return with_scoring(base, version="scoring-v2", brand_side=brand_side,
                        creator_side=creator_side, learned_from=learned_from)


@dataclass
class Trial:
    l2: float
    brand: SideWeights
    creator: SideWeights
    config: MatchingConfig
    validation: dict[str, Any]
    per_campaign: dict[str, dict[str, float | None]]


def _scored(cases: Sequence[Case], base: MatchingConfig) -> dict[UUID, dict[UUID, PairResult]]:
    return {c.campaign_id: score_case(c, base) for c in cases}


def train_and_tune(train: Sequence[Case], validation: Sequence[Case], base: MatchingConfig, *,
                   drop_unsure: bool = False, grid: Sequence[float] = L2_GRID,
                   dataset: str = "") -> dict[str, Any]:
    """Fit for every L2 strength, keep the best on validation (PRIMARY, ties -> stronger L2),
    and compare it with the hand weights on validation (paired bootstrap of the difference)."""
    train_results = _scored(train, base)
    rows, excluded = feature_rows(train, train_results)
    if drop_unsure:
        rows = [r for r in rows if not r["unsure"]]
    brand_rows, creator_rows = rows_for(rows, "brand"), rows_for(rows, "creator")
    hand = evaluate(validation, Variant("E5", "hand", "reciprocal", gate=True), base)
    trials: list[Trial] = []
    for l2 in grid:
        brand = learn_brand(brand_rows, BRAND_COMPONENTS, l2)
        creator = learn_creator(creator_rows, CREATOR_COMPONENTS, l2)
        config = learned_config(base, brand, creator, {"status": "candidate", "l2": l2})
        result = evaluate(validation, Variant("E5b", "learned", "reciprocal", gate=True,
                                              config=config), base)
        trials.append(Trial(l2, brand, creator, config, result.summary, result.per_campaign))
    best = max(trials, key=lambda t: ((t.validation[PRIMARY]["mean"] or -1.0), t.l2))
    differences = {
        key: m.paired_difference({c: v[key] for c, v in hand.per_campaign.items()},
                                 {c: v[key] for c, v in best.per_campaign.items()}).as_dict()
        for key in ("ndcg5_brand", "ndcg5_creator", "ndcg5_mutual", "mismatch5", "mismatch2")
    }
    low = differences[PRIMARY]["ci95"][0]
    adopt = bool(low is not None and low > 0)
    fit_train_hand = evaluate(train, Variant("E5", "hand", "reciprocal", gate=True), base)
    fit_train_learned = evaluate(train, Variant("E5b", "learned", "reciprocal", gate=True,
                                                config=best.config), base)
    learned_from = {
        "status": "candidate",
        "dataset_sha": dataset,
        "trained_on": "pairs-v4-ai-train" + (" without unsure" if drop_unsure else ""),
        "tuned_on": "pairs-v4-ai-val (agreement with the AI rater, not with people)",
        "n_brand": len(brand_rows), "n_creator": len(creator_rows),
        "positives_brand": sum(r.y for r in brand_rows),
        "positives_creator": sum(r.y for r in creator_rows),
        "excluded_train_pairs_left_out": excluded,
        "l2": best.l2,
        "brand_mode": best.brand.mode,
        "objectives_kept_hand": sorted(set(base.scoring.brand_side) - set(best.brand.weights)),
        "date": datetime.now(UTC).date().isoformat(),
        "validation": {k: best.validation[k] for k in ("ndcg5_brand", "ndcg5_creator",
                                                         "ndcg5_mutual", "mismatch5")},
    }
    config = learned_config(base, best.brand, best.creator, learned_from)
    return {
        "drop_unsure": drop_unsure,
        "rows": {"brand": len(brand_rows), "creator": len(creator_rows),
                 "excluded_left_out": excluded},
        "grid": [{"l2": t.l2, PRIMARY: t.validation[PRIMARY],
                  "brand_mode": t.brand.mode,
                  "converged": all(f.converged for f in t.brand.fits + t.creator.fits)}
                 for t in trials],
        "chosen_l2": best.l2,
        "weights": weights_table(base, config),
        "coefficients": {
            "brand": [{"columns": f.coef, "intercept": f.intercept, "n": f.n,
                       "positives": f.positives, "log_loss": f.log_loss} for f in best.brand.fits],
            "creator": [{"columns": f.coef, "intercept": f.intercept, "n": f.n,
                         "positives": f.positives, "log_loss": f.log_loss}
                        for f in best.creator.fits],
        },
        "deal_model_fit": deal_flag(base, config),
        "validation": {"hand_E5": hand.summary, "learned_E5b": best.validation,
                       "difference_learned_minus_hand": differences,
                       "note": "agreement with the AI rater, not with people"},
        "training_fit": {"note": "training fit (AI labels)", "hand_E5": fit_train_hand.summary,
                         "learned_E5b": fit_train_learned.summary},
        "adopt": adopt,
        "adopt_rule": f"validation {PRIMARY} difference CI above 0",
        "config": config,
    }


def weights_table(base: MatchingConfig, learned: MatchingConfig) -> dict[str, Any]:
    brand = {o: {f: {"hand": base.scoring.brand_side[o][f],
                     "learned": learned.scoring.brand_side[o][f]} for f in BRAND_COMPONENTS}
             for o in base.scoring.brand_side}
    creator = {f: {"hand": base.scoring.creator_side[f],
                   "learned": learned.scoring.creator_side[f]} for f in CREATOR_COMPONENTS}
    return {"brand": brand, "creator": creator}


def deal_flag(base: MatchingConfig, learned: MatchingConfig) -> dict[str, Any]:
    hand = base.scoring.creator_side["deal_model_fit"]
    weight = learned.scoring.creator_side["deal_model_fit"]
    largest = max(learned.scoring.creator_side.values())
    flagged = weight >= DEAL_FLAG_RATIO * hand or (weight > 0 and math.isclose(weight, largest))
    return {"hand": hand, "learned": weight, "flagged": flagged,
            "why": ("unusually large: at least twice the hand weight or the largest creator-side "
                    "weight; the card deal types are partly synthetic (Phase 1a)")
            if flagged else None}
