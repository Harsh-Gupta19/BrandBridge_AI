"""SQL that builds rubric cards (the facts the pair-rubric-v2 engine reads) from the database, and
writes rubric labels to pair_labels. Bulk queries, no N+1. Repositories never commit.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, true
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.brand_product import BrandProduct
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_preference import CreatorPreference
from app.models.creator_profile import CreatorProfile
from app.models.pair_label import PairLabel
from app.models.rate_card_item import RateCardItem
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot

# The rubric's verticals are the campaign pipeline's nine; others are mapped to the closest one.
RUBRIC_VERTICAL = {
    "beauty": "beauty",
    "fashion": "fashion",
    "food": "food",
    "tech": "tech",
    "travel": "travel",
    "fitness": "fitness",
    "kids": "kids",
    "lifestyle": "lifestyle",
    "entertainment": "entertainment",
    "education": "lifestyle",
    "finance": "lifestyle",
    "auto": "tech",
    "food_and_cooking": "food",
    "health_and_wellness": "fitness",
    "beauty_and_personal_care": "beauty",
    "tech_and_gadgets": "tech",
    "music_and_dance": "entertainment",
    "comedy": "entertainment",
    "film_and_tv": "entertainment",
    "kids_and_parenting": "kids",
    "education_and_finance": "lifestyle",
    "lifestyle_and_daily_life": "lifestyle",
    "spirituality_and_motivation": "lifestyle",
    "other": "lifestyle",
}
PLATFORMS = ("INSTAGRAM", "YOUTUBE", "BLUESKY")


def _v(x: Any) -> str:
    return str(getattr(x, "value", x) or "")


def _num(x: Any) -> float | None:
    return float(x) if x is not None else None


def short_type(value: str) -> str:
    """'INSTAGRAM_REEL' -> 'REEL'; 'REEL' stays 'REEL' (the rubric uses the short names)."""
    head, sep, tail = str(value).upper().partition("_")
    return tail if sep and head in PLATFORMS else str(value).upper()


def band(reach: float) -> str:
    return (
        "nano"
        if reach < 10_000
        else "micro"
        if reach < 100_000
        else "mid"
        if reach < 500_000
        else "macro"
        if reach < 1_000_000
        else "mega"
    )


class LabelCardRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    # ---- campaigns ------------------------------------------------------------------------
    def campaign_cards(
        self, split: str, meta: Mapping[str, Mapping[str, Any]] | None = None
    ) -> dict[str, dict[str, Any]]:
        """Campaigns of brands in `split` that have requirements (DRAFT campaigns have none)."""
        meta = meta or {}
        rows = self.db.execute(
            select(
                Campaign,
                CampaignRequirement,
                BrandProfile.brand_name,
                BrandProfile.vertical,
                BrandProduct.name,
            )
            .join(BrandProfile, BrandProfile.id == Campaign.brand_profile_id)
            .join(CampaignRequirement, CampaignRequirement.campaign_id == Campaign.id)
            .outerjoin(BrandProduct, BrandProduct.id == Campaign.product_id)
            .where(BrandProfile.ml_split == split)
            .order_by(Campaign.id)
        )
        out = {}
        for camp, req, brand, vertical, product in rows:
            cid = str(camp.id)
            m = meta.get(cid) or {}
            audience = camp.target_audience or {}
            min_f = req.min_followers
            out[cid] = {
                "title": camp.title,
                "brand": brand,
                "brand_id": str(camp.brand_profile_id),
                "vertical": RUBRIC_VERTICAL.get((vertical or "").lower(), "lifestyle"),
                "product": product or m.get("product_name"),
                "compensation": req.collaboration_model or m.get("compensation_type"),
                "tier": m.get("creator_tier") or (band(min_f) if min_f else "micro"),
                "platforms": [p.upper() for p in (req.platforms or camp.preferred_platforms or [])],
                "content_types": [
                    short_type(t) for t in (req.content_types or camp.content_formats or [])
                ],
                "creator_categories": list(
                    camp.creator_categories or req.preferred_categories or []
                ),
                "languages": list(req.languages or []),
                "geographies": list(req.geographies or []),
                "min_followers": min_f,
                "max_rate_inr": _num(req.max_rate_inr),
                "gender": (audience.get("gender") if isinstance(audience, dict) else None),
                "constraints": list(req.mandatory_constraints or []),
            }
        return out

    # ---- creators -------------------------------------------------------------------------
    def creator_pool(self, exclude: Iterable[str] = ()) -> dict[str, dict[str, Any]]:
        """Discoverable creators with a follower count, as rubric creator cards."""
        exclude = {str(x) for x in exclude}
        profiles = {
            str(p.id): p
            for p in self.db.scalars(
                select(CreatorProfile).where(CreatorProfile.is_discoverable == true())
            )
            if str(p.id) not in exclude
        }
        prefs = {str(p.creator_id): p for p in self.db.scalars(select(CreatorPreference))}
        rates: dict[str, dict[str, float]] = defaultdict(dict)
        for r in self.db.scalars(
            select(RateCardItem).where(
                RateCardItem.active == true(), RateCardItem.effective_to.is_(None)
            )
        ):
            key = f"{_v(r.platform)}_{_v(r.content_type)}"
            cur = rates[str(r.creator_id)].get(key)
            rates[str(r.creator_id)][key] = (
                min(cur, float(r.rate_amount)) if cur else float(r.rate_amount)
            )
        accounts: dict[str, dict[str, Any]] = defaultdict(dict)
        latest: dict[UUID, SocialMetricSnapshot] = {}
        for s in self.db.scalars(
            select(SocialMetricSnapshot).order_by(
                SocialMetricSnapshot.social_account_id, SocialMetricSnapshot.captured_at
            )
        ):
            latest[s.social_account_id] = s  # the last one per account wins
        for a in self.db.scalars(
            select(SocialAccount).where(SocialAccount.profile_kind == "CREATOR")
        ):
            pid, plat, snap = str(a.profile_id), _v(a.platform), latest.get(a.id)
            if pid not in profiles or snap is None:
                continue
            if plat == "INSTAGRAM":
                accounts[pid]["instagram"] = {
                    "handle": a.handle,
                    "followers": snap.followers,
                    "engagement_rate": _num(snap.engagement_rate),
                    "posts_30d": snap.posts_last_30_days,
                }
            elif plat == "YOUTUBE":
                accounts[pid]["youtube"] = {
                    "handle": a.handle,
                    "subscribers": snap.followers,
                    "avg_views": _num(snap.average_views),
                    "engagement_rate": _num(snap.engagement_rate),
                    "uploads_30d": snap.posts_last_30_days,
                }
        out = {}
        for pid, p in profiles.items():
            ig, yt = accounts[pid].get("instagram"), accounts[pid].get("youtube")
            reach = max((ig or {}).get("followers") or 0, (yt or {}).get("subscribers") or 0)
            if reach <= 0:
                continue
            pr = prefs.get(pid)
            out[pid] = {
                "reach": reach,
                "snap": {
                    "categories": list(p.categories or []),
                    "languages": list(p.languages or []),
                    "country": p.country_code or "unknown",
                    "city": p.city,
                    "gender": p.gender,
                    "reach_band": band(reach),
                    "instagram": ig,
                    "youtube": yt,
                    "rates": rates.get(pid, {}),
                    "accepted_categories": list((pr.accepted_categories if pr else None) or []),
                    "excluded_categories": list((pr.excluded_categories if pr else None) or []),
                    "min_rate_inr": _num(pr.min_rate_inr) if pr else None,
                    "preferred_models": list((pr.preferred_models if pr else None) or []),
                    "values_statement": pr.values_statement if pr else None,
                },
            }
        return out

    def count_creators(self, ids: Iterable[str]) -> int:
        """How many of these creator ids exist (a held-out list from another database finds 0)."""
        wanted = [UUID(str(x)) for x in ids]
        if not wanted:
            return 0
        return int(
            self.db.scalar(
                select(func.count())
                .select_from(CreatorProfile)
                .where(CreatorProfile.id.in_(wanted))
            )
            or 0
        )

    # ---- labels ---------------------------------------------------------------------------
    def existing_pairs(self, except_rater: str | None = None) -> set[tuple[str, str]]:
        """Pairs already labelled by someone else (a re-run of the same rater plans the same pairs)."""
        stmt = select(PairLabel.campaign_id, PairLabel.creator_id)
        if except_rater:
            stmt = stmt.where(PairLabel.rater_id != except_rater)
        return {(str(c), str(k)) for c, k in self.db.execute(stmt)}

    def label_counts(self) -> dict[str, int]:
        return {
            str(src): int(n)
            for src, n in self.db.execute(
                select(PairLabel.label_source, func.count()).group_by(PairLabel.label_source)
            )
        }

    def insert_labels(self, rows: Sequence[Mapping[str, Any]]) -> int:
        """ON CONFLICT DO NOTHING on (campaign, creator, rater, rubric): re-runs add nothing."""
        written = 0
        for start in range(0, len(rows), 500):
            stmt = (
                pg_insert(PairLabel)
                .values(list(rows[start : start + 500]))
                .on_conflict_do_nothing(constraint="uq_pair_rater_rubric")
                .returning(PairLabel.id)
            )
            written += len(self.db.execute(stmt).all())
        return written

    def delete_label_set(self, label_source: str) -> int:
        return (
            self.db.execute(
                delete(PairLabel).where(PairLabel.label_source == label_source)
            ).rowcount
            or 0
        )
