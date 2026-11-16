"""Proposals: one table for a brand's invitation and a creator's pitch (Build Manual Part 4).

State machine (``ProposalStatus``):

    SUBMITTED ──counter──> COUNTER_OFFER ──counter──> COUNTER_OFFER ...
        │                       │
        ├── accept (by the other side) ──> ACCEPTED  + one collaboration row
        ├── reject (by the other side) ──> REJECTED
        └── withdraw (by the side that wrote the current version) ──> WITHDRAWN

Every change of terms is a ``proposal_versions`` row; ``current_version`` points at the one
on the table. "The other side" is always the side that did not write the current version, so
whoever made the last offer waits, and whoever received it answers. No transition happens
without an authenticated person asking for it (rule 17); nothing here calls an LLM.

Services own the transaction: every public method commits.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.collaboration import Collaboration
from app.models.creator_profile import CreatorProfile
from app.models.enums import CampaignStatus, CollaborationStatus, InitiatedBy, ProposalStatus
from app.models.message import Message
from app.models.proposal import Proposal
from app.models.proposal_version import ProposalVersion
from app.models.user import User
from app.repositories.brand_repo import BrandRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.collaboration_repo import CollaborationRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.match_repo import MatchRepository
from app.repositories.proposal_repo import OPEN_STATUSES, ProposalRepository
from app.schemas.proposal import (
    CampaignRefOut,
    CardLineOut,
    CounterIn,
    InvitationsFromDraftsOut,
    MatchEvidenceOut,
    MessageOut,
    PartyOut,
    ProposalContextOut,
    ProposalCreate,
    ProposalDetailOut,
    ProposalListOut,
    ProposalMatchOut,
    ProposalPermissionsOut,
    ProposalSummaryOut,
    VersionOut,
)
from app.services.invite_drafts import card_total

BRAND = InitiatedBy.BRAND.value
CREATOR = InitiatedBy.CREATOR.value


class ProposalError(Exception):
    """Plain-language message for the user; the route maps it to 404 / 409."""


class ProposalForbiddenError(ProposalError):
    """The user is not a party to this proposal, campaign or profile."""


class ProposalConflictError(ProposalError):
    """The transition is not allowed from the current state, or a duplicate."""


@dataclass(frozen=True)
class Parties:
    campaign: Campaign
    brand: BrandProfile
    creator: CreatorProfile
    my_side: str  # BRAND | CREATOR


def _status(value: object) -> str:
    return str(getattr(value, "value", value))


class ProposalService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._proposals = ProposalRepository(db)
        self._collaborations = CollaborationRepository(db)
        self._campaigns = CampaignRepository(db)
        self._brands = BrandRepository(db)
        self._creators = CreatorRepository(db)
        self._matches = MatchRepository(db)

    # ---- create ----------------------------------------------------------------------

    def invite(
        self, user: User, campaign_id: UUID, body: ProposalCreate, creator_id: UUID
    ) -> ProposalDetailOut:
        """A brand invites one creator to its published campaign."""
        campaign = self._published_campaign(campaign_id)
        brand = self._brands.get_by_user(user.id)
        if brand is None or campaign.brand_profile_id != brand.id:
            raise ProposalForbiddenError("This is not your campaign.")
        creator = self._creators.get(creator_id)
        if creator is None:
            raise ProposalError("Creator not found.")
        return self._create(user, campaign, brand, creator, body, InitiatedBy.BRAND)

    def pitch(self, user: User, campaign_id: UUID, body: ProposalCreate) -> ProposalDetailOut:
        """A creator pitches a published campaign."""
        campaign = self._published_campaign(campaign_id)
        creator = self._creators.get_by_user(user.id)
        if creator is None:
            raise ProposalForbiddenError("Set up your creator profile first.")
        brand = self._brands.get(campaign.brand_profile_id)
        if brand is None:
            raise ProposalError("Brand not found.")
        return self._create(user, campaign, brand, creator, body, InitiatedBy.CREATOR)

    def invitations_from_drafts(self, user: User, campaign_id: UUID) -> InvitationsFromDraftsOut:
        """Turn the approved workflow drafts (E05) into invitations, one per creator, skipping
        pairs that already have an open proposal. Reads the drafts the workflow stored on the
        score rows, so it works after an API restart."""
        campaign = self._published_campaign(campaign_id)
        brand = self._brands.get_by_user(user.id)
        if brand is None or campaign.brand_profile_id != brand.id:
            raise ProposalForbiddenError("This is not your campaign.")
        created: list[ProposalSummaryOut] = []
        skipped = 0
        rows = self._matches.list_scores(campaign_id, direction="BRAND_TO_CREATOR", limit=500)
        for row in rows:
            draft = (row.components or {}).get("proposal_draft")
            if not draft or not draft.get("text"):
                continue
            if self._proposals.open_for_pair(campaign_id, row.creator_id) is not None:
                skipped += 1
                continue
            creator = self._creators.get(row.creator_id)
            if creator is None:
                continue
            body = ProposalCreate(message=draft["text"][:2000], match_score_id=row.id)
            created.append(
                self._create(
                    user, campaign, brand, creator, body, InitiatedBy.BRAND, ai_assisted=True
                )
            )
        return InvitationsFromDraftsOut(created=created, skipped=skipped)

    def _published_campaign(self, campaign_id: UUID) -> Campaign:
        campaign = self._campaigns.get(campaign_id)
        if campaign is None:
            raise ProposalError("Campaign not found.")
        if campaign.status != CampaignStatus.PUBLISHED:
            raise ProposalConflictError("Only a published campaign can take proposals.")
        return campaign

    def _create(
        self,
        user: User,
        campaign: Campaign,
        brand: BrandProfile,
        creator: CreatorProfile,
        body: ProposalCreate,
        initiated_by: InitiatedBy,
        *,
        ai_assisted: bool = False,
    ) -> ProposalDetailOut:
        if self._proposals.open_for_pair(campaign.id, creator.id) is not None:
            raise ProposalConflictError(
                "There is already an open proposal between this campaign and this creator."
            )
        deliverables = [d.model_dump() for d in body.deliverables]
        proposal = self._proposals.add(
            Proposal(
                campaign_id=campaign.id,
                creator_profile_id=creator.id,
                status=ProposalStatus.SUBMITTED,
                message=body.message,
                commercial_offer=body.amount,
                initiated_by=initiated_by,
                match_score_id=body.match_score_id,
                deliverables=deliverables,
                currency=campaign.currency or "INR",
                collaboration_model=body.collaboration_model,
                current_version=1,
                ai_assisted=ai_assisted,
            )
        )
        self._proposals.add_version(
            ProposalVersion(
                proposal_id=proposal.id,
                version_no=1,
                amount=body.amount,
                currency=proposal.currency,
                deliverables=deliverables,
                message=body.message,
                created_by_user_id=user.id,
                created_by_role=initiated_by,
            )
        )
        self._db.commit()
        return self.get(user, proposal.id)

    # ---- read ------------------------------------------------------------------------

    def list(
        self, user: User, *, box: str = "all", status: ProposalStatus | None = None
    ) -> ProposalListOut:
        brand = self._brands.get_by_user(user.id)
        creator = self._creators.get_by_user(user.id)
        rows: list[tuple[Proposal, str]] = []
        if brand is not None:
            rows += [(p, BRAND) for p in self._proposals.list_for_brand(brand.id)]
        if creator is not None:
            rows += [(p, CREATOR) for p in self._proposals.list_for_creator(creator.id)]
        counts = self._proposals.status_counts([p for p, _ in rows])
        collab_ids = self._collaborations.for_proposals([p.id for p, _ in rows])
        items = []
        for proposal, side in rows:
            summary = self._summary(proposal, side, collab_ids.get(proposal.id))
            if status is not None and summary.status != _status(status):
                continue
            if box in ("incoming", "outgoing") and summary.box != box:
                continue
            items.append(summary)
        items.sort(key=lambda s: s.updated_at or s.created_at or datetime.min, reverse=True)
        return ProposalListOut(items=items, counts=counts)

    def get(self, user: User, proposal_id: UUID) -> ProposalDetailOut:
        proposal, parties = self._load(user, proposal_id)
        return self._detail(proposal, parties)

    # ---- transitions -----------------------------------------------------------------

    def counter(self, user: User, proposal_id: UUID, body: CounterIn) -> ProposalDetailOut:
        proposal, parties = self._load(user, proposal_id)
        self._must_be_open(proposal)
        current = self._proposals.current_version(proposal)
        amount = body.amount if body.amount is not None else proposal.commercial_offer
        deliverables = (
            [d.model_dump() for d in body.deliverables]
            if body.deliverables is not None
            else list(proposal.deliverables or [])
        )
        message = (
            body.message if body.message is not None else (current.message if current else None)
        )
        proposal.current_version = int(proposal.current_version) + 1
        proposal.commercial_offer = amount
        proposal.deliverables = deliverables
        proposal.message = message
        proposal.status = ProposalStatus.COUNTER_OFFER
        self._proposals.add_version(
            ProposalVersion(
                proposal_id=proposal.id,
                version_no=proposal.current_version,
                amount=amount,
                currency=proposal.currency,
                deliverables=deliverables,
                message=message,
                created_by_user_id=user.id,
                created_by_role=InitiatedBy(parties.my_side),
            )
        )
        self._db.commit()
        return self.get(user, proposal_id)

    def accept(self, user: User, proposal_id: UUID) -> ProposalDetailOut:
        proposal, parties = self._load(user, proposal_id)
        self._must_be_open(proposal)
        if self._last_actor(proposal) == parties.my_side:
            raise ProposalConflictError("The other side has to answer this offer.")
        proposal.status = ProposalStatus.ACCEPTED
        proposal.responded_at = datetime.now(UTC)
        self._collaborations.add(
            Collaboration(
                accepted_proposal_id=proposal.id,
                campaign_id=proposal.campaign_id,
                creator_id=proposal.creator_profile_id,
                brand_id=parties.brand.id,
                status=CollaborationStatus.ACTIVE,
                agreed_amount=proposal.commercial_offer,
                currency=proposal.currency,
                starts_on=parties.campaign.starts_on,
                ends_on=parties.campaign.ends_on,
            )
        )
        self._db.commit()
        return self.get(user, proposal_id)

    def reject(self, user: User, proposal_id: UUID) -> ProposalDetailOut:
        proposal, parties = self._load(user, proposal_id)
        self._must_be_open(proposal)
        if self._last_actor(proposal) == parties.my_side:
            raise ProposalConflictError("You made this offer; withdraw it instead.")
        proposal.status = ProposalStatus.REJECTED
        proposal.responded_at = datetime.now(UTC)
        self._db.commit()
        return self.get(user, proposal_id)

    def withdraw(self, user: User, proposal_id: UUID) -> ProposalDetailOut:
        proposal, parties = self._load(user, proposal_id)
        self._must_be_open(proposal)
        if self._last_actor(proposal) != parties.my_side:
            raise ProposalConflictError("Only the side that made the current offer can withdraw.")
        proposal.status = ProposalStatus.WITHDRAWN
        proposal.responded_at = datetime.now(UTC)
        self._db.commit()
        return self.get(user, proposal_id)

    def add_message(self, user: User, proposal_id: UUID, body: str) -> ProposalDetailOut:
        proposal, _parties = self._load(user, proposal_id)
        self._proposals.add_message(
            Message(proposal_id=proposal.id, sender_user_id=user.id, body=body.strip())
        )
        self._db.commit()
        return self.get(user, proposal_id)

    # ---- helpers ---------------------------------------------------------------------

    def _load(self, user: User, proposal_id: UUID) -> tuple[Proposal, Parties]:
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            raise ProposalError("Proposal not found.")
        campaign = self._campaigns.get(proposal.campaign_id)
        brand = self._brands.get(campaign.brand_profile_id) if campaign else None
        creator = self._creators.get(proposal.creator_profile_id)
        if campaign is None or brand is None or creator is None:
            raise ProposalError("Proposal not found.")
        if brand.user_id == user.id:
            side = BRAND
        elif creator.user_id == user.id:
            side = CREATOR
        else:
            raise ProposalForbiddenError("You are not a party to this proposal.")
        return proposal, Parties(campaign=campaign, brand=brand, creator=creator, my_side=side)

    @staticmethod
    def _must_be_open(proposal: Proposal) -> None:
        if proposal.status not in OPEN_STATUSES:
            label = _status(proposal.status).lower().replace("_", " ")
            raise ProposalConflictError(f"This proposal is already {label}.")

    def _last_actor(self, proposal: Proposal) -> str:
        current = self._proposals.current_version(proposal)
        if current is not None:
            return _status(current.created_by_role)
        return _status(proposal.initiated_by)

    def _summary(
        self, proposal: Proposal, side: str, collaboration_id: UUID | None
    ) -> ProposalSummaryOut:
        campaign = self._campaigns.get(proposal.campaign_id)
        brand = self._brands.get(campaign.brand_profile_id) if campaign else None
        creator = self._creators.get(proposal.creator_profile_id)
        initiated = _status(proposal.initiated_by)
        offer = proposal.commercial_offer
        first = self._proposals.first_version(proposal.id)
        score = (
            self._matches.get_score(proposal.match_score_id) if proposal.match_score_id else None
        )
        last_actor = self._last_actor(proposal)
        if proposal.status not in OPEN_STATUSES:
            waiting_on = "NOBODY"
        else:
            waiting_on = "THEM" if last_actor == side else "ME"
        return ProposalSummaryOut(
            id=proposal.id,
            campaign=CampaignRefOut(
                id=proposal.campaign_id,
                title=campaign.title if campaign else "",
                status=_status(campaign.status) if campaign else "",
            ),
            brand=PartyOut(
                id=brand.id if brand else proposal.campaign_id,
                name=brand.brand_name if brand else "",
            ),
            creator=PartyOut(
                id=proposal.creator_profile_id, name=creator.display_name if creator else ""
            ),
            status=_status(proposal.status),
            initiated_by=initiated,
            my_side=side,
            box="outgoing" if initiated == side else "incoming",
            amount=float(offer) if offer is not None else None,
            currency=proposal.currency,
            current_version=int(proposal.current_version),
            collaboration_model=proposal.collaboration_model,
            collaboration_id=collaboration_id,
            ai_assisted=bool(proposal.ai_assisted),
            last_actor=last_actor,
            waiting_on=waiting_on,
            opening_amount=_float(first.amount) if first is not None else None,
            match=_float(score.reciprocal_score) if score is not None else None,
            created_at=proposal.created_at,
            updated_at=proposal.updated_at,
        )

    def context(self, proposal: Proposal) -> ProposalContextOut:
        """The offer priced at the creator's card, the brief, both profiles and the
        stored match; also shown on the collaboration (C07 terms at a glance)."""
        campaign = self._campaigns.get(proposal.campaign_id)
        brand = self._brands.get(campaign.brand_profile_id) if campaign else None
        creator = self._creators.get(proposal.creator_profile_id)
        requirements = self._campaigns.get_requirements(proposal.campaign_id)
        rates = self._creators.list_active_rates(proposal.creator_profile_id)
        lines: list[CardLineOut] = []
        for item in proposal.deliverables or []:
            content_type = str(item.get("content_type") or "")
            quantity = int(item.get("quantity") or 1)
            unit = card_total(rates, [content_type])
            lines.append(
                CardLineOut(
                    content_type=content_type,
                    quantity=quantity,
                    platform=item.get("platform"),
                    unit_rate=unit,
                    line_total=unit * quantity if unit is not None else None,
                )
            )
        totals = [line.line_total for line in lines]
        total = sum(t for t in totals if t is not None) if totals and None not in totals else None
        return ProposalContextOut(
            card_lines=lines,
            card_total=total,
            cap=_float(requirements.max_rate_inr) if requirements else None,
            budget_max=_float(campaign.budget_max) if campaign else None,
            starts_on=campaign.starts_on if campaign else None,
            ends_on=campaign.ends_on if campaign else None,
            exclusivity_days=requirements.exclusivity_days if requirements else None,
            exclusivity_scope=requirements.exclusivity_scope if requirements else None,
            constraints=list(requirements.mandatory_constraints or []) if requirements else [],
            geographies=list(requirements.geographies or []) if requirements else [],
            languages=list(requirements.languages or []) if requirements else [],
            brand_industry=brand.industry if brand else None,
            brand_city=brand.city if brand else None,
            brand_website=brand.website_url if brand else None,
            brand_description=brand.description if brand else None,
            brand_verified=bool(brand and brand.website_verified_at),
            brand_contact=brand.contact_name if brand else None,
            payment_terms_days=brand.default_payment_terms_days if brand else None,
            creator_headline=creator.headline if creator else None,
            creator_city=creator.city if creator else None,
            match=self._match(proposal),
        )

    def _match(self, proposal: Proposal) -> ProposalMatchOut | None:
        scores = self._matches.pair_scores(proposal.campaign_id, proposal.creator_profile_id)
        score = next((s for s in scores if s.id == proposal.match_score_id), None) or next(
            (s for s in scores if s.direction == "BRAND_TO_CREATOR"), None
        )
        if score is None:
            return None
        evidence = self._matches.evidence_for([score.id]).get(score.id, [])
        return ProposalMatchOut(
            rank=score.final_rank,
            ranked=sum(self._matches.score_counts(proposal.campaign_id, score.direction).values()),
            reciprocal=_float(score.reciprocal_score),
            brand_side=_float(score.brand_side_score),
            creator_side=_float(score.creator_side_score),
            evidence=[
                MatchEvidenceOut(kind=e.kind, label=e.label, value_text=e.value_text)
                for e in evidence[:4]
            ],
        )

    def _detail(self, proposal: Proposal, parties: Parties) -> ProposalDetailOut:
        collaboration = self._collaborations.for_proposal(proposal.id)
        summary = self._summary(
            proposal, parties.my_side, collaboration.id if collaboration else None
        )
        last_actor = self._last_actor(proposal)
        is_open = proposal.status in OPEN_STATUSES
        permissions = ProposalPermissionsOut(
            can_counter=is_open,
            can_accept=is_open and last_actor != parties.my_side,
            can_reject=is_open and last_actor != parties.my_side,
            can_withdraw=is_open and last_actor == parties.my_side,
            can_message=True,
        )
        versions = [
            VersionOut(
                version_no=v.version_no,
                amount=float(v.amount) if v.amount is not None else None,
                currency=v.currency,
                deliverables=list(v.deliverables or []),
                message=v.message,
                created_by_role=_status(v.created_by_role),
                created_at=v.created_at,
            )
            for v in self._proposals.list_versions(proposal.id)
        ]
        messages = [
            MessageOut(
                id=m.id,
                sender_side=self._sender_side(m.sender_user_id, parties),
                body=m.body,
                created_at=m.created_at,
            )
            for m in self._proposals.list_messages(proposal_id=proposal.id)
        ]
        return ProposalDetailOut(
            **summary.model_dump(),
            message=proposal.message,
            deliverables=list(proposal.deliverables or []),
            match_score_id=proposal.match_score_id,
            responded_at=proposal.responded_at,
            context=self.context(proposal),
            versions=versions,
            messages=messages,
            permissions=permissions,
        )

    @staticmethod
    def _sender_side(user_id: UUID, parties: Parties) -> str:
        if user_id == parties.brand.user_id:
            return BRAND
        if user_id == parties.creator.user_id:
            return CREATOR
        return "OTHER"


def _float(value) -> float | None:
    return float(value) if value is not None else None
