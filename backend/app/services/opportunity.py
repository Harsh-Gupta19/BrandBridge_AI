"""Read-only creator opportunities: eligibility, two-sided fit and harmonic ranking."""

import math
from datetime import UTC, datetime
from uuid import UUID

import numpy as np
from sqlalchemy.orm import Session

from app.ai.embeddings.search_encoder import SearchEncoder
from app.core.taxonomy import normalise
from app.models.enums import EligibilityStatus
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.search_repo import SearchRepository
from app.schemas.search import (
    OpportunityDecision,
    OpportunityHit,
    OpportunityRequest,
    OpportunityResponse,
    OpportunitySideScore,
    SearchKind,
)
from app.services.eligibility import (
    CampaignFacts,
    CreatorFacts,
    EligibilityService,
    budget_fit,
    evaluate,
    matching_rates,
)
from app.services.search import SearchIndexService, SearchIndexUnavailable
from app.services.stretch_policy import effective_ask


class OpportunityError(Exception):
    pass


class OpportunityCreatorNotFound(OpportunityError):
    pass


# Explicit baseline hypotheses, not learned weights or calibrated probabilities.
BRAND_WEIGHTS = {"semantic": 0.60, "category_fit": 0.25, "budget_feasibility": 0.15}
CREATOR_WEIGHTS = {"semantic": 0.30, "category_preference": 0.50, "budget_feasibility": 0.20}


def harmonic_mean(brand_score: float, creator_score: float) -> float:
    """A zero on either side gives zero; reject malformed scores rather than ranking NaNs."""
    if any(not math.isfinite(score) or not 0 <= score <= 1
           for score in (brand_score, creator_score)):
        raise ValueError("Fit scores must be finite and between zero and one.")
    if brand_score == 0 or creator_score == 0:
        return 0.0
    return 2 * brand_score * creator_score / (brand_score + creator_score)


def _labels(values: list[str]) -> set[str]:
    return {" ".join(value.casefold().replace("_", " ").replace("-", " ")
                     .replace("&", " and ").split())
            for value in values if value and value.strip()}


def _weighted_fit(components: dict[str, float | None], weights: dict[str, float]) -> OpportunitySideScore:
    observed = sum(weight for name, weight in weights.items() if components[name] is not None)
    if observed == 0:
        raise ValueError("At least one scoring signal is required.")
    effective = {name: weight / observed for name, weight in weights.items()
                 if components[name] is not None}
    if any(not math.isfinite(value) or not 0 <= value <= 1
           for value in components.values() if value is not None):
        raise ValueError("Scoring components must be finite and between zero and one.")
    score = sum(components[name] * weight for name, weight in effective.items())
    return OpportunitySideScore(
        score=min(1.0, max(0.0, score)), components=components,
        effective_weights=effective, observed_weight=observed,
    )


def reciprocal_fit(
    *, semantic: float, creator_categories: list[str], campaign_categories: list[str],
    accepted_categories: list[str], budget_feasibility: float | None,
    creator_category_context: list[str] | None = None,
) -> tuple[OpportunitySideScore, OpportunitySideScore, float]:
    """Same independent pair scores regardless of who views the collaboration."""
    if not math.isfinite(semantic) or not -1 <= semantic <= 1:
        raise ValueError("Semantic similarity must be finite and between minus one and one.")
    wanted, made, accepted = map(_labels, (
        campaign_categories, creator_categories, accepted_categories,
    ))
    # Categories through the taxonomy when both sides have a reading (ids or older words):
    # the average, over the wanted categories, of the closest thing the creator makes.
    wanted_refs = normalise.normalise_categories(campaign_categories, campaign_categories)
    made_refs = normalise.normalise_categories(creator_categories)
    if wanted_refs and made_refs:
        category_fit = sum(
            normalise.best_related([ref], made_refs) for ref in wanted_refs
        ) / len(wanted_refs)
    else:  # no taxonomy reading on one side: the earlier comparison of the labels as text
        category_fit = len(wanted & made) / len(wanted) if wanted and made else None
    context = _labels(creator_category_context) if creator_category_context is not None else wanted
    # A complete preferred label can occur in a longer business label, e.g.
    # "Fashion & Accessories" in "Fashion & accessories retail". Never match partial words.
    preference = float(any(f" {label} " in f" {business} "
                           for label in accepted for business in context)) \
        if context and accepted else None
    # Negative cosine contributes no positive fit; raw cosine remains available in the response.
    semantic = max(0.0, semantic)
    brand = _weighted_fit({
        "semantic": semantic, "category_fit": category_fit,
        "budget_feasibility": budget_feasibility,
    }, BRAND_WEIGHTS)
    creator = _weighted_fit({
        "semantic": semantic, "category_preference": preference,
        "budget_feasibility": budget_feasibility,
    }, CREATOR_WEIGHTS)
    return brand, creator, harmonic_mean(brand.score, creator.score)


def _budget_feasibility(creator: CreatorFacts, campaign: CampaignFacts, currency: str) -> float | None:
    rates = matching_rates(creator, campaign)
    cap = campaign.max_rate_inr
    # No FX conversion, no comparison of total campaign budget with a per-deliverable quote.
    if cap is None or not rates or currency != "INR" or any(r.currency != "INR" for r in rates):
        return None
    quote = min(rate.rate_amount for rate in rates)
    ask = effective_ask(quote, creator.min_rate_inr)
    if cap <= 0:
        return float(ask == 0 and cap == 0)
    return budget_fit(ask, cap)


class OpportunityService:
    def __init__(self, db: Session, encoder: SearchEncoder):
        self.campaigns = CampaignRepository(db)
        self.creators = CreatorRepository(db)
        self.sources = SearchRepository(db)
        self.index = SearchIndexService(db, encoder)
        self.eligibility = EligibilityService(db)

    def suggest_for_user(
        self, user_id: UUID, *, limit: int = 10, offset: int = 0, min_creator_score: float = 0.5,
    ) -> OpportunityResponse:
        profile = self.creators.get_by_user(user_id)
        if profile is None:
            raise OpportunityCreatorNotFound("Create your creator profile to see opportunities.")
        return self.suggest(OpportunityRequest(
            creator_id=profile.id, as_of=datetime.now(UTC).date(), limit=limit, offset=offset,
            min_creator_score=min_creator_score,
        ))

    def suggest(self, request: OpportunityRequest) -> OpportunityResponse:
        profile = self.creators.get(request.creator_id)
        if profile is None:
            raise OpportunityError("Creator ID was not found.")
        if not profile.is_discoverable:
            raise OpportunityError("Publish the creator profile before testing opportunities.")
        preferences = self.creators.get_preferences(profile.id)
        candidates = self.campaigns.list_opportunity_candidates(request.as_of)
        campaign_facts = self.eligibility.campaign_facts_many(candidates)
        for facts in campaign_facts.values():
            facts.today = request.as_of
        creators = self.eligibility.creator_facts_for_campaigns(
            list(campaign_facts.values()), creator_id=profile.id,
        )
        requirements_by_id = self.campaigns.requirements_for([c.id for c in candidates])
        eligible = []
        excluded = []
        for campaign in candidates:
            facts = campaign_facts[campaign.id]
            creator = creators[0]
            flags = evaluate(creator, facts)
            failures = [flag for flag in flags if flag.status == EligibilityStatus.FAIL]
            if failures:
                excluded.append(OpportunityDecision(
                    campaign_id=campaign.id, title=campaign.title,
                    reasons=[f"{flag.rule.value}: {flag.detail}" for flag in failures],
                ))
            else:
                requirements = requirements_by_id[campaign.id]
                eligible.append((campaign, flags, facts, creator, requirements))

        items = []
        below = 0
        gated = []
        if eligible:
            business_categories = self.campaigns.opportunity_categories(
                [campaign.id for campaign, *_ in eligible]
            )
            wanted = {(SearchKind.CREATOR, profile.id)} | {
                (SearchKind.CAMPAIGN, campaign.id) for campaign, *_ in eligible
            }
            docs = self.sources.documents(entity_ids=wanted)
            if {(doc.kind, doc.id) for doc in docs} != wanted:
                raise SearchIndexUnavailable("Opportunity source documents are missing.")
            matrix, _ = self.index.read(docs)
            vectors = {(doc.kind, doc.id): matrix[i] for i, doc in enumerate(docs)}
            creator_vector = vectors[(SearchKind.CREATOR, profile.id)]
            for campaign, flags, facts, creator, requirements in eligible:
                vector = vectors[(SearchKind.CAMPAIGN, campaign.id)]
                denominator = float(np.linalg.norm(creator_vector) * np.linalg.norm(vector))
                if denominator == 0 or not np.isfinite(denominator):
                    raise SearchIndexUnavailable("Opportunity embeddings are invalid.")
                similarity = float(np.clip(creator_vector @ vector / denominator, -1, 1))
                if similarity < request.min_similarity:
                    below += 1
                    continue
                categories = requirements.preferred_categories or (
                    [requirements.category] if requirements.category else []
                )
                brand_score, creator_score, reciprocal = reciprocal_fit(
                    semantic=similarity, creator_categories=profile.categories or [],
                    campaign_categories=categories,
                    accepted_categories=(preferences.accepted_categories or []) if preferences else [],
                    budget_feasibility=_budget_feasibility(creator, facts, campaign.currency),
                    creator_category_context=business_categories.get(campaign.id) or (
                        [requirements.category] if requirements.category else categories
                    ),
                )
                if creator_score.score < request.min_creator_score:
                    gated.append(OpportunityDecision(
                        campaign_id=campaign.id, title=campaign.title,
                        reasons=[f"Creator-side fit {creator_score.score:.4f} is below "
                                 f"the {request.min_creator_score:.4f} threshold."],
                    ))
                    continue
                items.append(OpportunityHit(
                    campaign_id=campaign.id, title=campaign.title,
                    brand_id=campaign.brand_profile_id,
                    semantic_similarity=similarity,
                    eligibility="REVIEW_REQUIRED" if flags else "PASS",
                    review_flags=[f"{flag.rule.value}: {flag.detail}" for flag in flags],
                    brand_side_score=brand_score.score, creator_side_score=creator_score.score,
                    reciprocal_score=reciprocal,
                    brand_components=brand_score, creator_components=creator_score,
                    brief_excerpt=(campaign.brief or campaign.raw_brief or "")[:360],
                    reasons=[
                        "No eligibility rule excluded this campaign for this creator.",
                        f"Brand-side fit {brand_score.score:.4f}; "
                        f"creator-side fit {creator_score.score:.4f}; "
                        f"harmonic mean {reciprocal:.4f}.",
                        ("Campaign matches your accepted categories."
                         if creator_score.components["category_preference"] == 1 else
                         "Campaign does not match your accepted categories."
                         if creator_score.components["category_preference"] == 0 else
                         "Category preference could not be compared; omitted from your score."),
                        (f"Rate-versus-cap feasibility: "
                         f"{creator_score.components['budget_feasibility']:.4f}."
                         if creator_score.components["budget_feasibility"] is not None else
                         "A comparable INR rate and cap are unavailable; budget signal omitted."),
                    ],
                ))
        items.sort(key=lambda item: (-item.reciprocal_score, str(item.campaign_id)))
        return OpportunityResponse(
            creator_id=profile.id, creator_name=profile.display_name,
            categories=profile.categories or [], topics=profile.content_topics or [],
            as_of=request.as_of, candidates_evaluated=len(candidates),
            eligible_count=len(eligible), below_similarity_count=below,
            below_creator_score_count=len(gated), min_creator_score=request.min_creator_score,
            creator_gate_excluded=gated,
            items=items[request.offset:request.offset + request.limit], total=len(items),
            excluded=excluded,
        )
