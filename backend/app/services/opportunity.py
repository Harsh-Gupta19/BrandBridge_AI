"""Read-only, creator-personalized eligibility followed by semantic baseline ranking."""

import numpy as np
from sqlalchemy.orm import Session

from app.ai.embeddings.search_encoder import SearchEncoder
from app.models.enums import EligibilityStatus
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.search_repo import SearchRepository
from app.schemas.search import (
    OpportunityDecision,
    OpportunityHit,
    OpportunityRequest,
    OpportunityResponse,
    SearchKind,
)
from app.services.eligibility import EligibilityService, evaluate
from app.services.search import SearchIndexService, SearchIndexUnavailable


class OpportunityError(Exception):
    pass


class OpportunityService:
    def __init__(self, db: Session, encoder: SearchEncoder):
        self.campaigns = CampaignRepository(db)
        self.creators = CreatorRepository(db)
        self.sources = SearchRepository(db)
        self.index = SearchIndexService(db, encoder)
        self.eligibility = EligibilityService(db)

    def suggest(self, request: OpportunityRequest) -> OpportunityResponse:
        profile = self.creators.get(request.creator_id)
        if profile is None:
            raise OpportunityError("Creator ID was not found.")
        if not profile.is_discoverable:
            raise OpportunityError("Publish the creator profile before testing opportunities.")
        candidates = self.campaigns.list_opportunity_candidates(request.as_of)
        eligible = []
        excluded = []
        for campaign in candidates:
            facts = self.eligibility.campaign_facts(campaign.id)
            facts.today = request.as_of
            # Load just this creator, including campaign-specific competitor evidence.
            creator = self.eligibility.creator_facts(facts, creator_id=profile.id)[0]
            flags = evaluate(creator, facts)
            failures = [flag for flag in flags if flag.status == EligibilityStatus.FAIL]
            if failures:
                excluded.append(OpportunityDecision(
                    campaign_id=campaign.id, title=campaign.title,
                    reasons=[f"{flag.rule.value}: {flag.detail}" for flag in failures],
                ))
            else:
                eligible.append((campaign, flags))

        items = []
        below = 0
        if eligible:
            wanted = {(SearchKind.CREATOR, profile.id)} | {
                (SearchKind.CAMPAIGN, campaign.id) for campaign, _ in eligible
            }
            docs = [doc for doc in self.sources.documents() if (doc.kind, doc.id) in wanted]
            if {(doc.kind, doc.id) for doc in docs} != wanted:
                raise SearchIndexUnavailable("Opportunity source documents are missing.")
            matrix, _ = self.index.read(docs)
            vectors = {(doc.kind, doc.id): matrix[i] for i, doc in enumerate(docs)}
            creator_vector = vectors[(SearchKind.CREATOR, profile.id)]
            for campaign, flags in eligible:
                vector = vectors[(SearchKind.CAMPAIGN, campaign.id)]
                denominator = float(np.linalg.norm(creator_vector) * np.linalg.norm(vector))
                if denominator == 0 or not np.isfinite(denominator):
                    raise SearchIndexUnavailable("Opportunity embeddings are invalid.")
                similarity = float(np.clip(creator_vector @ vector / denominator, -1, 1))
                if similarity < request.min_similarity:
                    below += 1
                    continue
                items.append(OpportunityHit(
                    campaign_id=campaign.id, title=campaign.title,
                    brand_id=campaign.brand_profile_id,
                    semantic_similarity=similarity,
                    eligibility="REVIEW_REQUIRED" if flags else "PASS",
                    review_flags=[f"{flag.rule.value}: {flag.detail}" for flag in flags],
                    reasons=[
                        "No eligibility rule excluded this campaign for this creator.",
                        "Ranked by similarity of creator profile/content to campaign brief.",
                    ],
                ))
        items.sort(key=lambda item: (-item.semantic_similarity, str(item.campaign_id)))
        return OpportunityResponse(
            creator_id=profile.id, creator_name=profile.display_name,
            categories=profile.categories or [], topics=profile.content_topics or [],
            as_of=request.as_of, candidates_evaluated=len(candidates),
            eligible_count=len(eligible), below_similarity_count=below,
            items=items[:request.limit], excluded=excluded,
        )
