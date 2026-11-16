"""The brand page a creator sees (B16), reached from one of the brand's campaigns.

Read-only and deterministic: who the brand is, what it sells, its published campaigns with my
stored match, a track record worked out from real collaborations, its Wall numbers and the
documents I could ask about (B15). Contact details and the GSTIN are never returned.
"""

from __future__ import annotations

from datetime import datetime
from statistics import median
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.enums import BrandProductStatus, CampaignStatus, CollaborationStatus
from app.models.user import User
from app.repositories.brand_repo import BrandRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.collaboration_repo import CollaborationRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.match_repo import MatchRepository
from app.repositories.proposal_repo import ProposalRepository
from app.repositories.wall_repo import WallRepository
from app.schemas.brand_view import (
    BrandAccountOut,
    BrandCampaignOut,
    BrandDocumentOut,
    BrandProductOut,
    BrandViewOut,
    BrandWallOut,
    BrandWallPostOut,
    TrackRecordOut,
)

PUBLISHED_POST = "PUBLISHED"
FOLLOWERS_ONLY = "FOLLOWERS"
RECENT_POSTS = 2
NOT_TAKING = "This brand isn't taking creators yet."


class BrandViewError(Exception):
    """The brand can't be shown (no such campaign, or the brand isn't taking creators)."""


class BrandViewService:
    def __init__(self, db: Session) -> None:
        self._brands = BrandRepository(db)
        self._campaigns = CampaignRepository(db)
        self._creators = CreatorRepository(db)
        self._collaborations = CollaborationRepository(db)
        self._matches = MatchRepository(db)
        self._proposals = ProposalRepository(db)
        self._wall = WallRepository(db)

    def for_creator(self, user: User, campaign_id: UUID) -> BrandViewOut:
        creator = self._creators.get_by_user(user.id)
        if creator is None:
            raise BrandViewError("Set up your creator profile first.")
        campaign = self._campaigns.get(campaign_id)
        brand = self._brands.get(campaign.brand_profile_id) if campaign else None
        if campaign is None or brand is None:
            raise BrandViewError(NOT_TAKING)
        live = [
            c
            for c in self._brands.list_campaigns(brand.id)
            if _value(c.status) == CampaignStatus.PUBLISHED.value
        ]
        scored = bool(self._matches.pair_scores(campaign_id, creator.id))
        if not (brand.is_discoverable or live or scored):
            raise BrandViewError(NOT_TAKING)

        campaigns = self._campaign_rows(live, creator.id)
        ask_campaign_id = campaign_id if scored else None
        if ask_campaign_id is None:
            ask_campaign_id = next((c.id for c in campaigns if c.eligibility_status), None)
        accounts = self._brands.list_accounts(brand.id)
        snapshots = self._brands.latest_snapshots([a.id for a in accounts])
        documents = self._brands.list_documents(brand.id)
        sections = self._brands.chunk_counts([d.id for d in documents])
        since = brand.published_at or brand.created_at
        return BrandViewOut(
            brand_id=brand.id,
            brand_name=brand.brand_name,
            industry=brand.industry,
            city=brand.city,
            description=brand.description,
            website_url=brand.website_url,
            website_verified=brand.website_verified_at is not None,
            logo_uri=brand.logo_uri,
            since_year=since.year if since else None,
            payment_terms_days=brand.default_payment_terms_days,
            accounts=[
                BrandAccountOut(
                    platform=_value(a.platform),
                    handle=a.handle,
                    profile_url=a.profile_url,
                    verified=bool(a.verified_by_oauth),
                    followers=_followers(snapshots.get(a.id)),
                )
                for a in accounts
            ],
            products=[
                BrandProductOut(
                    id=p.id, name=p.name, category=p.category, price_inr=_float(p.price_inr)
                )
                for p in self._brands.list_products(brand.id)
                if _value(p.status) == BrandProductStatus.ACTIVE.value
            ],
            campaigns=campaigns,
            track_record=self._track_record(brand),
            wall=self._wall_summary(user, brand),
            documents=[
                BrandDocumentOut(
                    id=d.id,
                    filename=d.filename,
                    page_count=d.page_count,
                    sections=sections.get(d.id, 0),
                    ingest_status=d.ingest_status,
                    created_at=d.created_at,
                )
                for d in documents
            ],
            ask_campaign_id=ask_campaign_id,
        )

    def _campaign_rows(self, live: list[Campaign], creator_id: UUID) -> list[BrandCampaignOut]:
        """Each published campaign with my stored score and, if I was left out, the rule."""
        names = self._campaigns.product_names([c.product_id for c in live if c.product_id])
        rows = []
        for c in live:
            scores = self._matches.pair_scores(c.id, creator_id)
            score = next((s for s in scores if s.direction == "CREATOR_TO_BRAND"), None) or next(
                iter(scores), None
            )
            excluded = next(
                (e for e in self._matches.list_exclusions(c.id) if e.creator_id == creator_id),
                None,
            )
            req = self._campaigns.get_requirements(c.id)
            rows.append(
                BrandCampaignOut(
                    id=c.id,
                    title=c.title,
                    product_name=names.get(c.product_id) if c.product_id else None,
                    starts_on=c.starts_on,
                    ends_on=c.ends_on,
                    max_rate_inr=_float(req.max_rate_inr) if req else None,
                    content_types=[str(t) for t in (req.content_types or [])] if req else [],
                    eligibility_status=_value(score.eligibility_status) if score else None,
                    reciprocal=_float(score.reciprocal_score) if score else None,
                    excluded_rule=excluded.rule_code if excluded else None,
                )
            )
        return rows

    def _wall_summary(self, user: User, brand: BrandProfile) -> BrandWallOut:
        following = any(f.followed_profile_id == brand.id for f in self._wall.follows_of(user.id))
        recent = [
            p
            for p in self._wall.posts_by_user(brand.user_id)
            if p.author_profile_id == brand.id
            and p.status == PUBLISHED_POST
            and (following or p.visibility != FOLLOWERS_ONLY)
        ][:RECENT_POSTS]
        return BrandWallOut(
            followers=self._wall.follower_count(brand.id),
            posts=self._wall.post_count(brand.id),
            following=following,
            recent=[
                BrandWallPostOut(
                    id=p.id,
                    post_kind=p.post_kind,
                    body=p.body,
                    created_at=p.created_at,
                    reply_count=p.reply_count,
                    reaction_count=p.reaction_count,
                )
                for p in recent
            ],
        )

    def _track_record(self, brand: BrandProfile) -> TrackRecordOut:
        """Completed deals, median days from the end of the work to payout, the creators'
        average rating and the median hours the brand took to answer a creator's pitch."""
        done = [
            c
            for c in self._collaborations.list_for_brand(brand.id)
            if _value(c.status) == CollaborationStatus.COMPLETED.value
        ]
        paid_days = [
            max(0, (c.paid_at.date() - (c.ends_on or c.created_at.date())).days)
            for c in done
            if c.paid_at is not None
        ]
        outcomes = [self._collaborations.outcome_for(c.accepted_proposal_id) for c in done]
        ratings = [o.creator_rating for o in outcomes if o and o.creator_rating is not None]
        replies = [
            _hours(p.created_at, p.responded_at)
            for p in self._proposals.list_for_brand(brand.id)
            if p.responded_at is not None and _value(p.initiated_by) == "CREATOR"
        ]
        return TrackRecordOut(
            completed=len(done),
            paid=len(paid_days),
            pays_within_days=float(median(paid_days)) if paid_days else None,
            rating=round(sum(ratings) / len(ratings), 1) if ratings else None,
            rated_by=len(ratings),
            reply_hours=round(float(median(replies)), 1) if replies else None,
        )


def _followers(snapshot) -> int | None:
    value = getattr(snapshot, "followers", None) if snapshot is not None else None
    return int(value) if value is not None else None


def _hours(start: datetime, end: datetime) -> float:
    if (start.tzinfo is None) != (end.tzinfo is None):
        start, end = start.replace(tzinfo=None), end.replace(tzinfo=None)
    return max(0.0, (end - start).total_seconds() / 3600)


def _float(value) -> float | None:
    return float(value) if value is not None else None


def _value(status) -> str:
    return str(getattr(status, "value", status))
