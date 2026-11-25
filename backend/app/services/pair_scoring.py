"""Loads what the pair engine reads and scores a campaign's creators (read side of Discover).

The engine itself is pure (app/services/pair_engine.py). This service gathers the facts with a
fixed number of queries, computes the pool statistics once, and ranks the scored pairs. It writes
nothing: storing a set is the caller's step (MatchRepository.replace_scores).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.core.matching.config import MatchingConfig, load_matching_config
from app.repositories.content_intelligence_repo import CONTENT_TASKS, ContentIntelligenceRepository
from app.repositories.match_repo import MatchRepository
from app.schemas.matching import PairResult
from app.services import eligibility_v4 as rules
from app.services.content_signals import usable_for_matching
from app.services.pair_engine import (
    MODELS_NOT_ACTIVE,
    ClusterSignal,
    ContentSignals,
    PairEngine,
    PairInput,
    PoolStats,
    ScoringFacts,
    Vector,
)


@dataclass(frozen=True)
class ScoredSet:
    campaign: rules.CampaignFacts
    run: rules.EligibilityRun
    pool: PoolStats
    run_id: str
    results: list[PairResult]  # scored pairs in rank order, then the excluded ones

    @property
    def ranked(self) -> list[PairResult]:
        return [r for r in self.results if r.scored]


def rank_key(result: PairResult) -> tuple:
    """Sr first; evidence coverage breaks a tie (design §6.4); the id makes it stable."""
    coverage = result.components.coverage
    return (-(result.reciprocal_score or 0.0),
            -((coverage.brand + coverage.creator) if coverage else 0.0),
            str(result.creator_id))


class PairScoringService:
    def __init__(self, db: Session, config: MatchingConfig | None = None) -> None:
        self._db = db
        self._config = config or load_matching_config()
        self._eligibility = rules.EligibilityV4Service(db)
        self._matches = MatchRepository(db)
        self._content = ContentIntelligenceRepository(db)
        self._engine = PairEngine()

    def score_campaign(self, campaign_id: UUID, *, creator_ids: Sequence[UUID] | None = None,
                       today: date | None = None, run_id: str | None = None) -> ScoredSet:
        campaign = self._eligibility.campaign_facts([campaign_id], today=today)[campaign_id]
        creators = self._eligibility.creator_facts([campaign], creator_ids=creator_ids)
        run = rules.evaluate_all(creators, campaign, self._config.eligibility,
                                 self._config.files["eligibility"].sha256)
        scorable = [c for c in creators if c.creator_id in run.scorable]
        pool = PoolStats.build(scorable, campaign.platforms)
        ids = [c.creator_id for c in scorable]
        creator_vectors = self._matches.creator_representations(ids)
        campaign_row = self._matches.campaign_representations([campaign_id]).get(campaign_id)
        campaign_vector = None if campaign_row is None else Vector(
            list(campaign_row.embedding), campaign_row.encoder_revision,
            campaign_row.representation_version, campaign_row.id)
        active = self._content.active_models()
        all_active = set(active) == set(CONTENT_TASKS)
        active_ids = {str(m.id) for m in active.values()}
        clusters = self._matches.current_clusters_for(ids) if all_active else {}
        run_id = run_id or str(uuid4())
        results = []
        for creator in creators:
            row = creator_vectors.get(creator.creator_id)
            content, reason = None, MODELS_NOT_ACTIVE
            if all_active:
                summary = creator.content_summary
                if usable_for_matching(summary, active_ids):
                    content = ContentSignals(
                        category_shares=dict(summary.get("category_shares") or {}),
                        sponsored_share=summary.get("sponsored_share"),
                        clusters=[
                            ClusterSignal(
                                label=c.label, share=float(c.share),
                                vector=Vector(list(c.embedding), c.encoder_revision or "",
                                              id=c.id),
                                category_id=c.category_id, engagement=c.engagement,
                                exemplar_item_ids=tuple(c.exemplar_item_ids or ()), id=c.id)
                            for c in clusters.get(creator.creator_id, [])
                        ],
                        model_ids=sorted(active_ids),
                        intent_shares=summary.get("intent_shares"),
                        intent_posts=int(summary.get("intent_posts") or 0),
                    )
                else:
                    reason = "no content summary from the active models"
            scoring = ScoringFacts(
                creator_vector=None if row is None else Vector(
                    list(row.overall_embedding), row.encoder_revision,
                    row.representation_version, row.id),
                campaign_vector=campaign_vector,
                creator_categories=creator.categories,
                accepted_categories=creator.accepted_categories,
                preferred_categories=campaign.preferred_categories,
                content=content, content_reason=reason,
            )
            results.append(self._engine.score(
                PairInput(rules.PairFacts(creator, campaign), scoring), self._config, pool,
                run_id=run_id, eligibility=run.pairs[creator.creator_id]))
        scored = sorted((r for r in results if r.scored), key=rank_key)
        return ScoredSet(campaign, run, pool, run_id,
                         scored + [r for r in results if not r.scored])
