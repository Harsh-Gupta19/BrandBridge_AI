"""A06 Notifications: what is waiting on me and what happened to my posts, read-only.

There is no notifications table (and this module adds none). The inbox is derived on every
request, for the profile of the active role (``X-Active-Role``), from rows that already exist:

- proposals waiting on my answer: the same last-actor rule as ``ProposalService`` (whoever
  wrote the current version waits; the other side answers), read from its list rows;
- collaborations needing my action: an agreement draft I have not approved, and for the brand
  content in review and a completed collaboration with no payment recorded;
- Wall activity: comments and reactions others left on my posts, and new followers;
- creators only: the top campaigns of the stored opportunity feed not yet proposed on;
- brands only: uploaded documents that finished processing (READY) or failed.

Read / unread is not stored on the server; the browser keeps it. Nothing here writes, commits
or calls an LLM.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.enums import InitiatedBy
from app.models.user import User
from app.repositories.brand_repo import BrandRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.collaboration_repo import CollaborationRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.document_repo import DocumentRepository
from app.repositories.match_repo import MatchRepository
from app.repositories.proposal_repo import ProposalRepository
from app.repositories.wall_repo import WallRepository
from app.schemas.notification import NotificationOut, NotificationsOut
from app.services.proposal import ProposalService
from app.services.wall import WallService

BRAND = InitiatedBy.BRAND.value
CREATOR = InitiatedBy.CREATOR.value
OPPORTUNITY_DIRECTION = "CREATOR_TO_BRAND"  # discovery.DIRECTION_CREATOR
MAX_PER_SOURCE = 30
MAX_ITEMS = 100
OPPORTUNITIES_SHOWN = 5
EXCERPT = 90


def _status(value: object) -> str:
    return str(getattr(value, "value", value))


def excerpt(text: str | None, limit: int = EXCERPT) -> str:
    """The start of a text on one line, cut at a word with an ellipsis."""
    flat = " ".join((text or "").split())
    if len(flat) <= limit:
        return flat
    return flat[:limit].rsplit(" ", 1)[0].rstrip(",.;:") + "…"


def _sort_key(item: NotificationOut) -> datetime:
    when = item.created_at
    if when is None:
        return datetime.min.replace(tzinfo=UTC)
    return when if when.tzinfo else when.replace(tzinfo=UTC)


class NotificationService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._brands = BrandRepository(db)
        self._creators = CreatorRepository(db)
        self._campaigns = CampaignRepository(db)
        self._collaborations = CollaborationRepository(db)
        self._proposals = ProposalRepository(db)
        self._matches = MatchRepository(db)
        self._wall = WallRepository(db)
        self._documents_repo = DocumentRepository(db)

    def inbox(self, user: User, active_role: str | None) -> NotificationsOut:
        actor = WallService(self._db).actor(user, active_role)
        if actor is None:
            return NotificationsOut()
        role, profile_id, _name = actor
        items = [
            *self._proposals_waiting(user, role),
            *self._collaborations_waiting(role, profile_id),
            *self._wall_activity(user, profile_id),
        ]
        if role == CREATOR:
            items += self._opportunities(profile_id)
        else:
            items += self._documents(profile_id)
        items.sort(key=_sort_key, reverse=True)
        items = items[:MAX_ITEMS]
        counts: dict[str, int] = {}
        for item in items:
            counts[item.category] = counts.get(item.category, 0) + 1
        return NotificationsOut(role=role, items=items, counts=counts)

    # ---- proposals -------------------------------------------------------------------

    def _proposals_waiting(self, user: User, role: str) -> list[NotificationOut]:
        out = []
        for row in ProposalService(self._db).list(user).items:
            if row.my_side != role or row.waiting_on != "ME":
                continue
            other = row.creator.name if role == BRAND else row.brand.name
            out.append(
                NotificationOut(
                    id=f"proposal:{row.id}:{row.current_version}",
                    kind="PROPOSAL",
                    category="proposals",
                    actor=other or None,
                    title=row.campaign.title,
                    status=row.status,
                    amount=row.amount,
                    previous_amount=(
                        row.opening_amount if row.current_version > 1 else None
                    ),
                    currency=row.currency,
                    match=row.match,
                    needs_action=True,
                    target_kind="PROPOSAL",
                    target_id=row.id,
                    created_at=row.updated_at or row.created_at,
                )
            )
        return out[:MAX_PER_SOURCE]

    # ---- collaborations --------------------------------------------------------------

    def _collaborations_waiting(self, role: str, profile_id: UUID) -> list[NotificationOut]:
        rows = (
            self._collaborations.list_for_brand(profile_id)
            if role == BRAND
            else self._collaborations.list_for_creator(profile_id)
        )
        out: list[NotificationOut] = []
        for collaboration in rows:
            status = _status(collaboration.status)
            if status == "CANCELLED":
                continue
            campaign = self._campaigns.get(collaboration.campaign_id)
            if role == BRAND:
                creator = self._creators.get(collaboration.creator_id)
                other = creator.display_name if creator else None
            else:
                brand = self._brands.get(collaboration.brand_id)
                other = brand.brand_name if brand else None
            amount = collaboration.agreed_amount
            shared = {
                "category": "collaborations",
                "actor": other,
                "title": campaign.title if campaign else "",
                "status": status,
                "amount": float(amount) if amount is not None else None,
                "currency": collaboration.currency,
                "needs_action": True,
                "target_kind": "COLLABORATION",
                "target_id": collaboration.id,
            }
            agreement = self._collaborations.latest_agreement(collaboration.id)
            if agreement is not None and status != "COMPLETED":
                mine = (
                    agreement.brand_approved_at if role == BRAND else agreement.creator_approved_at
                )
                if mine is None:
                    out.append(
                        NotificationOut(
                            id=f"agreement:{agreement.id}",
                            kind="AGREEMENT",
                            created_at=agreement.created_at,
                            **shared,
                        )
                    )
            # Collaborations keep no status timestamps, so these two carry the start date.
            if role == BRAND and status == "IN_REVIEW":
                out.append(
                    NotificationOut(
                        id=f"review:{collaboration.id}",
                        kind="DRAFT_REVIEW",
                        created_at=collaboration.created_at,
                        **shared,
                    )
                )
            if role == BRAND and status == "COMPLETED" and collaboration.paid_at is None:
                out.append(
                    NotificationOut(
                        id=f"payment:{collaboration.id}",
                        kind="PAYMENT",
                        created_at=collaboration.created_at,
                        **shared,
                    )
                )
        return out[:MAX_PER_SOURCE]

    # ---- the Wall --------------------------------------------------------------------

    def _wall_activity(self, user: User, profile_id: UUID) -> list[NotificationOut]:
        out: list[NotificationOut] = []
        comments = self._wall.comments_on_profile_posts(profile_id, user.id, MAX_PER_SOURCE)
        for comment, post in comments:
            out.append(
                NotificationOut(
                    id=f"comment:{comment.id}",
                    kind="COMMENT",
                    category="wall",
                    actor=self._name_of(comment.author_user_id, _status(comment.author_role)),
                    title=excerpt(post.body),
                    body=excerpt(comment.body),
                    target_kind="WALL_POST",
                    target_id=post.id,
                    created_at=comment.created_at,
                )
            )
        reactions = self._wall.reactions_on_profile_posts(profile_id, user.id, MAX_PER_SOURCE)
        for reaction, post in reactions:
            out.append(
                NotificationOut(
                    id=f"reaction:{post.id}:{reaction.user_id}",
                    kind="REACTION",
                    category="wall",
                    actor=self._name_of(reaction.user_id),
                    title=excerpt(post.body),
                    target_kind="WALL_POST",
                    target_id=post.id,
                    created_at=reaction.created_at,
                )
            )
        for follow in self._wall.followers_of(profile_id, MAX_PER_SOURCE):
            if follow.follower_user_id == user.id:
                continue
            out.append(
                NotificationOut(
                    id=f"follow:{follow.follower_user_id}:{profile_id}",
                    kind="FOLLOW",
                    category="wall",
                    actor=self._name_of(follow.follower_user_id),
                    title="",
                    target_kind="WALL_ME",
                    created_at=follow.created_at,
                )
            )
        return out

    def _name_of(self, user_id: UUID, role: str | None = None) -> str | None:
        """The person's profile name on ``role``'s side, else whichever profile they have."""
        creator = self._creators.get_by_user(user_id)
        brand = self._brands.get_by_user(user_id)
        if role == BRAND and brand is not None:
            return brand.brand_name
        if creator is not None:
            return creator.display_name
        return brand.brand_name if brand is not None else None

    # ---- creators: the opportunity feed ----------------------------------------------

    def _opportunities(self, creator_id: UUID) -> list[NotificationOut]:
        proposed = {p.campaign_id for p in self._proposals.list_for_creator(creator_id)}
        out = []
        # The stored opportunity rows (main keeps the creator's top few, in rank order).
        for score in self._matches.scores_for(direction=OPPORTUNITY_DIRECTION, creator_id=creator_id):
            if score.campaign_id in proposed:
                continue
            campaign = self._campaigns.get(score.campaign_id)
            if campaign is None:
                continue
            brand = self._brands.get(campaign.brand_profile_id)
            budget = campaign.budget_max
            out.append(
                NotificationOut(
                    id=f"opportunity:{score.id}",
                    kind="OPPORTUNITY",
                    category="opportunities",
                    actor=brand.brand_name if brand else None,
                    title=campaign.title,
                    amount=float(budget) if budget is not None else None,
                    currency=campaign.currency,
                    target_kind="OPPORTUNITY",
                    target_id=campaign.id,
                    created_at=score.computed_at,
                )
            )
            if len(out) >= OPPORTUNITIES_SHOWN:
                break
        return out

    # ---- brands: documents -----------------------------------------------------------

    def _documents(self, brand_id: UUID) -> list[NotificationOut]:
        """Documents that finished processing or failed, newest first (the ingest outcome)."""
        done = [d for d in self._documents_repo.list_for_brand(brand_id)
                if d.ingest_status in ("READY", "FAILED")]  # fmt: skip
        done.sort(key=lambda d: d.updated_at or d.created_at, reverse=True)
        return [
            NotificationOut(
                id=f"document:{d.id}:{d.ingest_status}",
                kind="DOCUMENT",
                category="documents",
                title=d.filename,
                status=d.ingest_status,
                pages=d.page_count,
                needs_action=d.ingest_status == "FAILED",
                target_kind="DOCUMENT",
                target_id=d.id,
                created_at=d.updated_at or d.created_at,
            )
            for d in done[:MAX_PER_SOURCE]
        ]
