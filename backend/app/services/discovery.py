"""The reciprocal discovery pipeline, Direction A (Build Manual, Part 7; v1.2 Supplement).

  1. eligibility   ``EligibilityService`` evaluates every discoverable creator (v4 rules)
  2. retrieval     the campaign's stored camp-r1 query vector against the current creator
                   vectors (pgvector, cosine, HNSW), excluded creators removed, top N kept
  3. features      ``build_pair_features`` (feat-v1) from stored rows only
  4. scoring       Sml from the active ranker, Sb under the objective's profile (REVIEW
                   penalty applied), Sc from the creator's own terms, Sr harmonic
  5. re-rank       MMR with the relevance floor, when the campaign's policy asks for it
  6. persist       one transaction: exclusion rows, N match_scores rows with the four version
                   strings, evidence for the top K and WARNING evidence for REVIEW pairs;
                   the response is built from what was written

``retrieve_candidates`` runs 1 + 2 (used alone by scripts); ``generate_for_campaign`` runs
all six. Layer rule: the only service that touches ML, AI and repositories at once.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import settings
from app.domain import vocab
from app.ml.features.builder import (
    FEATURE_VERSION,
    CampaignBundle,
    CreatorBundle,
    Snapshot,
    build_pair_features,
)
from app.ml.inference.ranker import load_ranker
from app.ml.inference.reciprocal import brand_side, creator_side, profile_for, reciprocal
from app.ml.inference.rerank import RerankItem, mmr
from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.enums import DataProvenance, EligibilityStatus
from app.models.match_evidence import MatchEvidence
from app.models.match_score import MatchScore
from app.models.user import User
from app.repositories.brand_repo import BrandRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.match_repo import MatchRepository
from app.repositories.representation_repo import RepresentationRepository
from app.repositories.social_repo import SocialRepository
from app.schemas.recommendation import (
    CampaignCardOut,
    CreatorCardOut,
    EvidenceOut,
    ExclusionItemOut,
    ExclusionsOut,
    LeftOutOut,
    OpportunitiesOut,
    OpportunitiesPipelineOut,
    OpportunityItemOut,
    PipelineOut,
    RecommendationItemOut,
    RecommendationsOut,
    ScoresOut,
)
from app.services import places
from app.services.eligibility import (
    CampaignFacts,
    EligibilityError,
    EligibilityResult,
    EligibilityService,
    Rule,
    evaluate,
    exclusion_rows,
)
from app.services.stretch_policy import effective_ask

logger = logging.getLogger(__name__)

DIRECTION_BRAND = "BRAND_TO_CREATOR"
DIRECTION_CREATOR = "CREATOR_TO_BRAND"
RECIPROCAL_METHOD = "harmonic"
EVIDENCE_TOP_K = 10
POOL_SAME_VERTICAL = "same_vertical"


class DiscoveryError(Exception):
    """A rule of the pipeline refused: no vector yet, brief not confirmed, campaign missing."""


class DiscoveryForbiddenError(DiscoveryError):
    """Not this brand's campaign."""


@dataclass(frozen=True)
class Candidate:
    creator_id: UUID
    semantic_score: float  # cosine between the campaign query vector and the creator vector
    eligibility_status: EligibilityStatus  # PASS or REVIEW_REQUIRED (FAIL never enters)
    rank: int  # 1-based position in the retrieval


@dataclass
class CandidatePool:
    campaign_id: UUID
    campaign_representation_version: str
    representation_version: str  # the creators' (one version in a healthy index)
    rule_version: str
    top_n: int
    text_source: str = "PRODUCT"
    candidates: list[Candidate] = field(default_factory=list)
    excluded: int = 0  # creators removed by stage 1
    review: int = 0  # candidates carrying a REVIEW flag
    searched: int = 0  # current creator vectors the query ran over
    eligibility: EligibilityResult | None = None

    @property
    def creator_ids(self) -> list[UUID]:
        return [c.creator_id for c in self.candidates]


class DiscoveryService:
    """Owns the transaction of what it writes."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._campaigns = CampaignRepository(db)
        self._brands = BrandRepository(db)
        self._creators = CreatorRepository(db)
        self._social = SocialRepository(db)
        self._matches = MatchRepository(db)
        self._representations = RepresentationRepository(db)
        self._eligibility = EligibilityService(db)
        self._rows: dict[UUID, dict[str, Any]] = {}  # creator rows, per service instance

    # ---- stages 1 + 2 ------------------------------------------------------------------

    def retrieve_candidates(
        self,
        campaign_id: UUID,
        *,
        top_n: int | None = None,
        persist_exclusions: bool = True,
    ) -> CandidatePool:
        """Stage 1 then stage 2 for one campaign. Raises DiscoveryError in plain words."""
        top_n = top_n or settings.recommendation_top_n
        campaign = self._campaigns.get(campaign_id)
        if campaign is None:
            raise DiscoveryError("Campaign not found.")
        representation = self._representations.current_campaign(campaign_id)
        if representation is None:
            raise DiscoveryError(
                "This campaign has no vector yet. Publish it (or run the backfill) first."
            )
        try:
            eligibility: EligibilityResult = self._eligibility.run_for_campaign(
                campaign_id, persist=persist_exclusions
            )
        except EligibilityError as exc:
            raise DiscoveryError(str(exc)) from exc

        excluded = eligibility.excluded
        review = eligibility.review_required
        rows = self._representations.nearest_creators(
            representation.embedding,
            limit=top_n,
            exclude_ids=excluded,
            ef_search=settings.hnsw_ef_search,
        )
        candidates = [
            Candidate(
                creator_id=creator_id,
                semantic_score=round(float(cosine), 5),
                eligibility_status=(
                    EligibilityStatus.REVIEW_REQUIRED
                    if creator_id in review
                    else EligibilityStatus.PASS
                ),
                rank=i,
            )
            for i, (creator_id, cosine, _version) in enumerate(rows, start=1)
        ]
        versions = {version for _, _, version in rows}
        pool = CandidatePool(
            campaign_id=campaign_id,
            campaign_representation_version=representation.representation_version,
            representation_version=sorted(versions)[0] if versions else "",
            rule_version=eligibility.rule_version,
            top_n=top_n,
            text_source=str(representation.text_source),
            candidates=candidates,
            excluded=len(excluded),
            review=sum(1 for c in candidates if c.eligibility_status != EligibilityStatus.PASS),
            searched=self._representations.count_current(),
            eligibility=eligibility,
        )
        if len(versions) > 1:
            logger.warning(
                "discovery %s: creator vectors carry %d versions (%s); rebuild is due",
                campaign_id,
                len(versions),
                ", ".join(sorted(versions)),
            )
        logger.info(
            "discovery %s: %d candidates of %d searched, %d excluded, %d review",
            campaign_id,
            len(candidates),
            pool.searched,
            pool.excluded,
            pool.review,
        )
        return pool

    # ---- stages 3 to 6 -----------------------------------------------------------------

    def generate_for_campaign(
        self, campaign_id: UUID, *, top_k: int | None = None, user: User | None = None
    ) -> RecommendationsOut:
        """Run the whole pipeline, persist, then answer from the written rows."""
        started = time.perf_counter()
        top_k = top_k or settings.recommendation_top_k
        if user is not None:
            self._owned(user, campaign_id)
        pool = self.retrieve_candidates(campaign_id, persist_exclusions=False)
        campaign = self._campaigns.get(campaign_id)
        requirements = self._campaigns.get_requirements(campaign_id)
        assert campaign is not None and requirements is not None and pool.eligibility is not None
        policy = self._campaigns.get_discovery_policy(campaign_id)
        product = self._campaigns.get_product(campaign.product_id) if campaign.product_id else None

        campaign_bundle = self._campaign_bundle(campaign, requirements, product)
        creator_bundles = self._creator_bundles(
            pool.creator_ids,
            {c.creator_id: c.semantic_score for c in pool.candidates},
            campaign_bundle,
        )
        active = self._matches.active_model()
        ranker = load_ranker(
            active.model_version if active else None,
            active.algorithm if active else None,
            active.artifact_path if active else None,
        )
        profile = profile_for(campaign.objective)
        decisions = pool.eligibility.decisions

        scored: list[dict[str, Any]] = []
        for cand in pool.candidates:
            bundle = creator_bundles[cand.creator_id]
            features = build_pair_features(campaign_bundle, bundle)
            sml = ranker.score(features)
            review = cand.eligibility_status == EligibilityStatus.REVIEW_REQUIRED
            sb = brand_side(features, structured_score=sml, profile=profile, review=review)
            sc = creator_side(
                features,
                values_fit=float(bundle.extra.get("values_fit", 0.5)),
                active_collaborations=int(bundle.extra.get("active_collaborations", 0)),
            )
            sr = reciprocal(sb.score, sc.score, RECIPROCAL_METHOD)
            scored.append(
                {
                    "candidate": cand,
                    "bundle": bundle,
                    "features": features,
                    "sml": sml,
                    "sb": sb,
                    "sc": sc,
                    "sr": round(sr, 5),
                }
            )

        # Stage 5: relevance order, then MMR when the policy asks for it.
        scored.sort(key=lambda s: (-s["sr"], str(s["candidate"].creator_id)))
        rerank_applied = bool(policy and policy.enable_fairness_rerank)
        reranked: dict[UUID, float] = {}
        if rerank_applied:
            vectors = self._representations.current_vectors(pool.creator_ids)
            items = [
                RerankItem(
                    item_id=s["candidate"].creator_id,
                    relevance=s["sr"],
                    vector=vectors.get(s["candidate"].creator_id),
                    reach_band=s["bundle"].extra.get("reach_band"),
                )
                for s in scored
            ]
            order = mmr(
                items,
                lam=float(policy.diversity_lambda) if policy else 0.3,
                floor=float(policy.min_transferable_fit) if policy else 0.0,
            )
            reranked = dict(order)
            position = {cid: i for i, (cid, _) in enumerate(order)}
            scored.sort(key=lambda s: position[s["candidate"].creator_id])

        # Stage 6: persist, then return.
        self._matches.replace_exclusions(campaign_id, list(exclusion_rows(pool.eligibility)))
        rows: list[MatchScore] = []
        for rank, s in enumerate(scored, start=1):
            cand: Candidate = s["candidate"]
            components = {
                **{k: round(float(v), 5) for k, v in s["features"].items()},
                **s["sb"].components,
                **s["sc"].components,
                "pool": POOL_SAME_VERTICAL,
                "retrieval_rank": cand.rank,
                "reciprocal_method": RECIPROCAL_METHOD,
                "rerank_applied": rerank_applied,
                "quote": s["bundle"].min_quote,
                "verified": bool(s["bundle"].has_oauth_account),
                "as_of": s["bundle"].snapshot.captured_at.isoformat()
                if s["bundle"].snapshot is not None and s["bundle"].snapshot.captured_at
                else None,
            }
            rows.append(
                MatchScore(
                    campaign_id=campaign_id,
                    creator_id=cand.creator_id,
                    direction=DIRECTION_BRAND,
                    eligibility_status=cand.eligibility_status,
                    structured_score=_dec(s["sml"]),
                    semantic_score=_dec(cand.semantic_score),
                    brand_side_score=_dec(s["sb"].score),
                    creator_side_score=_dec(s["sc"].score),
                    reciprocal_score=_dec(s["sr"]),
                    reranked_score=_dec(reranked.get(cand.creator_id)) if rerank_applied else None,
                    final_rank=rank,
                    feature_version=FEATURE_VERSION,
                    model_version=ranker.model_version,
                    representation_version=pool.representation_version or None,
                    campaign_representation_version=pool.campaign_representation_version,
                    scoring_profile=profile,
                    components=components,
                )
            )
        self._matches.replace_scores(campaign_id, DIRECTION_BRAND, rows)
        evidence: list[MatchEvidence] = []
        for row, s in zip(rows, scored, strict=True):
            if row.final_rank <= top_k:
                evidence.extend(_feature_evidence(row, s["features"], s["bundle"]))
            if row.eligibility_status == EligibilityStatus.REVIEW_REQUIRED:
                for d in decisions.get(row.creator_id, []):
                    evidence.append(
                        MatchEvidence(
                            match_score_id=row.id,
                            kind="WARNING",
                            label=d.rule.value,
                            value_text=d.detail[:240],
                            value_numeric=_dec(d.confidence),
                            captured_at=datetime.now(UTC),
                        )
                    )
        self._matches.add_evidence(evidence)
        self._db.commit()
        latency_ms = int((time.perf_counter() - started) * 1000)
        logger.info(
            "discovery %s: %d scored, %d returned, model %s, profile %s, rerank %s, %d ms",
            campaign_id,
            len(rows),
            min(top_k, len(rows)),
            ranker.model_version,
            profile,
            rerank_applied,
            latency_ms,
        )
        return self.recommendations(campaign_id, top_k=top_k, pool=pool, latency_ms=latency_ms)

    def recommendations(
        self,
        campaign_id: UUID,
        *,
        top_k: int | None = None,
        user: User | None = None,
        pool: CandidatePool | None = None,
        latency_ms: int = 0,
    ) -> RecommendationsOut:
        """The stored ranking, built from match_scores and match_evidence."""
        top_k = top_k or settings.recommendation_top_k
        if user is not None:
            self._owned(user, campaign_id)
        if self._campaigns.get(campaign_id) is None:
            raise DiscoveryError("Campaign not found.")
        all_rows = self._matches.list_scores(campaign_id, DIRECTION_BRAND)
        rows = all_rows[:top_k]
        evidence = self._matches.evidence_for([r.id for r in rows])
        profiles = {p.id: p for p in self._creators.list_profiles([r.creator_id for r in rows])}
        followers = self._social.creator_followers([r.creator_id for r in rows])
        counts = self._matches.score_counts(campaign_id, DIRECTION_BRAND)
        first = all_rows[0] if all_rows else None
        representation = self._representations.current_campaign(campaign_id)
        # The card total for the campaign's deliverables (the E05 "their card" figure), so the
        # list, the profile and the invite screen quote one price for the same ask.
        from app.services.invite_drafts import card_total  # noqa: PLC0415 (import cycle)

        requirements = self._campaigns.get_requirements(campaign_id)
        content_types = [str(c) for c in (requirements.content_types or [])] if requirements else []
        rates = self._creators.active_rates_for([r.creator_id for r in rows])
        items = []
        for r in rows:
            p = profiles.get(r.creator_id)
            by_platform = followers.get(r.creator_id, {})
            row_evidence = evidence.get(r.id, [])
            items.append(
                RecommendationItemOut(
                    rank=r.final_rank,
                    match_score_id=r.id,
                    creator=CreatorCardOut(
                        id=r.creator_id,
                        display_name=p.display_name if p else "",
                        headline=p.headline if p else None,
                        city=p.city if p else None,
                        categories=list(p.categories or []) if p else [],
                        followers=max(by_platform.values()) if by_platform else None,
                        platforms=sorted(by_platform),
                        languages=list(p.languages or []) if p else [],
                        verified=bool((r.components or {}).get("verified")),
                        as_of=_stored_as_of(r),
                        quote=_stored_quote(r, row_evidence),
                        bundle_total=card_total(rates.get(r.creator_id, []), content_types),
                    ),
                    eligibility_status=str(
                        getattr(r.eligibility_status, "value", r.eligibility_status)
                    ),
                    pool=str((r.components or {}).get("pool", POOL_SAME_VERTICAL)),
                    scores=ScoresOut(
                        structured=_f(r.structured_score),
                        semantic=_f(r.semantic_score),
                        brand_side=_f(r.brand_side_score),
                        creator_side=_f(r.creator_side_score),
                        reciprocal=_f(r.reciprocal_score),
                        reranked=_f(r.reranked_score),
                    ),
                    components=dict(r.components or {}),
                    evidence=[
                        EvidenceOut(
                            kind=e.kind,
                            label=e.label,
                            value_text=e.value_text,
                            value_numeric=_f(e.value_numeric),
                        )
                        for e in row_evidence
                    ],
                )
            )
        review = counts.get("REVIEW_REQUIRED", 0)
        if pool is not None:
            in_reach, left_out = pool.searched, pool.excluded
        else:
            # A stored read counts creators the way the run and E03 do: people, not reasons
            # (one creator can fail several rules; a review flag is not an exclusion).
            in_reach = self._representations.count_current()
            left_out = len(
                {
                    x.creator_id
                    for x in self._matches.list_exclusions(campaign_id)
                    if float(x.confidence or 1) >= 1.0
                }
            )
        return RecommendationsOut(
            campaign_id=campaign_id,
            generated_at=first.computed_at if first else None,
            pipeline=PipelineOut(
                eligible=max(0, in_reach - left_out),
                excluded=left_out,
                review_required=review,
                retrieved=len(pool.candidates) if pool else len(all_rows),
                scored=len(all_rows),
                returned=len(items),
                rule_version=pool.rule_version if pool else "eligibility-v4",
                feature_version=first.feature_version if first else FEATURE_VERSION,
                model_version=first.model_version if first else "",
                representation_version=first.representation_version if first else None,
                campaign_representation_version=(
                    first.campaign_representation_version if first else None
                ),
                text_source=str(representation.text_source) if representation else None,
                scoring_profile=first.scoring_profile if first else "",
                reciprocal_method=RECIPROCAL_METHOD,
                rerank_applied=bool((first.components or {}).get("rerank_applied"))
                if first
                else False,
                latency_ms=latency_ms,
            ),
            items=items,
        )

    def exclusions(
        self, campaign_id: UUID, *, user: User | None = None, limit: int = 500
    ) -> ExclusionsOut:
        """E03 'creators left out': the stage-1 rows with names, grouped counts per rule."""
        if user is not None:
            self._owned(user, campaign_id)
        elif self._campaigns.get(campaign_id) is None:
            raise DiscoveryError("Campaign not found.")
        rows = self._matches.list_exclusions(campaign_id)
        creator_ids = list({r.creator_id for r in rows})
        profiles = {p.id: p for p in self._creators.list_profiles(creator_ids)}
        followers = self._social.creator_followers(creator_ids)
        items = [
            ExclusionItemOut(
                creator_id=r.creator_id,
                display_name=profiles[r.creator_id].display_name
                if r.creator_id in profiles
                else "",
                city=profiles[r.creator_id].city if r.creator_id in profiles else None,
                languages=list(profiles[r.creator_id].languages or [])
                if r.creator_id in profiles
                else [],
                followers=max(followers[r.creator_id].values())
                if followers.get(r.creator_id)
                else None,
                rule_code=r.rule_code,
                rule_version=r.rule_version,
                detail=r.detail,
                confidence=_f(r.confidence),
                review=float(r.confidence or 1) < 1.0,
            )
            # A creator who blocked the brand is counted (in ``counts``), never named.
            for r in [x for x in rows if x.rule_code != Rule.CREATOR_BLOCK.value][:limit]
        ]
        review_ids = {r.creator_id for r in rows if float(r.confidence or 1) < 1.0}
        excluded_ids = {r.creator_id for r in rows if float(r.confidence or 1) >= 1.0}
        return ExclusionsOut(
            campaign_id=campaign_id,
            excluded=len(excluded_ids),
            review=len(review_ids - excluded_ids),
            counts=self._matches.exclusion_counts(campaign_id),
            in_reach=self._representations.count_current(),
            ranked=len(self._matches.list_scores(campaign_id, DIRECTION_BRAND)),
            items=items,
        )

    # ---- Direction B: a creator's opportunity feed (F8) --------------------------------

    def left_out(self, creator_id: UUID, *, user: User | None = None) -> LeftOutOut:
        """Count the published campaigns each of the creator's hard rules leaves out, by the
        first failing rule, with the same rule set the feed refresh uses (B11)."""
        profile = self._creators.get(creator_id)
        if profile is None:
            raise DiscoveryError("Creator not found.")
        if user is not None and profile.user_id != user.id:
            raise DiscoveryForbiddenError("This is not your profile.")
        campaigns = self._representations.current_campaign_vectors()
        prefs = self._creators.get_preferences(creator_id)
        if prefs is not None and prefs.is_paused:
            return LeftOutOut(
                published=len(campaigns), eligible=0, paused=True, by_rule={}, unreadable=0
            )
        facts_by_campaign: dict[UUID, Any] = {}
        unreadable = 0
        for campaign_id, _vec, _ver, _src in campaigns:
            try:
                facts_by_campaign[campaign_id] = self._eligibility.campaign_facts(campaign_id)
            except EligibilityError:
                unreadable += 1
        by_rule: dict[str, int] = {}
        eligible = 0
        if facts_by_campaign:
            widest = max(facts_by_campaign.values(), key=lambda f: len(f.competitors))
            probe = CampaignFacts(
                campaign_id=widest.campaign_id,
                brand_id=widest.brand_id,
                competitors=[c for f in facts_by_campaign.values() for c in f.competitors],
                min_followers=1,
            )
            found = self._eligibility.creator_facts(probe, [creator_id])
            base = found[0] if found else None
            for facts in facts_by_campaign.values():
                if base is None:
                    unreadable += 1
                    continue
                failed = [d for d in evaluate(base, facts) if d.status == EligibilityStatus.FAIL]
                if failed:
                    code = failed[0].rule.value
                    by_rule[code] = by_rule.get(code, 0) + 1
                else:
                    eligible += 1
        return LeftOutOut(
            published=len(campaigns),
            eligible=eligible,
            paused=False,
            by_rule=dict(sorted(by_rule.items(), key=lambda kv: -kv[1])),
            unreadable=unreadable,
        )

    def refresh_for_creator(
        self, creator_id: UUID, *, top_k: int | None = None, user: User | None = None
    ) -> OpportunitiesOut:
        """The creator's hard blocks, the same rules inverted, the creator's vector against
        every current campaign vector, the same features and scores, the Sc gate; persisted
        as CREATOR_TO_BRAND rows and answered from them."""
        started = time.perf_counter()
        top_k = top_k or settings.recommendation_top_k
        profile = self._creators.get(creator_id)
        if profile is None:
            raise DiscoveryError("Creator not found.")
        if user is not None and profile.user_id != user.id:
            raise DiscoveryForbiddenError("This is not your profile.")
        vector = self._representations.current_vectors([creator_id]).get(creator_id)
        if vector is None:
            raise DiscoveryError(
                "Your profile has no vector yet. Publish your profile and try again later."
            )
        prefs = self._creators.get_preferences(creator_id)
        campaigns = self._representations.current_campaign_vectors()
        published = len(campaigns)
        active = self._matches.active_model()
        ranker = load_ranker(
            active.model_version if active else None,
            active.algorithm if active else None,
            active.artifact_path if active else None,
        )
        gate = float(settings.creator_side_gate)
        blocked = gated = 0
        scored: list[dict[str, Any]] = []
        if prefs is not None and prefs.is_paused:
            blocked = len(campaigns)
            campaigns = []
        # The campaign facts are per campaign; the creator's facts are loaded once, with the
        # mentions over the longest lookback and the follower counts, and reused for every
        # campaign (the rules filter by each campaign's own competitors and minimum).
        campaign_facts: dict[UUID, Any] = {}
        for campaign_id, _vec, _ver, _src in campaigns:
            try:
                campaign_facts[campaign_id] = self._eligibility.campaign_facts(campaign_id)
            except EligibilityError:
                blocked += 1
        base_facts = None
        if campaign_facts:
            widest = max(campaign_facts.values(), key=lambda f: len(f.competitors))
            probe = CampaignFacts(
                campaign_id=widest.campaign_id,
                brand_id=widest.brand_id,
                competitors=[c for f in campaign_facts.values() for c in f.competitors],
                min_followers=1,
            )
            found = self._eligibility.creator_facts(probe, [creator_id])
            base_facts = found[0] if found else None
        for campaign_id, campaign_vector, campaign_version, _text_source in campaigns:
            facts = campaign_facts.get(campaign_id)
            if facts is None:
                continue
            if base_facts is None:
                blocked += 1
                continue
            decisions = evaluate(base_facts, facts)
            if any(d.status == EligibilityStatus.FAIL for d in decisions):
                blocked += 1
                continue
            campaign = self._campaigns.get(campaign_id)
            requirements = self._campaigns.get_requirements(campaign_id)
            if campaign is None or requirements is None:
                blocked += 1
                continue
            product = (
                self._campaigns.get_product(campaign.product_id) if campaign.product_id else None
            )
            semantic = round(
                float(sum(a * b for a, b in zip(vector, campaign_vector, strict=False))), 5
            )
            campaign_bundle = self._campaign_bundle(campaign, requirements, product)
            bundle = self._creator_bundles([creator_id], {creator_id: semantic}, campaign_bundle)[
                creator_id
            ]
            features = build_pair_features(campaign_bundle, bundle)
            sml = ranker.score(features)
            review = bool(decisions)
            profile_name = profile_for(campaign.objective)
            sb = brand_side(features, structured_score=sml, profile=profile_name, review=review)
            sc = creator_side(
                features,
                values_fit=float(bundle.extra.get("values_fit", 0.5)),
                active_collaborations=int(bundle.extra.get("active_collaborations", 0)),
            )
            if sc.score < gate:
                gated += 1
                continue
            scored.append(
                {
                    "campaign_id": campaign_id,
                    "campaign_version": campaign_version,
                    "semantic": semantic,
                    "review": review,
                    "decisions": decisions,
                    "features": features,
                    "bundle": bundle,
                    "sml": sml,
                    "sb": sb,
                    "sc": sc,
                    "sr": round(reciprocal(sb.score, sc.score, RECIPROCAL_METHOD), 5),
                    "profile": profile_name,
                }
            )
        scored.sort(key=lambda s: (-s["sr"], str(s["campaign_id"])))
        current = self._representations.get_current(creator_id)
        creator_version = current.representation_version if current else None
        rows: list[MatchScore] = []
        for rank, s in enumerate(scored, start=1):
            components = {
                **{k: round(float(v), 5) for k, v in s["features"].items()},
                **s["sb"].components,
                **s["sc"].components,
                "pool": POOL_SAME_VERTICAL,
                "reciprocal_method": RECIPROCAL_METHOD,
                "rerank_applied": False,
                "creator_side_gate": gate,
                "why": _why(s["features"], s["sc"].components, s["bundle"], s["semantic"]),
            }
            rows.append(
                MatchScore(
                    campaign_id=s["campaign_id"],
                    creator_id=creator_id,
                    direction=DIRECTION_CREATOR,
                    eligibility_status=(
                        EligibilityStatus.REVIEW_REQUIRED if s["review"] else EligibilityStatus.PASS
                    ),
                    structured_score=_dec(s["sml"]),
                    semantic_score=_dec(s["semantic"]),
                    brand_side_score=_dec(s["sb"].score),
                    creator_side_score=_dec(s["sc"].score),
                    reciprocal_score=_dec(s["sr"]),
                    reranked_score=None,
                    final_rank=rank,
                    feature_version=FEATURE_VERSION,
                    model_version=ranker.model_version,
                    representation_version=creator_version,
                    campaign_representation_version=s["campaign_version"],
                    scoring_profile=s["profile"],
                    components=components,
                )
            )
        self._matches.replace_creator_scores(creator_id, DIRECTION_CREATOR, rows)
        evidence: list[MatchEvidence] = []
        for row, s in zip(rows, scored, strict=True):
            if row.final_rank <= top_k:
                evidence.extend(_feature_evidence(row, s["features"], s["bundle"]))
            for d in s["decisions"]:
                evidence.append(
                    MatchEvidence(
                        match_score_id=row.id,
                        kind="WARNING",
                        label=d.rule.value,
                        value_text=d.detail[:240],
                        value_numeric=_dec(d.confidence),
                        captured_at=datetime.now(UTC),
                    )
                )
        self._matches.add_evidence(evidence)
        self._db.commit()
        latency_ms = int((time.perf_counter() - started) * 1000)
        logger.info(
            "opportunities %s: %d published, %d blocked, %d gated, %d scored, %d ms",
            creator_id,
            published,
            blocked,
            gated,
            len(rows),
            latency_ms,
        )
        return self.opportunities(
            creator_id, top_k=top_k, counts=(published, blocked, gated), latency_ms=latency_ms
        )

    def opportunities(
        self,
        creator_id: UUID,
        *,
        top_k: int | None = None,
        user: User | None = None,
        counts: tuple[int, int, int] | None = None,
        latency_ms: int = 0,
    ) -> OpportunitiesOut:
        """The creator's stored feed (CREATOR_TO_BRAND rows)."""
        top_k = top_k or settings.recommendation_top_k
        profile = self._creators.get(creator_id)
        if profile is None:
            raise DiscoveryError("Creator not found.")
        if user is not None and profile.user_id != user.id:
            raise DiscoveryForbiddenError("This is not your profile.")
        all_rows = self._matches.list_creator_scores(creator_id, DIRECTION_CREATOR)
        rows = all_rows[:top_k]
        first = all_rows[0] if all_rows else None
        items = []
        for r in rows:
            campaign = self._campaigns.get(r.campaign_id)
            requirements = self._campaigns.get_requirements(r.campaign_id)
            brand = self._brands.get(campaign.brand_profile_id) if campaign else None
            representation = self._representations.current_campaign(r.campaign_id)
            items.append(
                OpportunityItemOut(
                    rank=r.final_rank,
                    match_score_id=r.id,
                    campaign=CampaignCardOut(
                        id=r.campaign_id,
                        title=campaign.title if campaign else "",
                        brand_name=brand.brand_name if brand else "",
                        objective=campaign.objective if campaign else None,
                        budget_max=_f(campaign.budget_max) if campaign else None,
                        max_rate_inr=_f(requirements.max_rate_inr) if requirements else None,
                        platforms=list(requirements.platforms or []) if requirements else [],
                        content_types=(
                            list(requirements.content_types or []) if requirements else []
                        ),
                        starts_on=(
                            campaign.starts_on.isoformat()
                            if campaign and campaign.starts_on
                            else None
                        ),
                        ends_on=(
                            campaign.ends_on.isoformat() if campaign and campaign.ends_on else None
                        ),
                        text_source=str(representation.text_source) if representation else None,
                    ),
                    eligibility_status=str(
                        getattr(r.eligibility_status, "value", r.eligibility_status)
                    ),
                    scores=ScoresOut(
                        structured=_f(r.structured_score),
                        semantic=_f(r.semantic_score),
                        brand_side=_f(r.brand_side_score),
                        creator_side=_f(r.creator_side_score),
                        reciprocal=_f(r.reciprocal_score),
                        reranked=_f(r.reranked_score),
                    ),
                    components={k: v for k, v in (r.components or {}).items() if k != "why"},
                    why=list((r.components or {}).get("why", [])),
                )
            )
        published, blocked, gated = counts or (len(all_rows), 0, 0)
        return OpportunitiesOut(
            creator_id=creator_id,
            generated_at=first.computed_at if first else None,
            pipeline=OpportunitiesPipelineOut(
                published=published,
                blocked=blocked,
                gated=gated,
                returned=len(items),
                rule_version="eligibility-v4",
                feature_version=first.feature_version if first else FEATURE_VERSION,
                model_version=first.model_version if first else "",
                creator_side_gate=float(settings.creator_side_gate),
                latency_ms=latency_ms,
            ),
            items=items,
        )

    def opportunity(
        self, creator_id: UUID, campaign_id: UUID, *, user: User | None = None
    ) -> OpportunityItemOut:
        """One stored feed row (B12). 404 when the campaign is not in the feed."""
        feed = self.opportunities(creator_id, top_k=75, user=user)
        for item in feed.items:
            if item.campaign.id == campaign_id:
                return item
        raise DiscoveryError("This campaign is not in your feed (not found).")

    # ---- bundles -------------------------------------------------------------------------

    def _load_rows(self, ids: list[UUID]) -> None:
        """Load the creator rows the bundles need, once per creator per service instance.
        Direction B calls the bundle builder once per campaign for the same creator; without
        this it re-read six tables 216 times."""
        missing = [cid for cid in ids if cid not in self._rows]
        if not missing:
            return
        profiles = {p.id: p for p in self._creators.list_profiles(missing)}
        preferences = self._creators.preferences_for(missing)
        rates = self._creators.active_rates_for(missing)
        accounts = self._social.accounts_for(missing)
        snapshots = self._social.latest_snapshots(
            [a.id for rows in accounts.values() for a in rows]
        )
        collaborations = self._matches.collaboration_counts(missing)
        for cid in missing:
            own_accounts = accounts.get(cid, [])
            self._rows[cid] = {
                "profile": profiles[cid],
                "preferences": preferences.get(cid),
                "rates": rates.get(cid, []),
                "accounts": own_accounts,
                "snapshots": {a.id: snapshots[a.id] for a in own_accounts if a.id in snapshots},
                "collaborations": collaborations.get(cid, (0, 0)),
            }

    def _owned(self, user: User, campaign_id: UUID) -> Campaign:
        campaign = self._campaigns.get(campaign_id)
        if campaign is None:
            raise DiscoveryError("Campaign not found.")
        brand = self._brands.get_by_user(user.id)
        if brand is None or campaign.brand_profile_id != brand.id:
            raise DiscoveryForbiddenError("This is not your campaign.")
        return campaign

    def _campaign_bundle(
        self, campaign: Campaign, requirements: CampaignRequirement, product
    ) -> CampaignBundle:
        regions = places.wanted_regions(list(requirements.geographies or []))
        audience = campaign.target_audience or {}
        age = None
        lo = requirements.target_age_min or audience.get("age_min")
        hi = requirements.target_age_max or audience.get("age_max")
        if lo is not None and hi is not None:
            age = (int(lo), int(hi))
        topics = [str(t) for t in (audience.get("interests") or [])]
        if product is not None and product.category:
            topics.append(str(product.category))
        return CampaignBundle(
            campaign_id=campaign.id,
            category=requirements.category,
            preferred_categories=tuple(requirements.preferred_categories or []),
            topics=tuple(topics),
            age_range=age,
            countries=frozenset(regions.countries | regions.state_countries),
            languages=tuple(requirements.languages or []),
            platforms=tuple(requirements.platforms or []),
            content_types=tuple(requirements.content_types or []),
            max_rate=float(requirements.max_rate_inr) if requirements.max_rate_inr else None,
            collaboration_model="PAID"
            if (requirements.max_rate_inr or campaign.budget_max)
            else "BARTER",
            objective=campaign.objective,
        )

    def _creator_bundles(
        self, ids: list[UUID], semantic: dict[UUID, float], campaign: CampaignBundle
    ) -> dict[UUID, CreatorBundle]:
        self._load_rows(ids)
        profiles = {cid: self._rows[cid]["profile"] for cid in ids}
        preferences = {cid: self._rows[cid]["preferences"] for cid in ids}
        rates = {cid: self._rows[cid]["rates"] for cid in ids}
        accounts = {cid: self._rows[cid]["accounts"] for cid in ids}
        snapshots = {k: v for cid in ids for k, v in self._rows[cid]["snapshots"].items()}
        collaborations = {cid: self._rows[cid]["collaborations"] for cid in ids}
        wanted_pairs, wanted_plain = vocab.wanted_rate_pairs(campaign.content_types)
        wanted_platforms = {p.upper() for p in campaign.platforms}
        out: dict[UUID, CreatorBundle] = {}
        for cid in ids:
            p = profiles[cid]
            prefs = preferences.get(cid)
            creator_rates = rates.get(cid, [])
            pairs = frozenset(
                (str(getattr(r.platform, "value", r.platform)).upper(), str(r.content_type).upper())
                for r in creator_rates
            )
            matching = [
                float(r.rate_amount)
                for r in creator_rates
                if (
                    (
                        str(getattr(r.platform, "value", r.platform)).upper(),
                        str(r.content_type).upper(),
                    )
                    in wanted_pairs
                )
                or (
                    str(r.content_type).upper() in wanted_plain
                    and (
                        not wanted_platforms
                        or str(getattr(r.platform, "value", r.platform)).upper() in wanted_platforms
                    )
                )
            ]
            if not matching and not wanted_pairs and not wanted_plain:
                matching = [
                    float(r.rate_amount)
                    for r in creator_rates
                    if not wanted_platforms
                    or str(getattr(r.platform, "value", r.platform)).upper() in wanted_platforms
                ]
            cheapest = Decimal(str(min(matching))) if matching else None
            floor = prefs.min_rate_inr if prefs and prefs.min_rate_inr is not None else None
            ask = effective_ask(cheapest, floor)
            best_account = None
            best_snapshot = None
            for account in accounts.get(cid, []):
                snap = snapshots.get(account.id)
                if snap is None:
                    continue
                if best_snapshot is None or (snap.followers or 0) > (best_snapshot.followers or 0):
                    best_account, best_snapshot = account, snap
            snapshot = (
                Snapshot(
                    captured_at=best_snapshot.captured_at,
                    followers=best_snapshot.followers,
                    engagement_rate=float(best_snapshot.engagement_rate)
                    if best_snapshot.engagement_rate is not None
                    else None,
                    average_views=float(best_snapshot.average_views)
                    if best_snapshot.average_views is not None
                    else None,
                    median_views=float(best_snapshot.median_views)
                    if best_snapshot.median_views is not None
                    else None,
                    posts_last_30_days=best_snapshot.posts_last_30_days,
                )
                if best_snapshot is not None
                else None
            )
            summary = p.audience_summary or {}
            active, total = collaborations.get(cid, (0, 0))
            out[cid] = CreatorBundle(
                creator_id=cid,
                categories=tuple(p.categories or []),
                content_topics=tuple(p.content_topics or []),
                age_range=_age_band(summary.get("top_age_band")),
                country_code=p.country_code,
                languages=tuple(p.languages or []),
                active_platforms=tuple(sorted({pl for pl, _ in pairs})),
                content_formats=tuple(p.content_formats or []),
                rate_pairs=pairs,
                min_quote=float(ask) if ask is not None else None,
                min_rate=float(floor) if floor is not None else None,
                preferred_models=tuple(prefs.preferred_models or []) if prefs else (),
                accepted_categories=tuple(prefs.accepted_categories or []) if prefs else (),
                snapshot=snapshot,
                semantic_score=semantic.get(cid, 0.0),
                completeness_score=float(p.completeness_score or 0),
                has_oauth_account=any(
                    a.verified_by_oauth or a.data_provenance == DataProvenance.AUTHORIZED_API
                    for a in accounts.get(cid, [])
                ),
                audience_source=str(summary.get("source") or "")[:24] or None,
                past_collaborations=total,
                extra={
                    "values_fit": 1.0 if (prefs and prefs.values_statement) else 0.5,
                    "active_collaborations": active,
                    "reach_band": summary.get("reach_band")
                    or vocab.reach_band(snapshot.followers if snapshot else None),
                    "display_name": p.display_name,
                    "best_platform": str(
                        getattr(best_account.platform, "value", best_account.platform)
                    )
                    if best_account
                    else None,
                },
            )
        return out


# ---- helpers ------------------------------------------------------------------------------


def _dec(value: float | None) -> Decimal | None:
    return None if value is None else Decimal(str(round(float(value), 5)))


def _f(value: Decimal | float | None) -> float | None:
    return None if value is None else float(value)


def _stored_as_of(row: MatchScore) -> datetime | str | None:
    """The date of the metric snapshot a stored score read. Rows written before ``as_of`` was
    kept carry only the snapshot's age at scoring time (``metric_age_days``), which gives the
    same date back; an unknown age (no snapshot) stays unknown."""
    components = row.components or {}
    if components.get("as_of"):
        return components["as_of"]
    age = components.get("metric_age_days")
    if age is None or row.computed_at is None or not components.get("has_api_metrics"):
        return None
    try:
        return row.computed_at - timedelta(days=float(age))
    except (TypeError, ValueError):
        return None


def _stored_quote(row: MatchScore, evidence: Sequence[MatchEvidence]) -> float | None:
    """The cheapest matching rate the score read; older rows keep it only in the budget
    evidence line ("quote 20000")."""
    stored = _f((row.components or {}).get("quote"))
    if stored is not None:
        return stored
    for e in evidence:
        if e.label == "budget_headroom" and (e.value_text or "").startswith("quote "):
            try:
                return float(e.value_text.split()[1])
            except (IndexError, ValueError):
                return None
    return None


def _age_band(value: Any) -> tuple[int, int] | None:
    """'25-34' -> (25, 34); '45+' -> (45, 65)."""
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("+") and text[:-1].isdigit():
        return (int(text[:-1]), 65)
    lo, sep, hi = text.partition("-")
    if sep and lo.strip().isdigit() and hi.strip().isdigit():
        return (int(lo), int(hi))
    return None


def _feature_evidence(
    row: MatchScore, features: dict[str, float], bundle: CreatorBundle
) -> list[MatchEvidence]:
    """The numbers behind a top-K row, as plain evidence the explanation can cite."""
    now = datetime.now(UTC)
    snapshot = bundle.snapshot
    items: list[tuple[str, str, str | None, float | None]] = [
        ("SEMANTIC", "semantic_similarity", None, features["semantic_overall"]),
        (
            "FEATURE",
            "category_overlap",
            ", ".join(bundle.categories)[:240] or None,
            features["category_overlap"],
        ),
        ("FEATURE", "format_coverage", None, features["format_coverage"]),
        (
            "FEATURE",
            "language_overlap",
            ", ".join(bundle.languages)[:240] or None,
            features["language_overlap"],
        ),
        (
            "FEATURE",
            "budget_headroom",
            f"quote {bundle.min_quote:.0f}" if bundle.min_quote else None,
            features["budget_headroom"],
        ),
    ]
    if snapshot is not None:
        items.append(
            (
                "METRIC",
                "followers",
                bundle.extra.get("best_platform"),
                float(snapshot.followers or 0),
            )
        )
        items.append(("METRIC", "engagement_rate", None, float(snapshot.engagement_rate or 0.0)))
    provenance = DataProvenance.AUTHORIZED_API if bundle.has_oauth_account else None
    return [
        MatchEvidence(
            match_score_id=row.id,
            kind=kind,
            label=label,
            value_text=text,
            value_numeric=_dec(number),
            provenance=provenance if kind == "METRIC" else None,
            captured_at=now,
        )
        for kind, label, text, number in items
    ]


def _why(
    features: dict[str, float], sc: dict[str, float], bundle: CreatorBundle, semantic: float
) -> list[str]:
    """Plain reasons a creator can read; numbers come from the stored components only."""
    reasons: list[str] = []
    if features.get("category_overlap", 0) > 0:
        reasons.append("Your categories match what this campaign is looking for.")
    if semantic >= 0.80:
        reasons.append(f"Your recent content is close to this brief (similarity {semantic:.2f}).")
    if sc.get("sc_pay", 0) >= 1.0 and bundle.min_quote:
        reasons.append("The campaign pays at or above your quote.")
    elif 0 < sc.get("sc_pay", 0) < 1.0:
        reasons.append("The campaign pays below your quote; the brand may negotiate.")
    if features.get("format_coverage", 0) >= 1.0:
        reasons.append("You offer every deliverable it asks for.")
    if features.get("language_overlap", 0) > 0:
        reasons.append("You create in a language the brief wants.")
    if sc.get("sc_model", 0) >= 1.0:
        reasons.append("The collaboration model is one you prefer.")
    return reasons[:4]
