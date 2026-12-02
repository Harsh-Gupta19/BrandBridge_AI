"""Deal-model remap (deal-model-remap-v1, app/ml/deal_models.py).

* creators: BARTER_PLUS_FEE in preferred_models -> BARTER / AFFILIATE / GIFTING from their posts
  (PAID kept);
* campaigns: campaign_requirements.collaboration_model (0018) filled where NULL, from the campaign
  pipeline sources (BARTER_PLUS_FEE remapped) or inferred from the brief and budget.

`plan` is read-only. `apply` writes the plan in one transaction and returns a manifest (before /
after per row) that `revert` can undo exactly. A brand's own D08 choice is never overwritten:
only NULL collaboration_model values are filled.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.ml import deal_models as dm
from app.repositories.deal_model_repo import DealModelRepository


class DealModelConflictError(RuntimeError):
    pass


@dataclass
class DealPlan:
    thresholds: dm.Thresholds
    supabase_parity: bool = False  # opt-in rule set deal-model-remap-v1-supabase-parity
    creators: list[dict[str, Any]] = field(default_factory=list)
    campaigns: list[dict[str, Any]] = field(default_factory=list)
    evidence: list[dm.CreatorEvidence] = field(default_factory=list)
    campaigns_already_set: int = 0
    campaigns_without_requirements: int = 0
    agreement: dict[str, Any] = field(default_factory=dict)
    sources: int = 0

    def report(self) -> dict[str, Any]:
        bands = Counter()
        for row in self.creators:
            r = row["evidence"]["reach"]
            band = (
                "nano"
                if r < 10_000
                else "micro"
                if r < 100_000
                else "mid"
                if r < 500_000
                else "macro"
                if r < 1_000_000
                else "mega"
            )
            bands[f"{row['assigned']} · {band}"] += 1
        ev = self.evidence
        return {
            "rules_version": dm.rules_version(self.supabase_parity),
            "thresholds": dm.thresholds_dict(self.thresholds),
            "creators": {
                "with_barter_plus_fee": len(self.creators),
                "assigned": dict(Counter(r["assigned"] for r in self.creators)),
                "paid_added": sum(1 for r in self.creators if "PAID" not in r["before"]),
                "assigned_by_size_band": dict(sorted(bands.items())),
                "with_affiliate_posts": sum(1 for e in ev if e.affiliate_posts),
                "with_gifting_posts": sum(1 for e in ev if e.gifting_posts),
                "with_sponsored_posts": sum(1 for e in ev if e.sponsored_posts),
                "without_posts": sum(1 for e in ev if not e.posts),
                "sensitivity": dm.creator_sensitivity(ev, self.thresholds),
            },
            "campaigns": {
                "to_fill": len(self.campaigns),
                "already_set_left_alone": self.campaigns_already_set,
                "without_requirements_skipped": self.campaigns_without_requirements,
                "in_sources": self.sources,
                "by_origin": dict(Counter(r["origin"] for r in self.campaigns)),
                "by_model": dict(Counter(r["after"] for r in self.campaigns)),
                "by_origin_and_model": dict(
                    sorted(Counter(f"{r['origin']} · {r['after']}" for r in self.campaigns).items())
                ),
                "inference_agreement_on_known": self.agreement,
            },
        }


class DealModelService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = DealModelRepository(db)

    def plan(
        self,
        sources: Mapping[str, Mapping[str, Any]] | None = None,
        thresholds: dm.Thresholds | None = None,
        supabase_parity: bool = False,
    ) -> DealPlan:
        thresholds = thresholds or dm.Thresholds()
        sources = sources or {}
        p = DealPlan(thresholds, supabase_parity=supabase_parity)
        # creators
        legacy = self.repo.legacy_creators()
        evidence = {cid: dm.CreatorEvidence() for cid in legacy}
        for cid, caption, sponsored, brand in self.repo.posts(legacy):
            evidence[cid].add_post(caption, sponsored, brand)
        for cid, reach in self.repo.reach(legacy).items():
            evidence[cid].reach = reach
        for cid in sorted(legacy):
            ev = evidence[cid]
            assigned, reason = dm.assign_creator(ev, thresholds, creator_id=cid, supabase_parity=supabase_parity)
            p.creators.append(
                {
                    "creator_id": cid,
                    "before": legacy[cid],
                    "after": dm.remap_models(legacy[cid], assigned),
                    "assigned": assigned,
                    "reason": reason,
                    "evidence": {
                        "posts": ev.posts,
                        "affiliate_posts": ev.affiliate_posts,
                        "gifting_posts": ev.gifting_posts,
                        "sponsored_posts": ev.sponsored_posts,
                        "reach": ev.reach,
                    },
                }
            )
            p.evidence.append(ev)
        # campaigns
        known: list[dm.CampaignFacts] = []
        for c in self.repo.campaigns():
            meta = sources.get(c["campaign_id"]) or {}
            if meta:
                p.sources += 1
            facts = dm.CampaignFacts(
                source_deal=meta.get("compensation_type"),
                commission_pct=meta.get("commission_pct"),
                promo_code=bool(meta.get("promo_code")),
                brief=c["brief"],
                budget_min=c["budget_min"],
                budget_max=c["budget_max"],
                max_rate_inr=c["max_rate_inr"],
                campaign_id=c["campaign_id"],
            )
            if facts.source_deal in dm.SUPPORTED:
                known.append(facts)
            if c["collaboration_model"] is not None:
                p.campaigns_already_set += 1
                continue
            model, origin, reason = dm.assign_campaign(facts, thresholds)
            p.campaigns.append(
                {
                    "campaign_id": c["campaign_id"],
                    "before": None,
                    "after": model,
                    "origin": origin,
                    "source_deal": facts.source_deal,
                    "reason": reason,
                }
            )
        p.campaigns_without_requirements = self.repo.campaigns_without_requirements()
        p.agreement = dm.inference_agreement(known, thresholds)
        return p

    def apply(self, p: DealPlan, *, now: datetime | None = None) -> dict[str, Any]:
        written = {"creators": 0, "campaigns": 0}
        try:
            current = self.repo.creator_models([r["creator_id"] for r in p.creators])
            for r in p.creators:
                if current.get(r["creator_id"]) != r["before"]:
                    raise DealModelConflictError(
                        f"creator {r['creator_id']} changed since the plan"
                    )
                written["creators"] += self.repo.set_creator_models(r["creator_id"], r["after"])
            for r in p.campaigns:
                n = self.repo.set_campaign_model(r["campaign_id"], r["after"], only_if=None)
                if n != 1:
                    raise DealModelConflictError(
                        f"campaign {r['campaign_id']} changed since the plan"
                    )
                written["campaigns"] += n
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return {
            "rules_version": dm.rules_version(p.supabase_parity),
            "thresholds": dm.thresholds_dict(p.thresholds),
            "applied_at": (now or datetime.now(UTC)).isoformat(),
            "written": written,
            "creators": [
                {k: r[k] for k in ("creator_id", "before", "after", "assigned", "evidence")}
                for r in p.creators
            ],
            "campaigns": [
                {k: r[k] for k in ("campaign_id", "before", "after", "origin")} for r in p.campaigns
            ],
        }

    def revert(self, manifest: Mapping[str, Any], *, dry_run: bool = True) -> dict[str, Any]:
        creators = manifest.get("creators") or []
        campaigns = manifest.get("campaigns") or []
        cur_c = self.repo.creator_models([r["creator_id"] for r in creators])
        cur_k = self.repo.campaign_models([r["campaign_id"] for r in campaigns])
        conflicts = [r["creator_id"] for r in creators if cur_c.get(r["creator_id"]) != r["after"]]
        conflicts += [
            r["campaign_id"] for r in campaigns if cur_k.get(r["campaign_id"]) != r["after"]
        ]
        report = {
            "creators": len(creators),
            "campaigns": len(campaigns),
            "changed_since_apply": len(conflicts),
            "reverted": 0,
        }
        if conflicts or dry_run:
            return report
        try:
            n = 0
            for r in creators:
                n += self.repo.set_creator_models(r["creator_id"], r["before"])
            for r in campaigns:
                n += self.repo.set_campaign_model(r["campaign_id"], r["before"], only_if=r["after"])
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        report["reverted"] = n
        return report

    def show(self) -> dict[str, Any]:
        models = self.repo.preferred_model_counts()
        return {
            "creator_preferred_models": models,
            "barter_plus_fee_creators": models.get(dm.LEGACY, 0),
            "campaign_collaboration_model": self.repo.campaign_model_counts(),
        }
