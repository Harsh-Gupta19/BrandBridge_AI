"""Matching evaluation harness (Phase 9): the same eligibility-v4 and PairEngine, scored on the
labelled pairs of one split, ranked per campaign, measured with bootstrap CIs.

* Labels: ``pair_labels.ml_split``; every label's split must equal its campaign's brand split.
  Train is ``pairs-v4-ai-train`` and validation ``pairs-v4-ai-val`` (AI ratings: validation
  measures agreement with the AI rater); test is the human sets ``pairs-v1-human`` and
  ``pairs-v2-human-adj`` (ratings averaged per pair; the only agreement with people), with
  ``pairs-v2-rubric`` reported separately. Any other arrangement is refused.
* Facts are loaded as of now (PairScoringService.campaign_inputs); the reach / engagement pool is
  the shared pool of Phase 7. Nothing is written to match_scores.
* A labelled pair that eligibility-v4 EXCLUDES has no score and is ranked last (by creator id).
* Writes (experiment_runs, model_versions) happen only through ``log_run`` / ``add_candidate``,
  which the scripts call after the typed confirmation.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.matching.config import MatchingConfig, load_matching_config
from app.ml.evaluation import metrics as m
from app.repositories.evaluation_repo import EvaluationRepository
from app.schemas.matching import PairResult
from app.services import eligibility_v4 as rules
from app.services.pair_engine import PairEngine, best_account, cosine, usable
from app.services.pair_scoring import CampaignInputs, PairScoringService

SPLITS = ("train", "validation", "test")
SOURCES = {
    "train": ("pairs-v4-ai-train",),
    "validation": ("pairs-v4-ai-val",),
    "test": ("pairs-v1-human", "pairs-v2-human-adj"),
}
RUBRIC_SOURCE = "pairs-v2-rubric"  # test only, reported separately
AI_PREFIX = "pairs-v4-ai"
HUMAN_SOURCES = ("pairs-v1-human", "pairs-v2-human-adj", RUBRIC_SOURCE)
SPLIT_STRATEGY = "splits_v1"
R5, R8 = "BUDGET", "FOLLOWERS"  # eligibility-v4 rule codes
UNSURE_MARK = "[unsure]"
SPLIT_NOTE = {
    "train": "training fit (AI labels)",
    "validation": "agreement with the AI rater, not with people",
    "test": "agreement with people (human labels)",
}


class EvaluationRefused(Exception):
    """The labels do not allow this run; nothing was evaluated."""


# ---- labels (pure) --------------------------------------------------------------------------


@dataclass(frozen=True)
class Label:
    campaign_id: UUID
    creator_id: UUID
    brand_rating: float
    creator_rating: float
    unsure: bool
    sources: tuple[str, ...]
    ids: tuple[str, ...]  # pair_labels ids averaged into this pair


def check_labels(rows: Sequence[Mapping[str, Any]], held_out: Iterable[str]) -> list[str]:
    """Every problem that refuses a run (empty = fine)."""
    held = {str(c) for c in held_out}
    problems: list[str] = []
    by_source: dict[str, set[str]] = defaultdict(set)
    counts: Counter[str] = Counter()
    for row in rows:
        split, source = row["ml_split"], row["label_source"]
        by_source[source].add(str(split))
        if split is None:
            counts["label without a split"] += 1
        elif split != row["brand_split"]:
            counts["label split differs from its brand split"] += 1
        if source.startswith(AI_PREFIX) and split == "test":
            counts["AI label on test"] += 1
        if source in HUMAN_SOURCES and split != "test":
            counts["human label outside test"] += 1
        if split in ("train", "validation") and str(row["creator_id"]) in held:
            counts["held-out creator in a train / validation label"] += 1
        if split in SOURCES and source not in SOURCES[split] and source != RUBRIC_SOURCE:
            counts[f"source {source} on {split}"] += 1
    for source, splits in by_source.items():
        if len(splits) > 1:
            problems.append(f"source {source} spans splits {sorted(splits)}")
    problems += [f"{what}: {n}" for what, n in sorted(counts.items())]
    return problems


# On test, a pair with a pairs-v2-human-adj label takes that label (averaged if several);
# otherwise its pairs-v1-human ratings are averaged (docs/matching/final_test_plan.md).
OVERRIDING_SOURCE = "pairs-v2-human-adj"


def labels_for(rows: Sequence[Mapping[str, Any]], split: str, *, drop_unsure: bool = False,
               sources: Sequence[str] | None = None) -> list[Label]:
    """The split's labels, one per pair: ratings averaged when a pair has several; on test an
    adjudicated (pairs-v2-human-adj) label replaces the pair's pairs-v1-human ones."""
    wanted = set(sources or SOURCES[split])
    grouped: dict[tuple[UUID, UUID], list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        if row["ml_split"] == split and row["label_source"] in wanted:
            unsure = str(row.get("rationale") or "").startswith(UNSURE_MARK)
            if drop_unsure and unsure:
                continue
            grouped[(row["campaign_id"], row["creator_id"])].append(row)
    out = []
    for (campaign_id, creator_id), group in sorted(grouped.items(), key=lambda kv: str(kv[0])):
        if any(r["label_source"] == OVERRIDING_SOURCE for r in group):
            group = [r for r in group if r["label_source"] == OVERRIDING_SOURCE]
        out.append(Label(
            campaign_id=campaign_id, creator_id=creator_id,
            brand_rating=math.fsum(float(r["brand_rating"]) for r in group) / len(group),
            creator_rating=math.fsum(float(r["creator_rating"]) for r in group) / len(group),
            unsure=any(str(r.get("rationale") or "").startswith(UNSURE_MARK) for r in group),
            sources=tuple(sorted({r["label_source"] for r in group})),
            ids=tuple(sorted(str(r["id"]) for r in group)),
        ))
    return out


def dataset_version(labels: Sequence[Label]) -> str:
    """A 32-character hash of the label set (ids and ratings)."""
    text = "\n".join(f"{','.join(lb.ids)}:{lb.brand_rating}:{lb.creator_rating}"
                     for lb in sorted(labels, key=lambda lb: lb.ids))
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def label_summary(labels: Sequence[Label]) -> dict[str, Any]:
    pos = m.POSITIVE
    return {
        "pairs": len(labels),
        "campaigns": len({lb.campaign_id for lb in labels}),
        "brand_positive": sum(lb.brand_rating >= pos for lb in labels),
        "creator_positive": sum(lb.creator_rating >= pos for lb in labels),
        "mutual_positive": sum(min(lb.brand_rating, lb.creator_rating) >= pos for lb in labels),
        "unsure": sum(lb.unsure for lb in labels),
        "unsure_share": round(sum(lb.unsure for lb in labels) / len(labels), 4) if labels else 0,
        "sources": dict(Counter(s for lb in labels for s in lb.sources)),
    }


# ---- variants (pure) ------------------------------------------------------------------------


@dataclass(frozen=True)
class Variant:
    name: str
    description: str
    score: str  # popularity | cosine | brand | reciprocal
    rules: bool = True  # excluded pairs ranked last
    gate: bool = False  # pairs below the creator-side gate after those above it
    config: MatchingConfig | None = None  # None: the base (hand) configuration


def config_hash(config: MatchingConfig) -> str:
    data = json.dumps(config.scoring.model_dump(mode="json"), sort_keys=True)
    return hashlib.sha256(f"{config.combined_sha256}\n{data}".encode()).hexdigest()


def with_scoring(config: MatchingConfig, **changes: Any) -> MatchingConfig:
    """A copy of the configuration with scoring fields replaced (validated)."""
    from app.core.matching.config import ScoringConfig

    data = config.scoring.model_dump()
    data.update(changes)
    return config.model_copy(update={"scoring": ScoringConfig.model_validate(data)})


def _renormalised(weights: Mapping[str, float], drop: str) -> dict[str, float]:
    kept = {k: (0.0 if k == drop else v) for k, v in weights.items()}
    total = math.fsum(kept.values())
    out = {k: round(v / total, 6) for k, v in kept.items()}
    largest = max(out, key=lambda k: out[k])
    out[largest] = 1.0 - math.fsum(v for k, v in out.items() if k != largest)
    return out


def ablation_configs(base: MatchingConfig) -> dict[str, MatchingConfig]:
    """Single-factor ablations of E5 (hand weights)."""
    no_budget = with_scoring(base, brand_side={
        o: _renormalised(w, "budget_fit") for o, w in base.scoring.brand_side.items()})
    raw_cosine = with_scoring(base, similarity_rescale={"low": 0.0, "high": 1.0})
    cf = base.scoring.content_fit.model_dump()
    rest = math.fsum(cf[k] for k in ("best_cluster", "profile_sim", "category_share"))
    no_intent = with_scoring(base, content_fit={
        **cf, "intent_fit": 0.0,
        "best_cluster": cf["best_cluster"] / rest, "profile_sim": cf["profile_sim"] / rest,
        "category_share": 1.0 - (cf["best_cluster"] + cf["profile_sim"]) / rest})
    return {"no_budget_fit": no_budget, "raw_cosine": raw_cosine, "no_intent_fit": no_intent}


def variants(base: MatchingConfig, learned: MatchingConfig | None = None) -> list[Variant]:
    ab = ablation_configs(base)
    out = [
        Variant("E1", "popularity (followers on the campaign's platforms), no rules",
                "popularity", rules=False),
        Variant("E2", "rules + popularity", "popularity"),
        Variant("E3", "rules + profile cosine (raw)", "cosine"),
        Variant("E4", "rules + Sb (hand weights)", "brand"),
        Variant("E5", "rules + Sr (hand weights), gate on", "reciprocal", gate=True),
    ]
    if learned is not None:
        brand_only = with_scoring(base, brand_side=learned.scoring.brand_side)
        out.append(Variant("E5b-brand", "rules + Sr (learned brand side, hand creator side), "
                           "gate on", "reciprocal", gate=True, config=brand_only))
        out.append(Variant("E5b", "rules + Sr (learned weights), gate on", "reciprocal",
                           gate=True, config=learned))
    out += [
        Variant("E5-no_budget_fit", "E5 without budget_fit (brand weights renormalised)",
                "reciprocal", gate=True, config=ab["no_budget_fit"]),
        Variant("E5-raw_cosine", "E5 with raw cosine instead of the calibrated one",
                "reciprocal", gate=True, config=ab["raw_cosine"]),
        Variant("E5-gate_off", "E5 with the creator-side gate off", "reciprocal"),
        Variant("E5-no_intent_fit", "E5 without intent_fit inside content_fit",
                "reciprocal", gate=True, config=ab["no_intent_fit"]),
    ]
    return out


# ---- scoring and ranking (pure) -------------------------------------------------------------


@dataclass(frozen=True)
class Case:
    """One campaign: its loaded inputs and its labels."""

    campaign_id: UUID
    loaded: CampaignInputs
    labels: list[Label]


@dataclass(frozen=True)
class Ranked:
    label: Label
    result: PairResult
    followers: float | None
    cosine: float | None


def score_case(case: Case, config: MatchingConfig, engine: PairEngine | None = None
               ) -> dict[UUID, PairResult]:
    engine = engine or PairEngine()
    loaded = case.loaded
    return {lb.creator_id: engine.score(loaded.inputs[lb.creator_id], config, loaded.pool,
                                        eligibility=loaded.run.pairs[lb.creator_id])
            for lb in case.labels}


def _followers(case: Case, creator_id: UUID) -> float | None:
    pair = case.loaded.inputs[creator_id].pair
    account = best_account(pair.creator, pair.campaign.platforms)
    return float(account.followers) if account and account.followers is not None else None


def _cosine(case: Case, creator_id: UUID) -> float | None:
    scoring = case.loaded.inputs[creator_id].scoring
    if not usable(scoring.creator_vector) or not usable(scoring.campaign_vector):
        return None
    return cosine(scoring.creator_vector.values, scoring.campaign_vector.values)


def rank(case: Case, variant: Variant, results: Mapping[UUID, PairResult]) -> list[Ranked]:
    """The campaign's labelled pairs in the variant's order. Missing scores sort last within
    their group; ties break by creator id."""
    items = [Ranked(lb, results[lb.creator_id], _followers(case, lb.creator_id),
                    _cosine(case, lb.creator_id)) for lb in case.labels]

    def value(item: Ranked) -> float | None:
        r = item.result
        return {"popularity": item.followers, "cosine": item.cosine,
                "brand": r.brand_side_score, "reciprocal": r.reciprocal_score}[variant.score]

    def key(item: Ranked) -> tuple:
        excluded = variant.rules and not item.result.scored
        below = (variant.gate and item.result.scored and item.result.components.gate is not None
                 and item.result.components.gate.state != "PASS")
        v = value(item)
        return (excluded, below, v is None, -(v or 0.0), str(item.label.creator_id))

    return sorted(items, key=key)


@dataclass
class VariantResult:
    variant: Variant
    per_campaign: dict[str, dict[str, float | None]] = field(default_factory=dict)
    summary: dict[str, Any] = field(default_factory=dict)


METRIC_KEYS = ("ndcg5_brand", "ndcg5_creator", "ndcg5_mutual", "mismatch5", "mismatch2")
# With about four labelled pairs per campaign the top 5 is the whole list: mismatch@5 and
# exposure@5 are then the same for every order. @2 (half the list) is reported next to them.
SHORT_K = 2


def evaluate(cases: Sequence[Case], variant: Variant, base: MatchingConfig, *, k: int = 5,
             scored: Callable[[Case, MatchingConfig], Mapping[UUID, PairResult]] | None = None
             ) -> VariantResult:
    config = variant.config or base
    scorer = scored or (lambda case, cfg: score_case(case, cfg))
    out = VariantResult(variant)
    bands: list[list[str]] = []
    pairs = scored_pairs = 0
    coverage_b: list[float] = []
    coverage_c: list[float] = []
    for case in cases:
        ranked = rank(case, variant, scorer(case, config))
        brand = [x.label.brand_rating for x in ranked]
        creator = [x.label.creator_rating for x in ranked]
        mutual = [min(b, c) for b, c in zip(brand, creator, strict=True)]
        out.per_campaign[str(case.campaign_id)] = {
            "ndcg5_brand": m.ndcg_at_k(brand, k),
            "ndcg5_creator": m.ndcg_at_k(creator, k),
            "ndcg5_mutual": m.ndcg_at_k(mutual, k),
            "mismatch5": m.mismatch_at_k(brand, creator, k),
            "mismatch2": m.mismatch_at_k(brand, creator, SHORT_K),
        }
        bands.append([m.follower_band(x.followers) for x in ranked])
        for x in ranked:
            pairs += 1
            if x.result.scored and x.result.components.coverage is not None:
                scored_pairs += 1
                coverage_b.append(x.result.components.coverage.brand)
                coverage_c.append(x.result.components.coverage.creator)
    summary: dict[str, Any] = {
        key: m.bootstrap({c: v[key] for c, v in out.per_campaign.items()}).as_dict()
        for key in METRIC_KEYS
    }
    summary["undefined_campaigns"] = {
        key: sum(v[key] is None for v in out.per_campaign.values()) for key in METRIC_KEYS}
    summary["exposure_top5"] = m.exposure(bands, k)
    summary["exposure_top2"] = m.exposure(bands, SHORT_K)
    summary["coverage"] = {
        "scored_share": round(scored_pairs / pairs, 4) if pairs else None,
        "mean_brand_evidence": round(math.fsum(coverage_b) / len(coverage_b), 4)
        if coverage_b else None,
        "mean_creator_evidence": round(math.fsum(coverage_c) / len(coverage_c), 4)
        if coverage_c else None,
    }
    summary["config_sha256"] = config_hash(config)
    out.summary = summary
    return out


def exclusion_report(cases: Sequence[Case]) -> dict[str, Any]:
    """False exclusions: labelled positives that eligibility-v4 EXCLUDES (they rank last in
    every rule variant), with the rules that exclude them."""
    pos = m.POSITIVE
    totals: Counter[str] = Counter()
    by_rule: Counter[str] = Counter()
    by_side_rule: dict[str, Counter[str]] = {s: Counter() for s in ("brand", "creator", "mutual")}
    for case in cases:
        for lb in case.labels:
            result = case.loaded.run.pairs[lb.creator_id]
            excluded = result.status == rules.PairStatus.EXCLUDED
            for side, positive in (("brand", lb.brand_rating >= pos),
                                   ("creator", lb.creator_rating >= pos),
                                   ("mutual", min(lb.brand_rating, lb.creator_rating) >= pos)):
                if positive:
                    totals[f"{side}_positive"] += 1
                    if excluded:
                        totals[f"{side}_positive_excluded"] += 1
                        for o in result.outcomes:
                            if o.outcome == rules.Outcome.FAIL:
                                by_side_rule[side][o.code] += 1
            if excluded:
                totals["excluded_pairs"] += 1
                if max(lb.brand_rating, lb.creator_rating) >= pos:
                    for o in result.outcomes:
                        if o.outcome == rules.Outcome.FAIL:
                            by_rule[o.code] += 1
            totals["pairs"] += 1
    rate = {side: (round(totals[f"{side}_positive_excluded"] / totals[f"{side}_positive"], 4)
                   if totals[f"{side}_positive"] else None)
            for side in ("brand", "creator", "mutual")}
    return {"counts": dict(totals), "false_exclusion_rate": rate,
            "rules_excluding_a_positive": dict(by_rule.most_common()),
            "positives_excluded_by_side_and_rule": {
                s: dict(c.most_common()) for s, c in by_side_rule.items()},
            # R5 budget and R8 followers, shown on their own (a pair can fail several rules)
            "r5_budget": {s: by_side_rule[s].get(R5, 0) for s in by_side_rule},
            "r8_followers": {s: by_side_rule[s].get(R8, 0) for s in by_side_rule}}


def random_baseline(cases: Sequence[Case], k: int = 5) -> dict[str, Any]:
    """Expected NDCG@k of a random order of each campaign's labelled pairs, with the CI."""
    per: dict[str, dict[str, float | None]] = {}
    for case in cases:
        b = [lb.brand_rating for lb in case.labels]
        c = [lb.creator_rating for lb in case.labels]
        per[str(case.campaign_id)] = {
            "ndcg5_brand": m.random_ndcg_at_k(b, k), "ndcg5_creator": m.random_ndcg_at_k(c, k),
            "ndcg5_mutual": m.random_ndcg_at_k([min(x, y) for x, y in zip(b, c, strict=True)], k)}
    return {key: m.bootstrap({cid: v[key] for cid, v in per.items()}).as_dict()
            for key in ("ndcg5_brand", "ndcg5_creator", "ndcg5_mutual")}


def labels_per_campaign(cases: Sequence[Case]) -> dict[str, float]:
    sizes = [len(c.labels) for c in cases]
    return {"min": min(sizes), "max": max(sizes), "mean": round(sum(sizes) / len(sizes), 2)} \
        if sizes else {}


def band_baseline(cases: Sequence[Case]) -> dict[str, float]:
    """Follower bands of all labelled pairs (what exposure is compared with)."""
    counts = Counter(m.follower_band(_followers(c, lb.creator_id))
                     for c in cases for lb in c.labels)
    total = sum(counts.values())
    return {b: round(n / total, 4) for b, n in sorted(counts.items())} if total else {}


# ---- features for training (pure) -----------------------------------------------------------


def feature_rows(cases: Sequence[Case], results: Mapping[UUID, Mapping[UUID, PairResult]]
                 ) -> tuple[list[dict[str, Any]], int]:
    """Per scored labelled pair: objective, feature values / missing flags per side and the
    ratings. Returns (rows, excluded pairs left out)."""
    rows = []
    excluded = 0
    for case in cases:
        for lb in case.labels:
            r = results[case.campaign_id][lb.creator_id]
            if not r.scored:
                excluded += 1
                continue
            rows.append({
                "campaign_id": str(case.campaign_id), "objective": r.objective,
                "brand": {f.name: (f.value, f.confidence == 0) for f in r.components.brand},
                "creator": {f.name: (f.value, f.confidence == 0) for f in r.components.creator},
                "brand_rating": lb.brand_rating, "creator_rating": lb.creator_rating,
                "unsure": lb.unsure,
            })
    return rows, excluded


# ---- loading and logging (database) ---------------------------------------------------------


class MatchingEvaluationService:
    def __init__(self, db: Session, config: MatchingConfig | None = None) -> None:
        self._db = db
        self._config = config or load_matching_config()
        self._repo = EvaluationRepository(db)
        self._scoring = PairScoringService(db, self._config)

    @property
    def config(self) -> MatchingConfig:
        return self._config

    def label_rows(self) -> list[dict[str, Any]]:
        return self._repo.pair_labels()

    def checked_labels(self, split: str, held_out: Iterable[str], *, drop_unsure: bool = False,
                       allow_test: bool = False) -> tuple[list[Label], list[dict[str, Any]]]:
        """The split's labels after every check; raises EvaluationRefused otherwise."""
        if split not in SPLITS:
            raise EvaluationRefused(f"unknown split {split!r}")
        if split == "test" and not allow_test:
            raise EvaluationRefused("the test split runs only with --final-test, after 'final test'")
        rows = self.label_rows()
        problems = check_labels(rows, held_out)
        if problems:
            raise EvaluationRefused("; ".join(problems))
        return labels_for(rows, split, drop_unsure=drop_unsure), rows

    def load_cases(self, labels: Sequence[Label]) -> tuple[list[Case], list[str]]:
        """One Case per campaign. Campaigns whose facts cannot be loaded are listed, not used."""
        by_campaign: dict[UUID, list[Label]] = defaultdict(list)
        for lb in labels:
            by_campaign[lb.campaign_id].append(lb)
        cases, skipped = [], []
        for campaign_id in sorted(by_campaign, key=str):
            group = by_campaign[campaign_id]
            try:
                loaded = self._scoring.campaign_inputs(
                    campaign_id, creator_ids=[lb.creator_id for lb in group],
                    require_confirmed=False)
            except (KeyError, rules.EligibilityV4Error) as error:
                skipped.append(f"{campaign_id}: {error}")
                continue
            present = [lb for lb in group if lb.creator_id in loaded.inputs]
            if len(present) < len(group):
                skipped.append(f"{campaign_id}: {len(group) - len(present)} creators missing")
            if present:
                cases.append(Case(campaign_id, loaded, present))
        return cases, skipped

    def log_run(self, *, run_name: str, variant: str, dataset: str, split: str,
                metrics: dict[str, Any], model_version: str | None, notes: str) -> UUID:
        run = self._repo.add_experiment_run(
            run_name=run_name[:80], variant=variant[:48], dataset_version=dataset[:32],
            feature_version=self._config.scoring.feature_version,
            model_version=(model_version or self._config.scoring.version)[:32],
            split_strategy=SPLIT_STRATEGY, metrics={"split": split, **metrics}, notes=notes)
        return run.id

    def add_candidate(self, **values: Any) -> UUID:
        if self._repo.model_version_exists(values["model_version"]):
            raise EvaluationRefused(f"model_version {values['model_version']} already exists")
        return self._repo.add_model_version(task="match_ranker", status="candidate",
                                            is_active=False, **values).id

    def commit(self) -> None:
        self._db.commit()
