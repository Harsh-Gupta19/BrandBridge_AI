"""The pair engine: one pure function scores a campaign-creator pair the same way for Discover,
Opportunities and evaluation (Matching v3.1 design §6-§8).

    rules (eligibility-v4) -> features -> Sb and Sc (weighted sums) -> Sr (harmonic) -> gate

No SQL and no commits here: the caller loads ``PairInput`` and the pool statistics. ELIGIBLE and
REVIEW pairs are scored; an EXCLUDED pair comes back with its rules only.

Rules of the scoring itself:
- every feature is in 0-1 and Sb / Sc are exactly the sum of weight x value (weights from
  scoring-v1.yaml, by the campaign's objective); nothing is rounded before it is stored;
- a missing signal takes the neutral prior with confidence 0 and no weight is ever re-scaled;
  coverage = sum of weight x confidence shows how much real evidence a side has;
- profile similarity reads the creator and campaign vectors of the pinned encoder only; cluster,
  summary and cluster-engagement signals are used only when all content models are active;
- category values are compared as taxonomy ids with the config's relatedness;
- OAuth status and INFO notes never change a number: they are evidence only.
"""

from __future__ import annotations

import math
import uuid
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from app.core import content_policy, taxonomy
from app.core.matching.config import IntentSettings, MatchingConfig
from app.core.taxonomy.normalise import (
    TaxonomyRef,
    best_related,
    normalise_category,
    preference_refs,
)
from app.ml.content.signals import UNCLEAR_INTENTS
from app.ml.inference import reciprocal
from app.ml.inference.reciprocal import ClusterHit, clamp
from app.ml.labels.pair_sampler import band as follower_band
from app.schemas.matching import (
    Components,
    Coverage,
    EvidenceItem,
    Feature,
    Gate,
    PairResult,
    Price,
    Versions,
)
from app.services import eligibility_v4 as rules
from app.services.brief_reader import read_intents
from app.services.budget_policy import BudgetInputError, PriceBand
from app.services.stretch_policy import (
    BUDGET_POLICY_VERSION,
    FOLLOWER_POLICY_VERSION,
    budget_fit,
)

if TYPE_CHECKING:
    from app.core.profiling import StageClock

EVIDENCE_NAMESPACE = uuid.UUID("5a0e6c1e-2f3b-4f58-9d0f-6b2f7c1d9a10")
MODELS_NOT_ACTIVE = "models not active"


# ---- what the engine reads besides the eligibility facts -----------------------------------


@dataclass(frozen=True)
class Vector:
    """A stored representation: the engine uses it only if it was made by the pinned encoder."""

    values: Sequence[float]
    encoder_revision: str
    version: str | None = None  # representation_version
    id: uuid.UUID | None = None


@dataclass(frozen=True)
class ClusterSignal:
    """One current content area of the creator."""

    label: str
    share: float
    vector: Vector
    category_id: str | None = None
    engagement: Mapping[str, Any] | None = None  # creator_content_clusters.engagement
    exemplar_item_ids: Sequence[str] = ()
    id: uuid.UUID | None = None


@dataclass(frozen=True)
class ContentSignals:
    """Cluster and summary signals. The loader gives this only when all content models are
    active (ContentSignalsService.matching_summary); otherwise ScoringFacts.content is None."""

    category_shares: Mapping[str, float] = field(default_factory=dict)
    sponsored_share: float | None = None
    clusters: Sequence[ClusterSignal] = ()
    model_ids: Sequence[str] = ()
    intent_shares: Mapping[str, float] | None = None  # Output01 intent, "unclear" left out
    intent_posts: int = 0  # posts behind intent_shares


@dataclass(frozen=True)
class ScoringFacts:
    creator_vector: Vector | None = None
    campaign_vector: Vector | None = None
    creator_categories: Sequence[str] = ()  # what she makes (creator_profiles.categories)
    accepted_categories: Sequence[str] = ()  # what she takes (creator_preferences)
    preferred_categories: Sequence[str] = ()  # campaign_requirements.preferred_categories
    values_similarity: float | None = None  # cosine of her values statement with the brand text
    content: ContentSignals | None = None
    content_reason: str = MODELS_NOT_ACTIVE  # why ``content`` is None


@dataclass(frozen=True)
class PairInput:
    pair: rules.PairFacts
    scoring: ScoringFacts = field(default_factory=ScoringFacts)


def best_account(creator: rules.CreatorFacts, platforms: Iterable[str]) -> rules.Account | None:
    """Her account with the most followers on the campaign's platforms (any platform if none)."""
    wanted = {p.upper() for p in platforms}
    known = [a for a in creator.accounts
             if a.followers is not None and (not wanted or a.platform.upper() in wanted)]
    return max(known, key=lambda a: (a.followers, a.platform)) if known else None


@dataclass(frozen=True)
class PoolStats:
    """Percentiles over the eligible pool of one generate / refresh, computed once."""

    followers: tuple[int, ...] = ()  # sorted
    engagement: Mapping[str, tuple[float, ...]] = field(default_factory=dict)  # band -> sorted
    # What the pool is (recorded in components.versions): every discoverable creator's best
    # account on the campaign's platforms, the same in both directions.
    definition: str = "none"

    @classmethod
    def build(cls, pool: Iterable[rules.CreatorFacts], platforms: Iterable[str]) -> PoolStats:
        return cls.from_accounts((c.accounts for c in pool), platforms)

    @classmethod
    def from_accounts(cls, pool: Iterable[Sequence[rules.Account]],
                      platforms: Iterable[str]) -> PoolStats:
        """From each creator's accounts: her best account on the platforms counts once."""
        platforms = list(platforms)
        followers: list[int] = []
        engagement: dict[str, list[float]] = {}
        for accounts in pool:
            account = best_account(rules.CreatorFacts(uuid.uuid4(), accounts=list(accounts)),
                                   platforms)
            if account is None:
                continue
            followers.append(int(account.followers))
            if account.engagement_rate is not None:
                engagement.setdefault(follower_band(account.followers), []).append(
                    float(account.engagement_rate))
        on = "+".join(sorted({p.upper() for p in platforms})) or "any platform"
        return cls(tuple(sorted(followers)),
                   {b: tuple(sorted(v)) for b, v in engagement.items()},
                   f"discoverable creators, best account on {on}")

    @property
    def size(self) -> int:
        return len(self.followers)

    @staticmethod
    def _percentile(values: Sequence[float], x: float) -> float | None:
        """Mid-rank percentile of x among values (0-1); None for an empty pool."""
        if not values:
            return None
        below, upto = bisect_left(values, x), bisect_right(values, x)
        return (below + (upto - below) / 2) / len(values)

    def followers_percentile(self, n: int) -> float | None:
        return self._percentile(self.followers, n)

    def engagement_percentile(self, followers: int, rate: float) -> float | None:
        return self._percentile(self.engagement.get(follower_band(followers), ()), rate)


# ---- small helpers -------------------------------------------------------------------------


def cosine(a: Sequence[float], b: Sequence[float]) -> float | None:
    dot = math.fsum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(math.fsum(x * x for x in a)) * math.sqrt(math.fsum(y * y for y in b))
    return dot / norm if norm > 0 else None


def usable(vector: Vector | None) -> bool:
    """Only vectors of the pinned encoder revision count; any other revision is missing."""
    return vector is not None and vector.encoder_revision == content_policy.ENCODER_REVISION


def taxonomy_refs(values: Iterable[str | None]) -> list[TaxonomyRef]:
    refs = []
    for value in values:
        ref = normalise_category(value) if value else None
        if ref is not None and not ref.needs_confirmation:
            refs.append(ref)
    return refs


def graded_overlap(wanted: Sequence[TaxonomyRef], made: Sequence[TaxonomyRef]) -> float | None:
    """Average over the wanted categories of the closest one on the other side (taxonomy ids,
    relatedness from scoring-v1.yaml). None when either side has no taxonomy category."""
    if not wanted or not made:
        return None
    return math.fsum(best_related([ref], made) for ref in wanted) / len(wanted)


def lift_value(lift: float) -> float:
    """A cluster's engagement against her own median, squashed: 1.0 -> 0.5, 2.0 -> 0.8."""
    lift = max(0.0, float(lift))
    return lift * lift / (lift * lift + 1.0)


def wanted_intents(objective: str | None, brief: str | None,
                   settings: IntentSettings) -> tuple[dict[str, float], dict[str, list[str]]]:
    """The intents the campaign wants: the objective's distribution from the config, each intent
    named by words in the brief raised by ``word_boost`` once, then renormalised. Returns the
    distribution and the words found."""
    key = str(getattr(objective, "value", objective) or "").upper()
    base = dict(settings.objectives.get(key) or settings.objectives[settings.unknown_objective])
    found = read_intents(brief, settings.brief_words)
    for intent in found:
        base[intent] = base.get(intent, 0.0) + settings.word_boost
    total = math.fsum(base.values())
    return {k: v / total for k, v in base.items()}, found


def intent_overlap(wanted: Mapping[str, float], shares: Mapping[str, float]) -> float:
    """Histogram intersection: sum over intents of min(wanted, her share), in 0-1."""
    value = math.fsum(min(float(w), float(shares.get(k, 0.0))) for k, w in wanted.items())
    return clamp(value)


def creator_intents(content: ContentSignals | None,
                    settings: IntentSettings) -> dict[str, float] | None:
    """Her intent shares, renormalised without "unclear"; None when the models are not active or
    fewer than ``min_posts`` posts carry an intent."""
    if content is None or not content.intent_shares or content.intent_posts < settings.min_posts:
        return None
    shares = {k: float(v) for k, v in content.intent_shares.items() if k not in UNCLEAR_INTENTS}
    total = math.fsum(shares.values())
    return {k: v / total for k, v in shares.items()} if total > 0 else None


class _Evidence:
    """Collects evidence with ids that are stable for the same pair and fact."""

    def __init__(self, campaign_id: uuid.UUID, creator_id: uuid.UUID) -> None:
        self._key = f"{campaign_id}:{creator_id}"
        self.items: dict[str, EvidenceItem] = {}

    def add(self, kind: str, label: str, *, value_text: str | None = None,
            value_numeric: float | None = None, source: str | None = None,
            source_table: str | None = None, source_id: uuid.UUID | None = None) -> str:
        ident = str(uuid.uuid5(EVIDENCE_NAMESPACE,
                               f"{self._key}:{kind}:{label}:{source_table}:{source_id}"))
        self.items.setdefault(ident, EvidenceItem(
            id=ident, kind=kind, label=label, value_text=value_text,
            value_numeric=None if value_numeric is None else float(value_numeric),
            source=source, source_table=source_table, source_id=source_id))
        return ident

    def from_rule(self, item: rules.Evidence) -> str:
        return self.add(item.kind, item.label, value_text=item.value_text,
                        value_numeric=item.value_numeric, source=item.source,
                        source_table=item.source_table, source_id=item.source_id)


class _NoEvidence:
    """T5_EVIDENCE_LAZY: the scores of a pair need no evidence; ids are not made."""

    items: dict[str, EvidenceItem] = {}

    def add(self, *args: Any, **kwargs: Any) -> str:
        return ""

    def from_rule(self, item: rules.Evidence) -> str:
        return ""


@dataclass(frozen=True)
class LightCoverage:
    """Coverage of a light result: the same two floats as components.coverage."""

    brand: float
    creator: float

    def model_dump(self) -> dict[str, float]:
        return {"brand": self.brand, "creator": self.creator}


@dataclass(frozen=True)
class LightComponents:
    coverage: LightCoverage | None = None


@dataclass(frozen=True)
class LightResult:
    """T5_EVIDENCE_LAZY: a pair's status and scores (Sb, Sc, Sr, coverage), bit-identical to the
    full PairResult, without components or evidence. The full result is made only for pairs that
    are stored (PairScoringService ScoredSet.full)."""

    campaign_id: uuid.UUID
    creator_id: uuid.UUID
    status: str
    eligibility_status: str
    scored: bool
    brand_side_score: float | None = None
    creator_side_score: float | None = None
    reciprocal_score: float | None = None
    semantic_score: float | None = None
    objective: str | None = None
    components: LightComponents = LightComponents()
    evidence: tuple = ()


@dataclass
class _Signal:
    """A feature before its weight: None value means missing."""

    value: float | None
    raw: float | str | None = None
    evidence_ids: list[str] = field(default_factory=list)
    note: str | None = None
    prior: float | None = None  # overrides the default prior (reach and engagement: pool median)
    confidence: float | None = None  # a known value resting partly on a prior (content_fit)


# ---- the engine ----------------------------------------------------------------------------


class PairEngine:
    """Stateless: ``score`` depends only on its arguments."""

    def score(self, facts: PairInput, config: MatchingConfig, pool_stats: PoolStats | None = None,
              *, run_id: str | None = None,
              eligibility: rules.PairResult | None = None,
              clock: StageClock | None = None,
              wanted: tuple[dict[str, float], dict[str, list[str]]] | None = None,
              light: bool = False) -> PairResult | LightResult:
        # ``clock`` (profiling only, else None) splits the time into rules / features /
        # weighted_sum (excluded pairs: rules / excluded); it never changes the result.
        # ``wanted``: the campaign's wanted_intents(objective, brief, settings), computed once
        # per campaign by the caller (T5_BRIEF_ONCE); None reads the brief here, per pair.
        # ``light`` (T5_EVIDENCE_LAZY): the same status and scores as a LightResult, without
        # components, evidence or versions; the same code computes every value.
        pool_stats = pool_stats or PoolStats()
        pair, scoring = facts.pair, facts.scoring
        creator, campaign = pair.creator, pair.campaign
        outcome = eligibility or rules.evaluate(pair, config.eligibility)
        evidence: _Evidence | _NoEvidence = (
            _NoEvidence() if light else _Evidence(campaign.campaign_id, creator.creator_id))
        info = []
        for rule_outcome in () if light else outcome.outcomes:
            for item in rule_outcome.evidence:
                ident = evidence.from_rule(item)
                if item.kind == "INFO":  # shown as information; never part of a score
                    info.append({"rule": rule_outcome.code, "type": "info", "text": item.label,
                                 "detail": item.value_text, "evidence_id": ident})
        if clock is not None:
            clock.lap("rules")
        models_active = scoring.content is not None
        content_block: dict[str, Any] = (
            {"used": True, "reason": "all content models active"} if models_active
            else {"used": False, "reason": scoring.content_reason})
        versions = None if light else Versions(
            rule=config.eligibility.version,
            rule_config_sha256=config.files["eligibility"].sha256,
            scoring=config.scoring.version,
            scoring_config_sha256=config.files["scoring"].sha256,
            gate=config.gate.version,
            feature=config.scoring.feature_version,
            budget=BUDGET_POLICY_VERSION,
            followers=FOLLOWER_POLICY_VERSION,
            taxonomy=str(taxonomy.load().get("taxonomy_version")),
            encoder=f"{content_policy.ENCODER_NAME}@{content_policy.ENCODER_REVISION[:8]}",
            encoder_revision=content_policy.ENCODER_REVISION,
            campaign_representation_version=scoring.campaign_vector.version
            if usable(scoring.campaign_vector) else None,
            content_model_ids=list(scoring.content.model_ids) if models_active else [],
            pool=pool_stats.definition, pool_size=pool_stats.size,
            run_id=run_id,
        )
        objective = self._objective(campaign.objective, config)
        intent = self._intent(pair, scoring, config, wanted)
        content_block["intent"] = intent
        base = dict(
            campaign_id=campaign.campaign_id, creator_id=creator.creator_id,
            status=outcome.status.value,
            eligibility_status=rules.STORED_STATUS[outcome.status].value,
            objective=objective,
        )
        if outcome.status == rules.PairStatus.EXCLUDED and light:
            if clock is not None:
                clock.lap("excluded")
            return LightResult(**base, scored=False)
        if outcome.status == rules.PairStatus.EXCLUDED:
            excluded = PairResult(
                **base, scored=False,
                components=Components(versions=versions, rules=outcome.by_outcome(),
                                      content=content_block, info=info),
                evidence=list(evidence.items.values()),
            )
            if clock is not None:
                clock.lap("excluded")
            return excluded

        price = self._price(pair)
        profile = self._profile_sim(scoring, config, evidence)
        content_block["profile_sim"] = {"raw": profile.raw, "value": profile.value,
                                        "note": profile.note}
        brand_signals = {
            "content_fit": self._content_fit(pair, scoring, config, profile, evidence,
                                             content_block, intent),
            "category_fit": self._category_fit(pair, scoring),
            "reach_fit": self._reach_fit(pair, pool_stats, evidence),
            "engagement": self._engagement(pair, pool_stats, evidence),
            "cluster_engagement": self._cluster_engagement(scoring, content_block, evidence),
            "authenticity": self._authenticity(scoring),
            "budget_fit": self._budget_fit(price, evidence, "PRICE", "Ask against the budget"),
        }
        creator_signals = {
            "category_pref": self._category_pref(pair, scoring),
            "pay_fit": self._budget_fit(price, evidence, "PRICE", "Offered pay against the creator's ask"),
            "deal_model_fit": self._deal_model_fit(pair),
            "rules_fit": self._rules_fit(outcome, config),
            "values_fit": self._values_fit(scoring, config),
            "workload_fit": self._workload_fit(outcome, pair),
            "brand_pref": _Signal(1.0, raw="not blocked",
                                  note="a blocked brand is excluded by R6 before scoring"),
        }
        if clock is not None:
            clock.lap("features")
        if light:  # the same parts, sums and reciprocal as below, without the models
            b = self._feature_parts(brand_signals, config.scoring.brand_weights(objective), config)
            c = self._feature_parts(creator_signals, dict(config.scoring.creator_side), config)
            s_brand = math.fsum(p[3] for p in b)
            s_creator = math.fsum(p[3] for p in c)
            light_result = LightResult(
                **base, scored=True, brand_side_score=s_brand, creator_side_score=s_creator,
                reciprocal_score=reciprocal.reciprocal(s_brand, s_creator,
                                                       config.scoring.combine),
                semantic_score=profile.value,
                components=LightComponents(LightCoverage(
                    brand=math.fsum(float(p[1]) * float(p[4]) for p in b),
                    creator=math.fsum(float(p[1]) * float(p[4]) for p in c))))
            if clock is not None:
                clock.lap("weighted_sum")
            return light_result
        brand = self._features(brand_signals, config.scoring.brand_weights(objective), config)
        mine = self._features(creator_signals, dict(config.scoring.creator_side), config)
        s_brand = math.fsum(f.contribution for f in brand)
        s_creator = math.fsum(f.contribution for f in mine)
        s_pair = reciprocal.reciprocal(s_brand, s_creator, config.scoring.combine)
        threshold = config.gate.creator_side_gate
        passes = reciprocal.passes_creator_gate(s_creator, threshold)
        gate = Gate(threshold=threshold, state="PASS" if passes else "BELOW",
                    discover=None if passes else config.gate.discover_below_gate,
                    opportunities=None if passes else config.gate.opportunities_below_gate)
        result = PairResult(
            **base, scored=True,
            brand_side_score=s_brand, creator_side_score=s_creator, reciprocal_score=s_pair,
            semantic_score=profile.value,
            components=Components(
                versions=versions, brand=brand, creator=mine,
                coverage=Coverage(
                    brand=math.fsum(f.weight * f.confidence for f in brand),
                    creator=math.fsum(f.weight * f.confidence for f in mine)),
                gate=gate, price=price, rules=outcome.by_outcome(), content=content_block,
                info=info),
            evidence=list(evidence.items.values()),
        )
        if clock is not None:
            clock.lap("weighted_sum")
        return result

    # ---- weights ------------------------------------------------------------------------

    @staticmethod
    def _objective(objective: str | None, config: MatchingConfig) -> str:
        """The campaign's objective; a campaign without one is scored as AWARENESS."""
        known = set(config.scoring.brand_side)
        value = str(getattr(objective, "value", objective) or "").upper()
        return value if value in known else "AWARENESS"

    @staticmethod
    def _features(signals: Mapping[str, _Signal], weights: Mapping[str, float],
                  config: MatchingConfig) -> list[Feature]:
        """One Feature per configured weight, in the config's order. A missing signal takes the
        neutral prior with confidence 0; the other weights are left as they are."""
        return [Feature(name=name, raw=signal.raw, value=value, weight=weight,
                        contribution=contribution, confidence=confidence,
                        evidence_ids=list(signal.evidence_ids), note=signal.note)
                for name, weight, value, contribution, confidence, signal
                in PairEngine._feature_parts(signals, weights, config)]

    @staticmethod
    def _feature_parts(signals: Mapping[str, _Signal], weights: Mapping[str, float],
                       config: MatchingConfig) -> list[tuple]:
        """(name, weight, value, contribution, confidence, signal) per configured weight, in the
        config's order: the one place that computes them, for the full and the light result."""
        policy = config.scoring.missing_value_policy
        parts = []
        for name, weight in weights.items():
            signal = signals[name]
            missing = signal.value is None
            value = clamp(float(
                (signal.prior if signal.prior is not None else policy.default_prior)
                if missing else signal.value))
            confidence = policy.confidence_when_missing if missing else (
                1.0 if signal.confidence is None else signal.confidence)
            parts.append((name, weight, value, weight * value, confidence, signal))
        return parts

    # ---- brand side ---------------------------------------------------------------------

    @staticmethod
    def _profile_sim(scoring: ScoringFacts, config: MatchingConfig,
                     evidence: _Evidence) -> _Signal:
        mine, theirs = scoring.creator_vector, scoring.campaign_vector
        if not usable(mine) or not usable(theirs):
            which = ("creator" if not usable(mine) else "campaign")
            stale = (mine if which == "creator" else theirs) is not None
            return _Signal(None, note=f"no {which} vector of the pinned encoder"
                           + (" (another revision is stored)" if stale else ""))
        raw = cosine(mine.values, theirs.values)
        if raw is None:
            return _Signal(None, note="a stored vector is all zeros")
        scale = config.scoring.similarity_rescale
        ident = evidence.add("SEMANTIC", "Profile similarity", value_numeric=raw,
                             source_table="creator_representations", source_id=mine.id)
        return _Signal(reciprocal.rescale_similarity(raw, scale.low, scale.high), raw=raw,
                       evidence_ids=[ident])

    @staticmethod
    def _intent(pair: rules.PairFacts, scoring: ScoringFacts, config: MatchingConfig,
                precomputed: tuple[dict[str, float], dict[str, list[str]]] | None = None,
                ) -> dict[str, Any]:
        """components.content.intent: what the campaign wants, her shares and how they meet.
        Used in content_fit only with all content models active; otherwise shown, never scored.
        ``precomputed`` is the campaign's wanted_intents result; each pair gets its own copies."""
        settings = config.scoring.intent
        if precomputed is None:
            wanted, words = wanted_intents(pair.campaign.objective, pair.campaign.brief, settings)
        else:
            wanted = dict(precomputed[0])
            words = {k: list(v) for k, v in precomputed[1].items()}
        mine = creator_intents(scoring.content, settings)
        fit = intent_overlap(wanted, mine) if mine is not None else None
        posts = scoring.content.intent_posts if scoring.content is not None else None
        return {
            "used": scoring.content is not None,
            "wanted": wanted,
            "words_found": words,
            "creator_shares": mine,
            "creator_posts": posts,
            "intent_fit": fit,
            "confidence": 1.0 if fit is not None else 0.0,
            "value": (fit if fit is not None else config.scoring.missing_value_policy.default_prior)
            if scoring.content is not None else None,
            "note": None if fit is not None else (
                MODELS_NOT_ACTIVE if scoring.content is None else
                f"fewer than {settings.min_posts} posts with an intent"),
        }

    def _content_fit(self, pair: rules.PairFacts, scoring: ScoringFacts, config: MatchingConfig,
                     profile: _Signal, evidence: _Evidence, block: dict[str, Any],
                     intent: Mapping[str, Any]) -> _Signal:
        """Models active: best cluster (damped by its share) + profile similarity + category
        share + intent fit, with the config's weights (a missing intent takes the prior).
        Otherwise the profile similarity itself, and intent is not part of the score."""
        content = scoring.content
        if content is None:
            return _Signal(profile.value, raw=profile.raw, evidence_ids=list(profile.evidence_ids),
                           note=profile.note or "profile similarity (content models not active)")
        if not usable(scoring.campaign_vector):
            return _Signal(None, note="no campaign vector of the pinned encoder")
        hits = []
        for cluster in content.clusters:
            if usable(cluster.vector):
                sim = cosine(cluster.vector.values, scoring.campaign_vector.values)
                if sim is not None:
                    hits.append((cluster, ClusterHit(cluster.label, float(cluster.share), sim,
                                                     tuple(cluster.exemplar_item_ids))))
        categories = [r.category_id for r in taxonomy_refs(
            [pair.campaign.category, *scoring.preferred_categories])]
        weights, scale = config.scoring.content_fit, config.scoring.similarity_rescale
        fit = reciprocal.semantic_fit(
            [hit for _, hit in hits], overall_similarity=profile.raw
            if isinstance(profile.raw, float) else None,
            campaign_categories=categories, category_shares=content.category_shares,
            weights=(weights.best_cluster, weights.profile_sim, weights.category_share),
            floor=scale.low, ceil=scale.high, digits=None,
        )
        best = next((c for c, hit in hits if hit.label == fit.best_cluster), None)
        ids = list(profile.evidence_ids)
        if best is not None:
            ids.append(evidence.add(
                "CLUSTER", f"Content area: {best.label}", value_numeric=fit.best_cluster_similarity,
                value_text=f"{float(best.share):.0%} of the creator's posts",
                source_table="creator_content_clusters", source_id=best.id))
        block.update(best_cluster=fit.best_cluster, best_cluster_share=fit.best_cluster_share,
                     best_cluster_similarity=fit.best_cluster_similarity,
                     category_share=fit.category_share,
                     exemplar_item_ids=list(fit.evidence_item_ids))
        # A missing intent takes the prior inside the formula: that part is not evidence.
        known = intent["intent_fit"] is not None
        return _Signal(clamp(fit.score + weights.intent_fit * intent["value"]),
                       raw=fit.best_cluster_similarity
                       if fit.best_cluster_similarity is not None else profile.raw,
                       evidence_ids=ids, confidence=1.0 if known else 1.0 - weights.intent_fit)

    @staticmethod
    def _category_fit(pair: rules.PairFacts, scoring: ScoringFacts) -> _Signal:
        wanted = taxonomy_refs([pair.campaign.category, *scoring.preferred_categories])
        made = taxonomy_refs(scoring.creator_categories)
        value = graded_overlap(wanted, made)
        if value is None:
            side = "campaign" if not wanted else "creator"
            return _Signal(None, note=f"no taxonomy category on the {side} side")
        return _Signal(value, raw=value)

    @staticmethod
    def _reach_fit(pair: rules.PairFacts, pool: PoolStats, evidence: _Evidence) -> _Signal:
        """Percentile of her followers on the campaign's platforms within the eligible pool. A
        missing count takes the pool median (percentile 0.5)."""
        account = best_account(pair.creator, pair.campaign.platforms)
        if account is None:
            return _Signal(None, note="no follower count on the campaign's platforms",
                           prior=0.5)
        value = pool.followers_percentile(account.followers)
        ident = evidence.add("REACH", f"Followers on {account.platform.title()}",
                             value_numeric=account.followers, source=account.source,
                             source_table="social_metric_snapshots", source_id=account.snapshot_id)
        if value is None:
            return _Signal(None, raw=float(account.followers), evidence_ids=[ident],
                           note="empty pool", prior=0.5)
        return _Signal(value, raw=float(account.followers), evidence_ids=[ident])

    @staticmethod
    def _engagement(pair: rules.PairFacts, pool: PoolStats, evidence: _Evidence) -> _Signal:
        """Percentile of her engagement rate within her follower band of the eligible pool."""
        account = best_account(pair.creator, pair.campaign.platforms)
        if account is None or account.engagement_rate is None:
            return _Signal(None, note="no engagement rate on the campaign's platforms", prior=0.5)
        rate = float(account.engagement_rate)
        value = pool.engagement_percentile(account.followers, rate)
        ident = evidence.add("ENGAGEMENT", f"Engagement rate on {account.platform.title()}",
                             value_numeric=rate, source=account.source,
                             value_text=f"{follower_band(account.followers)} band",
                             source_table="social_metric_snapshots", source_id=account.snapshot_id)
        if value is None:
            return _Signal(None, raw=rate, evidence_ids=[ident], note="no pool for the creator's follower band",
                           prior=0.5)
        return _Signal(value, raw=rate, evidence_ids=[ident])

    @staticmethod
    def _cluster_engagement(scoring: ScoringFacts, block: Mapping[str, Any],
                            evidence: _Evidence) -> _Signal:
        """The best content area's median engagement against her own median (lift), squashed."""
        content = scoring.content
        if content is None:
            return _Signal(None, note=MODELS_NOT_ACTIVE)
        best = next((c for c in content.clusters if c.label == block.get("best_cluster")), None)
        lift = (best.engagement or {}).get("lift") if best is not None else None
        if lift is None:
            return _Signal(None, note="fewer than 3 posts with counts in the best content area")
        ident = evidence.add("ENGAGEMENT", f"Engagement of {best.label} posts",
                             value_numeric=float(lift), value_text="lift over the creator's own median",
                             source_table="creator_content_clusters", source_id=best.id)
        return _Signal(lift_value(lift), raw=float(lift), evidence_ids=[ident])

    @staticmethod
    def _authenticity(scoring: ScoringFacts) -> _Signal:
        content = scoring.content
        if content is None:
            return _Signal(None, note=MODELS_NOT_ACTIVE)
        if content.sponsored_share is None:
            return _Signal(None, note="no sponsored share in the summary")
        share = float(content.sponsored_share)
        return _Signal(reciprocal.authenticity(share), raw=share)

    @staticmethod
    def _price(pair: rules.PairFacts) -> Price:
        try:
            check, _ = rules.price_check(pair.creator, pair.campaign)
        except BudgetInputError:
            return Price(band=PriceBand.NO_BUDGET.value, strict=pair.campaign.strict_budget)

        def number(value: Any) -> float | None:
            return None if value is None else float(value)

        return Price(band=check.band.value, ask=number(check.ask), budget=number(check.budget),
                     limit=number(check.limit), overrun_inr=number(check.overrun_inr),
                     overrun_pct=number(check.overrun_pct), strict=check.strict)

    @staticmethod
    def _budget_fit(price: Price, evidence: _Evidence, kind: str, label: str) -> _Signal:
        """budget_stretch_v2: 1.0 at or under the budget, 0.5 at the limit, 0 beyond. No budget,
        or a price that is not known, is missing."""
        if price.band in (PriceBand.NO_BUDGET.value, PriceBand.PRICE_UNKNOWN.value):
            return _Signal(None, note="no budget set" if price.band == PriceBand.NO_BUDGET.value
                           else "price unknown")
        if price.ask <= price.budget:
            value = 1.0
        elif price.ask > price.limit:
            value = 0.0
        else:
            value = budget_fit(Decimal(str(price.ask)), Decimal(str(price.budget)))
        ident = evidence.add(kind, label, value_numeric=price.ask,
                             value_text=f"budget {price.budget:,.0f}; limit {price.limit:,.0f}")
        return _Signal(value, raw=price.ask, evidence_ids=[ident])

    # ---- creator side -------------------------------------------------------------------

    @staticmethod
    def _category_pref(pair: rules.PairFacts, scoring: ScoringFacts) -> _Signal:
        """The best related value between the campaign category and what she accepts (her
        accepted words through preference_crosswalk.json) or makes (her own categories): the
        creator-side rubric's "accepted category or their own content"."""
        here = taxonomy_refs([pair.campaign.category]) or taxonomy_refs(
            [pair.campaign.product_category])
        if not here:
            return _Signal(None, note="no taxonomy category on the campaign")
        accepted, unmapped = preference_refs(scoring.accepted_categories)
        made = taxonomy_refs(scoring.creator_categories)
        if not accepted and not made:
            note = "the creator's accepted categories don't map to the taxonomy" if unmapped else (
                "the creator listed no accepted or own category")
            return _Signal(None, raw=", ".join(unmapped[:3]) or None, note=note)
        value = best_related(here, accepted + made)
        source = ("accepted" if accepted and best_related(here, accepted) == value
                  else "own content")
        note = f"best match from the creator's {source} categories"
        if unmapped:
            note += f"; unmapped: {', '.join(unmapped[:3])}"
        return _Signal(value, raw=value, note=note)

    @staticmethod
    def _deal_model_fit(pair: rules.PairFacts) -> _Signal:
        """1 if the campaign's model is one she prefers, 0 if not, 0.5 if she gave none."""
        model = (pair.campaign.collaboration_model or "").upper()
        if not model:
            return _Signal(None, note="no deal model on the campaign")
        preferred = {str(m).upper() for m in pair.creator.preferred_models}
        if not preferred:
            return _Signal(0.5, raw="none stated", note="the creator stated no preferred deal model")
        return _Signal(1.0 if model in preferred else 0.0, raw=model)

    @staticmethod
    def _rules_fit(outcome: rules.PairResult, config: MatchingConfig) -> _Signal:
        """From rule R11: PASS 1.0, REVIEW 0.5 (values in scoring-v1.yaml); a FAIL pair is never
        scored; SKIPPED (the brand set no content rules) is missing."""
        r11 = next((o for o in outcome.outcomes if o.code == "CONTENT_RULES"), None)
        values = config.scoring.rules_fit
        if r11 is None or r11.outcome == rules.Outcome.SKIPPED:
            return _Signal(None, note="the brand set no content rules")
        if r11.outcome == rules.Outcome.REVIEW:
            return _Signal(values.r11_review, raw="REVIEW", note=r11.threshold_snapshot)
        return _Signal(values.r11_pass, raw="PASS", note=r11.reason)

    @staticmethod
    def _values_fit(scoring: ScoringFacts, config: MatchingConfig) -> _Signal:
        """No values vector is stored: the prior with confidence 0, marked "not available"."""
        setting = config.scoring.values_fit
        if not setting.available or scoring.values_similarity is None:
            return _Signal(None, note=setting.note)
        scale = config.scoring.similarity_rescale
        raw = float(scoring.values_similarity)
        return _Signal(reciprocal.rescale_similarity(raw, scale.low, scale.high), raw=raw)

    @staticmethod
    def _workload_fit(outcome: rules.PairResult, pair: rules.PairFacts) -> _Signal:
        """1 - active collaborations in the posting month / her monthly limit."""
        limit = pair.creator.max_campaigns_month
        if not limit or limit <= 0:
            return _Signal(None, note="the creator set no monthly limit")
        active = rules.active_in_month(pair.creator, pair.campaign)
        return _Signal(clamp(1 - active / limit), raw=float(active))

