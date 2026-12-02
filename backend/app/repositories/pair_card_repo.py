"""SQL for the v4 pair cards (scripts/pair_cards.py build): the campaign and creator facts of the
pair set v2/v3 card format, for given ids. Bulk queries, no N+1, no captions. Never commits.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any
from uuid import UUID

from sqlalchemy import select, true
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
from app.repositories.label_card_repo import band, short_type


def _v(x: Any) -> str:
    return str(getattr(x, "value", x) or "")


def _num(x: Any) -> float | None:
    return float(x) if x is not None else None


def _uuids(ids: Iterable[str]) -> list[UUID]:
    return sorted({UUID(str(x)) for x in ids})


class PairCardRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def campaign_splits(self, campaign_ids: Iterable[str]) -> dict[str, str | None]:
        """campaign id -> its brand's ml_split (the pair split)."""
        rows = self.db.execute(
            select(Campaign.id, BrandProfile.ml_split)
            .join(BrandProfile, BrandProfile.id == Campaign.brand_profile_id)
            .where(Campaign.id.in_(_uuids(campaign_ids)))
        )
        return {str(c): s for c, s in rows}

    def labelled_pairs(self) -> set[tuple[str, str]]:
        return {(str(c), str(k)) for c, k in self.db.execute(
            select(PairLabel.campaign_id, PairLabel.creator_id)
        )}

    def campaigns(self, campaign_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        """The `campaign` object of a card, in the pair set v2/v3 field names."""
        rows = self.db.execute(
            select(Campaign, CampaignRequirement, BrandProfile.brand_name, BrandProfile.vertical,
                   BrandProduct.name)
            .join(BrandProfile, BrandProfile.id == Campaign.brand_profile_id)
            .join(CampaignRequirement, CampaignRequirement.campaign_id == Campaign.id)
            .outerjoin(BrandProduct, BrandProduct.id == Campaign.product_id)
            .where(Campaign.id.in_(_uuids(campaign_ids)))
        )
        out = {}
        for camp, req, brand, vertical, product in rows:
            audience = camp.target_audience if isinstance(camp.target_audience, dict) else {}
            ages = [a for a in (req.target_age_min, req.target_age_max) if a is not None]
            out[str(camp.id)] = {
                "title": camp.title,
                "brand": brand,
                "vertical": vertical,
                "objective": camp.objective,
                "status": _v(camp.status),
                "compensation": req.collaboration_model,
                "tier": band(req.min_followers) if req.min_followers else "any",
                "platforms": [p.upper() for p in (req.platforms or camp.preferred_platforms or [])],
                "content_types": [
                    short_type(t) for t in (req.content_types or camp.content_formats or [])
                ],
                "creator_categories": list(
                    camp.creator_categories or req.preferred_categories or []
                ),
                "languages": list(req.languages or []),
                "geographies": list(req.geographies or []),
                "min_followers": int(req.min_followers or 0),
                "max_rate_inr": _num(req.max_rate_inr),
                "budget": _num(camp.budget_amount),
                "age": ages,
                "gender": audience.get("gender") or "any",
                "constraints": list(req.mandatory_constraints or []),
                "brief": camp.brief or "",
                "raw_brief": camp.raw_brief or "",
                "product": product or "",
            }
        return out

    def creators(self, creator_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        """The `creator` object of a card, in the pair set v2/v3 field names (no captions)."""
        ids = _uuids(creator_ids)
        profiles = {p.id: p for p in self.db.scalars(
            select(CreatorProfile).where(CreatorProfile.id.in_(ids))
        )}
        prefs = {p.creator_id: p for p in self.db.scalars(
            select(CreatorPreference).where(CreatorPreference.creator_id.in_(ids))
        )}
        rates: dict[UUID, dict[str, float]] = defaultdict(dict)
        for r in self.db.scalars(
            select(RateCardItem).where(
                RateCardItem.creator_id.in_(ids),
                RateCardItem.active == true(),
                RateCardItem.effective_to.is_(None),
            )
        ):
            key = f"{_v(r.platform)}_{_v(r.content_type)}"
            cur = rates[r.creator_id].get(key)
            rates[r.creator_id][key] = min(cur, float(r.rate_amount)) if cur else float(r.rate_amount)
        accounts = {a.id: a for a in self.db.scalars(
            select(SocialAccount).where(
                SocialAccount.profile_id.in_(ids), SocialAccount.profile_kind == "CREATOR"
            )
        )}
        latest: dict[UUID, SocialMetricSnapshot] = {}
        if accounts:
            for s in self.db.scalars(
                select(SocialMetricSnapshot)
                .where(SocialMetricSnapshot.social_account_id.in_(list(accounts)))
                .order_by(SocialMetricSnapshot.social_account_id, SocialMetricSnapshot.captured_at)
            ):
                latest[s.social_account_id] = s  # the last one per account wins
        social: dict[UUID, dict[str, Any]] = defaultdict(dict)
        for aid, a in accounts.items():
            snap = latest.get(aid)
            if snap is None:
                continue
            plat = _v(a.platform)
            if plat == "INSTAGRAM":
                social[a.profile_id]["instagram"] = {
                    "handle": a.handle or "",
                    "followers": int(snap.followers or 0),
                    "engagement_rate": _num(snap.engagement_rate),
                    "avg_likes": _num(snap.average_likes),
                    "posts_30d": int(snap.posts_last_30_days or 0),
                    "real": _v(a.data_provenance) != "SYNTHETIC",
                }
            elif plat == "YOUTUBE":
                social[a.profile_id]["youtube"] = {
                    "handle": a.handle or "",
                    "subscribers": int(snap.followers or 0),
                    "avg_views": _num(snap.average_views),
                    "engagement_rate": _num(snap.engagement_rate),
                    "uploads_30d": int(snap.posts_last_30_days or 0),
                    "video_count": snap.total_content,
                }
        out = {}
        for pid, p in profiles.items():
            ig, yt = social[pid].get("instagram"), social[pid].get("youtube")
            reach = max((ig or {}).get("followers") or 0, (yt or {}).get("subscribers") or 0)
            pr = prefs.get(pid)
            out[str(pid)] = {
                "name": p.display_name,
                "headline": p.headline,
                "bio": p.bio,
                "categories": list(p.categories or []),
                "languages": list(p.languages or []),
                "topics": list(p.content_topics or []),
                "country": p.country_code or "unknown",
                "city": p.city,
                "reach_band": band(reach),
                "instagram": ig,
                "youtube": yt,
                "rates": dict(sorted(rates.get(pid, {}).items())),
                "accepted_categories": list((pr.accepted_categories if pr else None) or []),
                "excluded_categories": list((pr.excluded_categories if pr else None) or []),
                "min_rate_inr": _num(pr.min_rate_inr) if pr else None,
                "preferred_models": list((pr.preferred_models if pr else None) or []),
                "max_campaigns_month": int((pr.max_campaigns_month if pr else None) or 0),
                "values_statement": pr.values_statement if pr else None,
            }
        return out

    def campaign_rows(self, campaign_ids: Iterable[str]) -> list[Campaign]:
        return list(self.db.scalars(select(Campaign).where(Campaign.id.in_(_uuids(campaign_ids)))))
