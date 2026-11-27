"""SQL for the deal-model remap (scripts/deal_models.py): creators whose preferred_models hold the
legacy BARTER_PLUS_FEE, their posts and reach, and campaign_requirements.collaboration_model.
PostgreSQL (JSONB containment). Repositories never commit.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.ml.deal_models import LEGACY
from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_preference import CreatorPreference
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot


def _f(x: Any) -> float | None:
    return float(x) if x is not None else None


class DealModelRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    # ---- creators -------------------------------------------------------------------------
    def legacy_creators(self) -> dict[str, list[str]]:
        """creator_id -> preferred_models, for preferences that contain BARTER_PLUS_FEE."""
        rows = self.db.execute(
            select(CreatorPreference.creator_id, CreatorPreference.preferred_models).where(
                CreatorPreference.preferred_models.contains([LEGACY])
            )
        )
        return {str(c): list(m or []) for c, m in rows}

    def posts(
        self, creator_ids: Iterable[str]
    ) -> Iterator[tuple[str, str | None, bool, str | None]]:
        """(creator_id, caption, sponsored, brand_entity) for every post of these creators."""
        ids = [UUID(c) for c in creator_ids]
        for start in range(0, len(ids), 500):
            stmt = select(
                CreatorContentItem.creator_id,
                CreatorContentItem.caption,
                CreatorContentItem.organic_or_sponsored,
                CreatorContentItem.brand_entity,
            ).where(CreatorContentItem.creator_id.in_(ids[start : start + 500]))
            for cid, caption, kind, brand in self.db.execute(
                stmt.execution_options(yield_per=2000)
            ):
                yield str(cid), caption, (kind or "").upper() == "SPONSORED", brand

    def reach(self, creator_ids: Iterable[str]) -> dict[str, int]:
        """max(followers) over each creator's accounts, from the latest snapshot per account."""
        ids = [UUID(c) for c in creator_ids]
        last = (
            select(
                SocialMetricSnapshot.social_account_id.label("acc"),
                func.max(SocialMetricSnapshot.captured_at).label("at"),
            )
            .group_by(SocialMetricSnapshot.social_account_id)
            .subquery()
        )
        latest = (
            select(SocialMetricSnapshot.social_account_id, SocialMetricSnapshot.followers)
            .join(
                last,
                (last.c.acc == SocialMetricSnapshot.social_account_id)
                & (last.c.at == SocialMetricSnapshot.captured_at),
            )
            .subquery()
        )
        out: dict[str, int] = {}
        for start in range(0, len(ids), 500):
            rows = self.db.execute(
                select(SocialAccount.profile_id, func.max(latest.c.followers))
                .join(latest, latest.c.social_account_id == SocialAccount.id)
                .where(
                    SocialAccount.profile_kind == "CREATOR",
                    SocialAccount.profile_id.in_(ids[start : start + 500]),
                )
                .group_by(SocialAccount.profile_id)
            )
            out.update({str(p): int(f or 0) for p, f in rows})
        return out

    def creator_models(self, creator_ids: Iterable[str]) -> dict[str, list[str]]:
        ids = [UUID(c) for c in creator_ids]
        out: dict[str, list[str]] = {}
        for start in range(0, len(ids), 500):
            out.update(
                {
                    str(c): list(m or [])
                    for c, m in self.db.execute(
                        select(
                            CreatorPreference.creator_id, CreatorPreference.preferred_models
                        ).where(CreatorPreference.creator_id.in_(ids[start : start + 500]))
                    )
                }
            )
        return out

    def set_creator_models(self, creator_id: str, models: list[str]) -> int:
        return (
            self.db.execute(
                update(CreatorPreference)
                .where(CreatorPreference.creator_id == UUID(creator_id))
                .values(preferred_models=models)
                .execution_options(synchronize_session=False)
            ).rowcount
            or 0
        )

    def preferred_model_counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for (models,) in self.db.execute(select(CreatorPreference.preferred_models)):
            for m in models or []:
                out[m] = out.get(m, 0) + 1
        return dict(sorted(out.items()))

    # ---- campaigns ------------------------------------------------------------------------
    def campaigns(self) -> list[dict[str, Any]]:
        """Campaigns that have a requirements row (collaboration_model lives there)."""
        rows = self.db.execute(
            select(
                Campaign.id,
                Campaign.raw_brief,
                Campaign.brief,
                Campaign.budget_min,
                Campaign.budget_max,
                CampaignRequirement.max_rate_inr,
                CampaignRequirement.collaboration_model,
            )
            .join(CampaignRequirement, CampaignRequirement.campaign_id == Campaign.id)
            .order_by(Campaign.id)
        )
        return [
            {
                "campaign_id": str(cid),
                "brief": raw or brief,
                "budget_min": _f(bmin),
                "budget_max": _f(bmax),
                "max_rate_inr": _f(rate),
                "collaboration_model": model,
            }
            for cid, raw, brief, bmin, bmax, rate, model in rows
        ]

    def campaigns_without_requirements(self) -> int:
        return int(
            self.db.scalar(
                select(func.count())
                .select_from(Campaign)
                .outerjoin(CampaignRequirement, CampaignRequirement.campaign_id == Campaign.id)
                .where(CampaignRequirement.campaign_id.is_(None))
            )
            or 0
        )

    def campaign_models(self, campaign_ids: Iterable[str]) -> dict[str, str | None]:
        ids = [UUID(c) for c in campaign_ids]
        out: dict[str, str | None] = {}
        for start in range(0, len(ids), 500):
            out.update(
                {
                    str(c): m
                    for c, m in self.db.execute(
                        select(
                            CampaignRequirement.campaign_id, CampaignRequirement.collaboration_model
                        ).where(CampaignRequirement.campaign_id.in_(ids[start : start + 500]))
                    )
                }
            )
        return out

    def set_campaign_model(
        self, campaign_id: str, model: str | None, *, only_if: str | None
    ) -> int:
        """Set collaboration_model where it currently equals `only_if` (None = still empty)."""
        cond = (
            CampaignRequirement.collaboration_model.is_(None)
            if only_if is None
            else CampaignRequirement.collaboration_model == only_if
        )
        return (
            self.db.execute(
                update(CampaignRequirement)
                .where(CampaignRequirement.campaign_id == UUID(campaign_id), cond)
                .values(collaboration_model=model)
                .execution_options(synchronize_session=False)
            ).rowcount
            or 0
        )

    def campaign_model_counts(self) -> dict[str, int]:
        return {
            (m or "none"): int(n)
            for m, n in self.db.execute(
                select(CampaignRequirement.collaboration_model, func.count()).group_by(
                    CampaignRequirement.collaboration_model
                )
            )
        }
