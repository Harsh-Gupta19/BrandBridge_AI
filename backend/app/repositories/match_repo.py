"""Repository for the matching tables: match_scores, match_evidence, eligibility_exclusions, and
the bulk fact loaders the pair engine reads (Matching v3.1 §8).

Every loader is one query (two for campaign_context) for all the ids it is given, never one per
creator or campaign. Facts the eligibility rules already load are not repeated here: campaign
requirements and competitor policies (CampaignRepository), preferences, active rates and
availability (CreatorRepository), follower counts and competitor posts (SocialRepository);
EligibilityService composes those.

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, func, insert, or_, select, true, update
from sqlalchemy.orm import Session

from app.core.content_types import (
    current_content_type,
    current_content_types,
    current_objective,
)
from app.models.brand_product import BrandProduct
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.collaboration import Collaboration
from app.models.creator_content_cluster import CreatorContentCluster
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.creator_representation import CreatorRepresentation
from app.models.eligibility_exclusion import EligibilityExclusion
from app.models.enums import CollaborationStatus, DataProvenance, InitiatedBy, ProposalStatus
from app.models.match_evidence import MatchEvidence
from app.models.match_run import MatchCampaignSummary, MatchRun
from app.models.match_score import MatchScore
from app.models.proposal import Proposal
from app.models.rate_card_bundle import RateCardBundle
from app.models.search_representation import CampaignRepresentation
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot

BRAND_TO_CREATOR = "BRAND_TO_CREATOR"  # Discover: one campaign -> creators
CREATOR_TO_BRAND = "CREATOR_TO_BRAND"  # Opportunities: one creator -> campaigns
DIRECTIONS = (BRAND_TO_CREATOR, CREATOR_TO_BRAND)
OUTCOMES = ("FAIL", "REVIEW")

# "Still syncing" (design §4 writes it as OK): the adapters store SUCCESS or PARTIAL after a sync
# that read the account, NEVER before the first one and ERROR when it failed.
SYNCING = ("SUCCESS", "PARTIAL")
# A signed deal: its exclusivity window can clash with a new campaign (R12) and it counts towards
# the creator's monthly workload (R13). A cancelled one does neither.
SIGNED = (
    CollaborationStatus.ACTIVE,
    CollaborationStatus.IN_PRODUCTION,
    CollaborationStatus.IN_REVIEW,
    CollaborationStatus.COMPLETED,
)
# A proposal still being negotiated (R12 REVIEW).
IN_NEGOTIATION = (
    ProposalStatus.SUBMITTED,
    ProposalStatus.REVIEWING,
    ProposalStatus.COUNTER_OFFER,
)

Pair = tuple[UUID, UUID]  # (campaign_id, creator_id)


@dataclass(frozen=True)
class ScorePage:
    """One page of a stored ranking. ``totals`` and ``total`` are over the full set for the
    campaign and direction, whatever the status filter and the page."""

    rows: list[MatchScore]
    totals: dict[str, int]
    total: int


@dataclass(frozen=True)
class CampaignContext:
    """A campaign with what the rules and features read next to it."""

    campaign: Campaign
    requirements: CampaignRequirement | None
    brand: BrandProfile
    product: BrandProduct | None  # the campaign's own product
    products: list[BrandProduct] = field(default_factory=list)  # the brand's active products

    @property
    def objective(self) -> str | None:
        """The campaign objective as scoring reads it (CONSIDERATION in older rows: AWARENESS)."""
        return current_objective(self.campaign.objective)

    @property
    def content_types(self) -> list[str]:
        """The required content types as current deliverables (older rows hold REEL, STORY, ...)."""
        stored = self.requirements.content_types if self.requirements else []
        return current_content_types(stored)

    @property
    def deliverables(self) -> list[dict[str, Any]]:
        """[{content_type, count}] with current content types; [] when no counts were confirmed."""
        stored = self.requirements.deliverables if self.requirements else []
        return [
            {"content_type": current_content_type(line["content_type"]), "count": line["count"]}
            for line in stored or []
        ]


@dataclass(frozen=True)
class AccountFact:
    """A creator's account with its newest snapshot (None: no snapshot yet). ``verified``: she
    connected it through OAuth and it is still syncing; it is a badge, not a matching rule."""

    account: SocialAccount
    snapshot: SocialMetricSnapshot | None
    verified: bool = True


@dataclass(frozen=True)
class DealFact:
    """A signed collaboration with the earlier campaign's exclusivity terms (R12, R13)."""

    collaboration: Collaboration
    campaign_category: str | None
    exclusivity_days: int | None
    exclusivity_scope: str | None
    brand_name: str | None = None


@dataclass(frozen=True)
class NegotiationFact:
    """A proposal in negotiation with its campaign's dates and exclusivity terms (R12 REVIEW)."""

    proposal: Proposal
    brand_id: UUID
    starts_on: date | None
    ends_on: date | None
    campaign_category: str | None
    exclusivity_days: int | None
    exclusivity_scope: str | None
    brand_name: str | None = None


def is_verified(account: SocialAccount, now: datetime) -> bool:
    """Connected through OAuth and still syncing: the last sync read it and the token is valid."""
    expires = account.token_expires_at
    if expires is not None and expires.tzinfo is None:
        expires = expires.replace(tzinfo=now.tzinfo)
    return bool(
        account.verified_by_oauth
        and account.sync_status in SYNCING
        and (expires is None or expires > now)
    )


def _status(value: Any) -> str:
    return str(getattr(value, "value", value))


def _row(obj: Any) -> dict[str, Any]:
    """A transient ORM object as an insert row. Unset columns are left out so the column's own
    default (or server default) applies."""
    return {
        attr.key: getattr(obj, attr.key)
        for attr in obj.__mapper__.column_attrs
        if getattr(obj, attr.key) is not None
    }


# ---- the compact evidence format (0020_match_storage_slim) ------------------------------------

# short keys: the list is stored once per row and repeated per item
EVIDENCE_KEYS = {"id": "i", "kind": "k", "label": "l", "value_text": "t", "value_numeric": "n",
                 "provenance": "p", "source_table": "st", "source_id": "s"}
FOUR_PLACES = Decimal("0.0001")


def _status_text(value: Any) -> str:
    return str(getattr(value, "value", value))


@dataclass(frozen=True)
class StoredEvidence:
    """One evidence item read back from match_scores.evidence; the same attributes as a
    match_evidence row, so the readers need no change."""

    id: UUID
    kind: str
    label: str
    value_text: str | None
    value_numeric: Decimal | None
    provenance: DataProvenance | None
    source_table: str | None
    source_id: UUID | None
    match_score_id: UUID | None = None


def evidence_json(items: Iterable[Any]) -> list[dict[str, Any]]:
    """match_evidence objects (already in read order) -> the compact list; empty values left out."""
    out = []
    for item in items:
        entry: dict[str, Any] = {}
        for attr, key in EVIDENCE_KEYS.items():
            value = getattr(item, attr, None)
            if value is None:
                continue
            if isinstance(value, UUID):
                value = str(value)
            elif isinstance(value, Decimal):
                value = float(value)
            elif attr == "provenance":
                value = _status_text(value)
            entry[key] = value
        out.append(entry)
    return out


def evidence_from_json(items: Sequence[Mapping[str, Any]] | None,
                       match_score_id: UUID | None = None) -> list[StoredEvidence]:
    out = []
    for entry in items or []:
        number = entry.get("n")
        source_id = entry.get("s")
        provenance = entry.get("p")
        out.append(StoredEvidence(
            id=UUID(entry["i"]), kind=entry.get("k", ""), label=entry.get("l", ""),
            value_text=entry.get("t"),
            value_numeric=None if number is None else Decimal(str(number)).quantize(FOUR_PLACES),
            provenance=DataProvenance(provenance) if provenance else None,
            source_table=entry.get("st"),
            source_id=UUID(source_id) if source_id else None,
            match_score_id=match_score_id))
    return out


class MatchRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    # ---- eligibility_exclusions ----------------------------------------------

    def replace_exclusions(self, campaign_id: UUID, rows: Sequence[EligibilityExclusion]) -> None:
        """A re-run replaces the campaign's decisions: delete every row, insert the new set."""
        self._db.execute(
            delete(EligibilityExclusion).where(EligibilityExclusion.campaign_id == campaign_id)
        )
        if rows:
            self._db.add_all(rows)
        self._db.flush()

    def list_exclusions(self, campaign_id: UUID) -> list[EligibilityExclusion]:
        stmt = (
            select(EligibilityExclusion)
            .where(EligibilityExclusion.campaign_id == campaign_id)
            .order_by(EligibilityExclusion.rule_code, EligibilityExclusion.created_at)
        )
        return list(self._db.execute(stmt).scalars())

    def exclusion_counts(self, campaign_id: UUID) -> dict[str, int]:
        """Rows per rule_code, the numbers the "who was filtered out" screen shows."""
        stmt = (
            select(EligibilityExclusion.rule_code, func.count())
            .where(EligibilityExclusion.campaign_id == campaign_id)
            .group_by(EligibilityExclusion.rule_code)
        )
        return {code: int(count) for code, count in self._db.execute(stmt)}

    def exclusion_counts_by_outcome(self, campaign_id: UUID) -> dict[str, dict[str, int]]:
        """rule_code -> {"FAIL": n, "REVIEW": n} for the campaign's current set (E03). Rows written
        before 0018 have no outcome and are not counted."""
        stmt = (
            select(EligibilityExclusion.rule_code, EligibilityExclusion.outcome, func.count())
            .where(
                EligibilityExclusion.campaign_id == campaign_id,
                EligibilityExclusion.outcome.is_not(None),
            )
            .group_by(EligibilityExclusion.rule_code, EligibilityExclusion.outcome)
        )
        counts: dict[str, dict[str, int]] = {}
        for code, outcome, count in self._db.execute(stmt):
            counts.setdefault(code, {})[outcome] = int(count)
        return counts

    # ---- match_scores + match_evidence -----------------------------------------

    def replace_scores(
        self,
        *,
        direction: str,
        scores: Sequence[MatchScore],
        evidence: Mapping[Pair, Sequence[MatchEvidence]] | None = None,
        exclusions: Sequence[EligibilityExclusion] = (),
        campaign_id: UUID | None = None,
        creator_id: UUID | None = None,
        exclusion_campaign_ids: Sequence[UUID] | None = None,
        replace_exclusions: bool = True,
    ) -> dict[str, int]:
        """Replace the stored set of one campaign (Discover) or one creator (Opportunities) for a
        direction: delete, then bulk insert scores, their evidence and the exclusion rows.

        Runs inside the caller's transaction in a savepoint, so a failure leaves the previous set
        in place and the caller's other work untouched. Never commits.

        - ``evidence`` is keyed by (campaign_id, creator_id) of its score.
        - Every exclusion row carries ``outcome`` FAIL or REVIEW.
        - Campaign scope replaces every exclusion row of the campaign. Creator scope replaces the
          creator's rows only for the campaigns in this set (``exclusion_campaign_ids``: every
          campaign that was evaluated, else the campaigns of the scores and rows given), so
          another campaign's own run keeps its rows.
        """
        if (campaign_id is None) == (creator_id is None):
            raise ValueError("Give exactly one of campaign_id and creator_id.")
        if direction not in DIRECTIONS:
            raise ValueError(f"Unknown direction {direction!r}.")
        evidence = evidence or {}
        scope_field = "campaign_id" if campaign_id is not None else "creator_id"
        scope_id = campaign_id if campaign_id is not None else creator_id

        score_rows: list[dict[str, Any]] = []
        ids: dict[Pair, UUID] = {}
        for score in scores:
            if getattr(score, scope_field) != scope_id or score.direction != direction:
                raise ValueError("A score is outside the set being replaced.")
            pair = (score.campaign_id, score.creator_id)
            if pair in ids:
                raise ValueError("Two scores for the same pair.")
            row = _row(score)
            ids[pair] = row.setdefault("id", uuid4())
            score_rows.append(row)
        evidence_rows = []
        for pair, items in evidence.items():
            if pair not in ids:
                raise ValueError("Evidence for a pair that has no score.")
            for item in items:
                evidence_rows.append({**_row(item), "match_score_id": ids[pair]})
        exclusion_rows = []
        for item in exclusions:
            if getattr(item, scope_field) != scope_id:
                raise ValueError("An exclusion is outside the set being replaced.")
            if item.outcome not in OUTCOMES:
                raise ValueError("An exclusion row needs outcome FAIL or REVIEW.")
            exclusion_rows.append(_row(item))

        in_scope = (
            getattr(MatchScore, scope_field) == scope_id,
            MatchScore.direction == direction,
        )
        old_exclusions = delete(EligibilityExclusion).where(
            getattr(EligibilityExclusion, scope_field) == scope_id
        )
        if creator_id is not None:
            covered = set(exclusion_campaign_ids or ()) | {pair[0] for pair in ids} | {
                row["campaign_id"] for row in exclusion_rows}
            old_exclusions = old_exclusions.where(EligibilityExclusion.campaign_id.in_(covered))

        with self._db.begin_nested():
            # match_evidence goes first: the database cascades it, SQLite in the unit tests may not.
            self._db.execute(
                delete(MatchEvidence).where(
                    MatchEvidence.match_score_id.in_(select(MatchScore.id).where(*in_scope))
                )
            )
            # proposals.match_score_id ("which ranking this came from", nullable) has no ON DELETE:
            # a proposal keeps its row and loses the link to a ranking that is being replaced,
            # instead of blocking the regeneration (the effect of ON DELETE SET NULL, no migration).
            self._db.execute(
                update(Proposal)
                .where(Proposal.match_score_id.in_(select(MatchScore.id).where(*in_scope)))
                .values(match_score_id=None)
            )
            self._db.execute(delete(MatchScore).where(*in_scope))
            if replace_exclusions:  # False: the other direction of the same run writes them
                self._db.execute(old_exclusions)
            self._insert(MatchScore, score_rows)
            self._insert(MatchEvidence, evidence_rows)
            self._insert(EligibilityExclusion, exclusion_rows)
        self._db.expire_all()  # rows loaded before the swap are stale
        return {
            "scores": len(score_rows),
            "evidence": len(evidence_rows),
            "exclusions": len(exclusion_rows),
        }

    def opportunity_rows(self, campaign_ids: Sequence[UUID]) -> list[tuple]:
        """(id, creator_id, campaign_id, reciprocal_score, components) of the CREATOR_TO_BRAND
        rows on these campaigns: what ordering a creator's Opportunities needs."""
        if not campaign_ids:
            return []
        stmt = select(MatchScore.id, MatchScore.creator_id, MatchScore.campaign_id,
                      MatchScore.reciprocal_score, MatchScore.components).where(
            MatchScore.direction == CREATOR_TO_BRAND,
            MatchScore.campaign_id.in_(list(campaign_ids)))
        return [tuple(row) for row in self._db.execute(stmt).all()]

    def set_final_ranks(self, ranks: Mapping[UUID, int]) -> int:
        """final_rank by score id (one executemany)."""
        if not ranks:
            return 0
        self._db.execute(update(MatchScore),  # ORM bulk update by primary key
                         [{"id": i, "final_rank": r} for i, r in ranks.items()])
        return len(ranks)

    def _insert(self, model: Any, rows: list[dict[str, Any]]) -> None:
        if rows:
            self._db.execute(insert(model), rows)

    def page_scores(
        self,
        campaign_id: UUID,
        direction: str,
        status: str | None = None,
        *,
        limit: int = 20,
        offset: int = 0,
    ) -> ScorePage:
        """One page of a campaign's stored ranking in rank order, plus the totals by eligibility
        status over the full set (not the page, not the filter)."""
        scope = (MatchScore.campaign_id == campaign_id, MatchScore.direction == direction)
        totals = {
            _status(value): int(count)
            for value, count in self._db.execute(
                select(MatchScore.eligibility_status, func.count())
                .where(*scope)
                .group_by(MatchScore.eligibility_status)
            )
        }
        stmt = select(MatchScore).where(*scope)
        if status is not None:
            stmt = stmt.where(MatchScore.eligibility_status == status)
        stmt = stmt.order_by(
            MatchScore.final_rank.is_(None),
            MatchScore.final_rank,
            MatchScore.reciprocal_score.desc(),
            MatchScore.creator_id,
        )
        rows = list(self._db.execute(stmt.limit(limit).offset(offset)).scalars())
        return ScorePage(rows=rows, totals=totals, total=sum(totals.values()))

    def get_pair(
        self, campaign_id: UUID, creator_id: UUID, direction: str
    ) -> tuple[MatchScore, list[MatchEvidence]] | None:
        """The stored score of one pair with its evidence rows (newest if versions differ)."""
        score = self._db.execute(
            select(MatchScore)
            .where(
                MatchScore.campaign_id == campaign_id,
                MatchScore.creator_id == creator_id,
                MatchScore.direction == direction,
            )
            .order_by(MatchScore.computed_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if score is None:
            return None
        return score, self.evidence_for([score.id], rows=[score]).get(score.id, [])

    def scores_for(self, *, direction: str, campaign_id: UUID | None = None,
                   creator_id: UUID | None = None,
                   creator_ids: Sequence[UUID] | None = None,
                   campaign_ids: Sequence[UUID] | None = None) -> list[MatchScore]:
        """Stored rows of one scope and direction, in rank order."""
        stmt = select(MatchScore).where(MatchScore.direction == direction)
        if campaign_id is not None:
            stmt = stmt.where(MatchScore.campaign_id == campaign_id)
        if creator_id is not None:
            stmt = stmt.where(MatchScore.creator_id == creator_id)
        if creator_ids is not None:
            stmt = stmt.where(MatchScore.creator_id.in_(list(creator_ids)))
        if campaign_ids is not None:
            stmt = stmt.where(MatchScore.campaign_id.in_(list(campaign_ids)))
        stmt = stmt.order_by(MatchScore.final_rank.is_(None), MatchScore.final_rank,
                             MatchScore.campaign_id, MatchScore.creator_id)
        return list(self._db.execute(stmt).scalars())

    def creators_on_platform(self, creator_ids: Sequence[UUID], platform: str) -> set[UUID]:
        """The creators among these who have an account on the platform."""
        if not creator_ids:
            return set()
        stmt = select(SocialAccount.profile_id).where(
            SocialAccount.profile_kind == InitiatedBy.CREATOR,
            SocialAccount.profile_id.in_(list(creator_ids)),
            SocialAccount.platform == platform.upper())
        return set(self._db.execute(stmt).scalars())

    def evidence_for(self, score_ids: Sequence[UUID], *,
                     rows: Sequence[MatchScore] | None = None) -> dict[UUID, list[Any]]:
        """match_score_id -> its evidence, in (kind, label, id) order. Rows written since 0020
        carry it in match_scores.evidence (``rows`` may pass them, else one query); older rows
        read their match_evidence rows (one query)."""
        found: dict[UUID, list[Any]] = {}
        if not score_ids:
            return found
        ids = list(score_ids)
        compact = ({r.id: r.evidence for r in rows if r.id in set(ids)} if rows is not None
                   else dict(self._db.execute(select(MatchScore.id, MatchScore.evidence)
                                              .where(MatchScore.id.in_(ids))).all()))
        legacy = [i for i in ids if compact.get(i) is None]
        for score_id, items in compact.items():
            if items is not None:
                found[score_id] = evidence_from_json(items, score_id)
        if legacy:
            stmt = (select(MatchEvidence).where(MatchEvidence.match_score_id.in_(legacy))
                    .order_by(MatchEvidence.kind, MatchEvidence.label, MatchEvidence.id))
            for row in self._db.execute(stmt).scalars():
                found.setdefault(row.match_score_id, []).append(row)
        return found

    # ---- 0020: runs, campaign summaries, creator tops -------------------------------------

    def put_run(self, run_id: UUID, versions: Mapping[str, Any]) -> None:
        """The run's versions, once (a second write of the same run keeps the first)."""
        if self._db.get(MatchRun, run_id) is None:
            self._db.add(MatchRun(run_id=run_id, versions=dict(versions)))
            self._db.flush()

    def runs_for(self, run_ids: Sequence[UUID | None]) -> dict[UUID, dict[str, Any]]:
        ids = [i for i in dict.fromkeys(run_ids) if i is not None]
        if not ids:
            return {}
        return dict(self._db.execute(select(MatchRun.run_id, MatchRun.versions)
                                     .where(MatchRun.run_id.in_(ids))).all())

    def replace_summary(self, summary: MatchCampaignSummary) -> None:
        self._db.execute(delete(MatchCampaignSummary)
                         .where(MatchCampaignSummary.campaign_id == summary.campaign_id))
        self._db.add(summary)
        self._db.flush()

    def summary_for(self, campaign_id: UUID) -> MatchCampaignSummary | None:
        return self._db.get(MatchCampaignSummary, campaign_id)

    def delete_summary(self, campaign_id: UUID) -> None:
        self._db.execute(delete(MatchCampaignSummary)
                         .where(MatchCampaignSummary.campaign_id == campaign_id))

    def db_order(self, keys: Sequence[tuple[int, str, str, str]]) -> list[int]:
        """Positions of ``keys`` (group, a, b, uuid) sorted as the database sorts them: text
        under its collation, the last field as a UUID. So stored lists keep the order the old
        ``ORDER BY kind, label, id`` reads returned. SQLite (unit tests): Python order."""
        if not keys:
            return []
        if self._db.get_bind().dialect.name != "postgresql":
            return sorted(range(len(keys)), key=lambda i: (keys[i][0], keys[i][1], keys[i][2],
                                                           UUID(keys[i][3])))
        from sqlalchemy import text

        rows = self._db.execute(text(
            "SELECT o FROM unnest(CAST(:g AS int[]), CAST(:a AS text[]), CAST(:b AS text[]), "
            "CAST(:c AS uuid[]), CAST(:o AS int[])) AS t(g, a, b, c, o) ORDER BY g, a, b, c"),
            {"g": [k[0] for k in keys], "a": [k[1] for k in keys], "b": [k[2] for k in keys],
             "c": [k[3] for k in keys], "o": list(range(len(keys)))}).scalars()
        return list(rows)

    def creator_rows_elsewhere(self, creator_ids: Sequence[UUID],
                               campaign_ids: Sequence[UUID]) -> list[MatchScore]:
        """Stored CREATOR_TO_BRAND rows of these creators on campaigns outside ``campaign_ids``
        (they compete for a creator's top places when only some campaigns were regenerated)."""
        if not creator_ids:
            return []
        stmt = select(MatchScore).where(MatchScore.direction == CREATOR_TO_BRAND,
                                        MatchScore.creator_id.in_(list(creator_ids)))
        if campaign_ids:
            stmt = stmt.where(MatchScore.campaign_id.not_in(list(campaign_ids)))
        return list(self._db.execute(stmt).scalars())

    def creator_rows_outside(self, campaign_ids: set[UUID]) -> list[tuple[UUID, UUID]]:
        """(row id, creator id) of every CREATOR_TO_BRAND row on a campaign NOT in
        ``campaign_ids`` (A1: rows on campaigns that are no longer live)."""
        stmt = select(MatchScore.id, MatchScore.creator_id).where(
            MatchScore.direction == CREATOR_TO_BRAND)
        if campaign_ids:
            stmt = stmt.where(MatchScore.campaign_id.not_in(list(campaign_ids)))
        return [(r[0], r[1]) for r in self._db.execute(stmt).all()]

    def replace_creator_tops(self, *, campaign_ids: Sequence[UUID], drop_ids: Sequence[UUID],
                             scores: Sequence[MatchScore], ranks: Mapping[UUID, int]) -> int:
        """In one savepoint: delete every CREATOR_TO_BRAND row on ``campaign_ids`` and the rows
        ``drop_ids`` (pushed out of a creator's top places), insert ``scores``, and set the kept
        rows' ``ranks``. Never commits."""
        rows = []
        for score in scores:
            if score.direction != CREATOR_TO_BRAND or score.campaign_id not in set(campaign_ids):
                raise ValueError("A creator top is outside the campaigns being replaced.")
            rows.append(_row(score))
        doomed = or_(
            (MatchScore.direction == CREATOR_TO_BRAND)
            & MatchScore.campaign_id.in_(list(campaign_ids) or [uuid4()]),
            MatchScore.id.in_(list(drop_ids) or [uuid4()]))
        with self._db.begin_nested():
            self._db.execute(delete(MatchEvidence).where(
                MatchEvidence.match_score_id.in_(select(MatchScore.id).where(doomed))))
            self._db.execute(update(Proposal).where(
                Proposal.match_score_id.in_(select(MatchScore.id).where(doomed)))
                .values(match_score_id=None))
            self._db.execute(delete(MatchScore).where(doomed))
            self._insert(MatchScore, rows)
            if ranks:
                self.set_final_ranks(ranks)
        self._db.expire_all()
        return len(rows)

    def purge_ended_campaigns(self, cutoff: date, *, dry_run: bool = False) -> dict[str, int]:
        """Delete the stored rows (scores, their evidence, the summary) of campaigns that ended
        before ``cutoff`` (MATCHING_KEEP_ENDED_DAYS). Proposals keep existing: they only lose
        the link to the score. Never commits."""
        ended = select(Campaign.id).where(Campaign.ends_on.is_not(None), Campaign.ends_on < cutoff)
        scores = select(MatchScore.id).where(MatchScore.campaign_id.in_(ended))
        counts = {"scores": self._db.scalar(select(func.count()).select_from(MatchScore).where(
                      MatchScore.campaign_id.in_(ended))) or 0,
                  "summaries": self._db.scalar(select(func.count()).select_from(
                      MatchCampaignSummary).where(MatchCampaignSummary.campaign_id.in_(ended))) or 0}
        if dry_run or not (counts["scores"] or counts["summaries"]):
            return counts
        with self._db.begin_nested():
            self._db.execute(delete(MatchEvidence).where(MatchEvidence.match_score_id.in_(scores)))
            self._db.execute(update(Proposal).where(Proposal.match_score_id.in_(scores))
                             .values(match_score_id=None))
            self._db.execute(delete(MatchScore).where(MatchScore.campaign_id.in_(ended)))
            self._db.execute(delete(MatchCampaignSummary).where(
                MatchCampaignSummary.campaign_id.in_(ended)))
        self._db.expire_all()
        return counts

    def exclusions_for(self, *, campaign_id: UUID | None = None,
                       creator_id: UUID | None = None,
                       campaign_ids: Sequence[UUID] | None = None,
                       creator_ids: Sequence[UUID] | None = None,
                       rule: str | None = None, outcome: str | None = None,
                       limit: int | None = None, offset: int = 0,
                       ) -> tuple[list[EligibilityExclusion], int]:
        """Exclusion rows with ``outcome`` (rows from before 0018 are left out) and the total of
        the filtered set (before paging)."""
        conditions = [EligibilityExclusion.outcome.is_not(None)]
        if campaign_id is not None:
            conditions.append(EligibilityExclusion.campaign_id == campaign_id)
        if creator_id is not None:
            conditions.append(EligibilityExclusion.creator_id == creator_id)
        if campaign_ids is not None:
            conditions.append(EligibilityExclusion.campaign_id.in_(list(campaign_ids)))
        if creator_ids is not None:
            conditions.append(EligibilityExclusion.creator_id.in_(list(creator_ids)))
        if rule:
            conditions.append(EligibilityExclusion.rule_code == rule)
        if outcome:
            conditions.append(EligibilityExclusion.outcome == outcome)
        total = self._db.scalar(select(func.count()).select_from(EligibilityExclusion)
                                .where(*conditions)) or 0
        stmt = (select(EligibilityExclusion).where(*conditions)
                .order_by(EligibilityExclusion.rule_code, EligibilityExclusion.outcome,
                          EligibilityExclusion.creator_id, EligibilityExclusion.campaign_id))
        if limit is not None:
            stmt = stmt.limit(limit).offset(offset)
        return list(self._db.execute(stmt).scalars()), int(total)

    def latest_changes(self, *, creator_ids: Sequence[UUID] | None = None,
                       campaign_ids: Sequence[UUID] | None = None) -> dict[str, datetime | None]:
        """The newest change of each input a stored set depends on (design §8, staleness):
        requirements, creator profiles, preferences, rates and representations. ``None`` for a
        side means every discoverable creator / no campaign filter."""
        from app.models.creator_preference import CreatorPreference
        from app.models.rate_card_item import RateCardItem

        def newest(column, *where) -> datetime | None:
            return self._db.scalar(select(func.max(column)).where(*where))

        creators = ([CreatorProfile.id.in_(list(creator_ids))] if creator_ids is not None
                    else [CreatorProfile.is_discoverable == true()])
        mine = (lambda col: [col.in_(list(creator_ids))]) if creator_ids is not None else (
            lambda col: [col.in_(select(CreatorProfile.id).where(*creators))])
        out = {
            "creator_profile": newest(CreatorProfile.updated_at, *creators),
            "creator_preferences": newest(CreatorPreference.updated_at,
                                          *mine(CreatorPreference.creator_id)),
            "rates": newest(RateCardItem.created_at, *mine(RateCardItem.creator_id)),
            "creator_representation": newest(
                CreatorRepresentation.created_at, CreatorRepresentation.is_current == true(),
                *mine(CreatorRepresentation.creator_id)),
        }
        if campaign_ids is not None:
            out["requirements"] = newest(CampaignRequirement.confirmed_at,
                                         CampaignRequirement.campaign_id.in_(list(campaign_ids)))
            out["campaign_representation"] = newest(
                CampaignRepresentation.created_at, CampaignRepresentation.is_current == true(),
                CampaignRepresentation.campaign_id.in_(list(campaign_ids)))
        return out

    # ---- bulk fact loaders (a constant number of queries, whatever the number of ids) ----

    def campaign_context(self, campaign_ids: Sequence[UUID]) -> dict[UUID, CampaignContext]:
        """campaign -> its requirements, brand, own product and the brand's active products
        (two queries: the campaigns with requirements and brand, then the products)."""
        if not campaign_ids:
            return {}
        rows = self._db.execute(
            select(Campaign, CampaignRequirement, BrandProfile)
            .join(BrandProfile, BrandProfile.id == Campaign.brand_profile_id)
            .outerjoin(CampaignRequirement, CampaignRequirement.campaign_id == Campaign.id)
            .where(Campaign.id.in_(campaign_ids))
        ).all()
        brand_ids = {brand.id for _, _, brand in rows}
        wanted = {campaign.product_id for campaign, _, _ in rows if campaign.product_id}
        products: dict[UUID, list[BrandProduct]] = {}
        by_id: dict[UUID, BrandProduct] = {}
        stmt = (
            select(BrandProduct)
            .where(
                BrandProduct.brand_id.in_(brand_ids),
                or_(BrandProduct.retired_at.is_(None), BrandProduct.id.in_(wanted)),
            )
            .order_by(BrandProduct.created_at, BrandProduct.id)
        )
        for product in self._db.execute(stmt).scalars():
            by_id[product.id] = product
            if product.retired_at is None:
                products.setdefault(product.brand_id, []).append(product)
        return {
            campaign.id: CampaignContext(
                campaign=campaign,
                requirements=requirements,
                brand=brand,
                product=by_id.get(campaign.product_id) if campaign.product_id else None,
                products=products.get(brand.id, []),
            )
            for campaign, requirements, brand in rows
        }

    def creators(self, creator_ids: Sequence[UUID]) -> dict[UUID, CreatorProfile]:
        """Profiles by id; ``content_analysis`` (with its 'output01' summary) comes with the row."""
        if not creator_ids:
            return {}
        stmt = select(CreatorProfile).where(CreatorProfile.id.in_(creator_ids))
        return {row.id: row for row in self._db.execute(stmt).scalars()}

    def active_bundles_for(self, creator_ids: Sequence[UUID]) -> dict[UUID, list[RateCardBundle]]:
        bundles: dict[UUID, list[RateCardBundle]] = {}
        if not creator_ids:
            return bundles
        stmt = (
            select(RateCardBundle)
            .where(RateCardBundle.creator_id.in_(creator_ids), RateCardBundle.active == true())
            .order_by(RateCardBundle.creator_id, RateCardBundle.price_inr, RateCardBundle.id)
        )
        for row in self._db.execute(stmt).scalars():
            bundles.setdefault(row.creator_id, []).append(row)
        return bundles

    def verified_accounts_for(
        self, creator_ids: Sequence[UUID], *, now: datetime
    ) -> dict[UUID, list[AccountFact]]:
        """Each creator's verified accounts with their newest snapshot, in one query.

        Verified (design §4): a creator account connected through OAuth that is still syncing:
        the last sync read it (SYNCING) and the token has not expired at ``now``.
        """
        return self.accounts_for(creator_ids, now=now, verified_only=True)

    def accounts_for(
        self, creator_ids: Sequence[UUID], *, now: datetime, verified_only: bool = False
    ) -> dict[UUID, list[AccountFact]]:
        """Each creator's accounts (OAuth or public data) with their newest snapshot and whether
        the account is verified at ``now``, in one query."""
        accounts: dict[UUID, list[AccountFact]] = {}
        if not creator_ids:
            return accounts
        newest = (
            select(
                SocialMetricSnapshot.social_account_id,
                func.max(SocialMetricSnapshot.captured_at).label("captured_at"),
            )
            .group_by(SocialMetricSnapshot.social_account_id)
            .subquery()
        )
        stmt = (
            select(SocialAccount, SocialMetricSnapshot)
            .outerjoin(newest, newest.c.social_account_id == SocialAccount.id)
            .outerjoin(
                SocialMetricSnapshot,
                (SocialMetricSnapshot.social_account_id == SocialAccount.id)
                & (SocialMetricSnapshot.captured_at == newest.c.captured_at),
            )
            .where(
                SocialAccount.profile_kind == InitiatedBy.CREATOR,
                SocialAccount.profile_id.in_(creator_ids),
            )
            .order_by(SocialAccount.profile_id, SocialAccount.platform, SocialAccount.id)
        )
        seen: set[UUID] = set()
        for account, snapshot in self._db.execute(stmt).all():
            if account.id in seen:  # two snapshots at the same instant
                continue
            seen.add(account.id)
            verified = is_verified(account, now)
            if verified or not verified_only:
                accounts.setdefault(account.profile_id, []).append(
                    AccountFact(account, snapshot, verified)
                )
        return accounts

    def competitor_posts(
        self, creator_ids: Sequence[UUID], *, since: datetime, handles: Sequence[str] = ()
    ) -> dict[UUID, list[CreatorContentItem]]:
        """Posts published on or after ``since`` that name a brand: a resolved brand_entity, or
        one of the competitors' @handles in the caption (R9). One query."""
        posts: dict[UUID, list[CreatorContentItem]] = {}
        if not creator_ids:
            return posts
        names = [CreatorContentItem.brand_entity.is_not(None)]
        for handle in sorted({h.strip().lstrip("@").lower() for h in handles if h and h.strip()}):
            names.append(func.lower(CreatorContentItem.caption).contains(f"@{handle}"))
        stmt = select(CreatorContentItem).where(
            CreatorContentItem.creator_id.in_(creator_ids),
            CreatorContentItem.published_at >= since,
            or_(*names),
        )
        for item in self._db.execute(stmt).scalars():
            posts.setdefault(item.creator_id, []).append(item)
        return posts

    def signed_deals_for(
        self, creator_ids: Sequence[UUID], *, since: date
    ) -> dict[UUID, list[DealFact]]:
        """Signed collaborations that are open-ended or end on or after ``since``, with the earlier
        campaign's exclusivity terms (R12) and their dates (R13 workload). ``since`` is the
        earliest date a past deal can still matter: the window start minus the longest
        exclusivity (365 days)."""
        deals: dict[UUID, list[DealFact]] = {}
        if not creator_ids:
            return deals
        stmt = (
            select(
                Collaboration,
                CampaignRequirement.category,
                CampaignRequirement.exclusivity_days,
                CampaignRequirement.exclusivity_scope,
                BrandProfile.brand_name,
            )
            .outerjoin(
                CampaignRequirement, CampaignRequirement.campaign_id == Collaboration.campaign_id
            )
            .outerjoin(BrandProfile, BrandProfile.id == Collaboration.brand_id)
            .where(
                Collaboration.creator_id.in_(creator_ids),
                Collaboration.status.in_(SIGNED),
                or_(Collaboration.ends_on.is_(None), Collaboration.ends_on >= since),
            )
            .order_by(Collaboration.creator_id, Collaboration.starts_on, Collaboration.id)
        )
        for collaboration, category, days, scope, brand in self._db.execute(stmt).all():
            deals.setdefault(collaboration.creator_id, []).append(
                DealFact(collaboration, category, days, scope, brand)
            )
        return deals

    def negotiations_for(self, creator_ids: Sequence[UUID]) -> dict[UUID, list[NegotiationFact]]:
        """Proposals still in negotiation, with their campaign's dates and exclusivity terms."""
        open_proposals: dict[UUID, list[NegotiationFact]] = {}
        if not creator_ids:
            return open_proposals
        stmt = (
            select(
                Proposal,
                Campaign.brand_profile_id,
                Campaign.starts_on,
                Campaign.ends_on,
                CampaignRequirement.category,
                CampaignRequirement.exclusivity_days,
                CampaignRequirement.exclusivity_scope,
                BrandProfile.brand_name,
            )
            .join(Campaign, Campaign.id == Proposal.campaign_id)
            .outerjoin(CampaignRequirement, CampaignRequirement.campaign_id == Campaign.id)
            .outerjoin(BrandProfile, BrandProfile.id == Campaign.brand_profile_id)
            .where(
                Proposal.creator_profile_id.in_(creator_ids),
                Proposal.status.in_(IN_NEGOTIATION),
            )
            .order_by(Proposal.creator_profile_id, Proposal.id)
        )
        for proposal, brand_id, starts, ends, category, days, scope, brand in self._db.execute(
            stmt
        ).all():
            open_proposals.setdefault(proposal.creator_profile_id, []).append(
                NegotiationFact(proposal, brand_id, starts, ends, category, days, scope, brand)
            )
        return open_proposals

    def creator_representations(
        self, creator_ids: Sequence[UUID], *, role: str = "passage"
    ) -> dict[UUID, CreatorRepresentation]:
        """Each creator's current vector for the role (the search index writes 'passage')."""
        if not creator_ids:
            return {}
        stmt = select(CreatorRepresentation).where(
            CreatorRepresentation.creator_id.in_(creator_ids),
            CreatorRepresentation.is_current == true(),
            CreatorRepresentation.embedding_role == role,
        )
        return {row.creator_id: row for row in self._db.execute(stmt).scalars()}

    def campaign_representations(
        self, campaign_ids: Sequence[UUID], *, role: str = "passage"
    ) -> dict[UUID, CampaignRepresentation]:
        if not campaign_ids:
            return {}
        stmt = select(CampaignRepresentation).where(
            CampaignRepresentation.campaign_id.in_(campaign_ids),
            CampaignRepresentation.is_current == true(),
            CampaignRepresentation.embedding_role == role,
        )
        return {row.campaign_id: row for row in self._db.execute(stmt).scalars()}

    def current_clusters_for(
        self, creator_ids: Sequence[UUID]
    ) -> dict[UUID, list[CreatorContentCluster]]:
        """Each creator's current content areas, largest share first."""
        clusters: dict[UUID, list[CreatorContentCluster]] = {}
        if not creator_ids:
            return clusters
        stmt = (
            select(CreatorContentCluster)
            .where(
                CreatorContentCluster.creator_id.in_(creator_ids),
                CreatorContentCluster.is_current == true(),
            )
            .order_by(
                CreatorContentCluster.creator_id,
                CreatorContentCluster.share.desc(),
                CreatorContentCluster.id,
            )
        )
        for row in self._db.execute(stmt).scalars():
            clusters.setdefault(row.creator_id, []).append(row)
        return clusters

    def recent_posts(self, creator_id: UUID, limit: int = 5) -> list:
        """The creator's newest stored posts (E04 "Recent work")."""
        from app.models.creator_content_item import CreatorContentItem

        stmt = (select(CreatorContentItem).where(CreatorContentItem.creator_id == creator_id)
                .order_by(CreatorContentItem.published_at.desc().nulls_last()).limit(limit))
        return list(self._db.execute(stmt).scalars())
