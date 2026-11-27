"""Builds the blind v4 pair cards (AI_LABELLING.md, protocol ai-label-v1) from a sampling plan and
the database. Read-only: writes no rows. The files are written by scripts/pair_cards.py.

* Only (campaign_id, creator_id) are taken from the plan; its rubric ratings and groups never reach
  a card (the card header keeps the group counts only, as pair set v2 did).
* eligibility_hint / failing_rules come from the eligibility rules on the same facts (hidden from
  the rater); a campaign whose requirements are not confirmed is still evaluated, as a hint only.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ml.labels import pair_cards as pc
from app.models.enums import EligibilityStatus
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.pair_card_repo import PairCardRepository
from app.services.eligibility import (
    EligibilityService,
    campaign_facts_from,
    competitor_rule,
    evaluate,
)


@dataclass
class BuiltCards:
    cards: list[dict[str, Any]]
    checks: dict[str, list[str]]
    groups: dict[str, int]
    missing: dict[str, list[str]]


class PairCardService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = PairCardRepository(db)
        self.campaigns = CampaignRepository(db)

    def hints(self, pairs: Sequence[tuple[str, str]], as_of: date) -> dict[tuple[str, str], tuple[str, list[str]]]:
        """(campaign, creator) -> (eligibility_hint, failing_rules) from the eligibility rules."""
        camp_ids = sorted({UUID(c) for c, _ in pairs})
        rows = {c.id: c for c in self.repo.campaign_rows(str(x) for x in camp_ids)}
        reqs = self.campaigns.requirements_for(camp_ids)
        policies = self.campaigns.competitor_policies_for(camp_ids)
        facts = {
            cid: replace(
                campaign_facts_from(
                    rows[cid],
                    reqs[cid],
                    [competitor_rule(p.association_type, p.lookback_days, p.action, e)
                     for p, e in policies.get(cid, [])],
                ),
                today=as_of,
            )
            for cid in camp_ids
            if cid in rows and cid in reqs
        }
        if not facts:
            return {}
        first = next(iter(facts.values()))
        scope = replace(
            first,
            competitors=[r for f in facts.values() for r in f.competitors],
            min_followers=max((f.min_followers or 0) for f in facts.values()) or None,
            today=as_of,
        )
        creators = {str(f.creator_id): f for f in EligibilityService(self.db).creator_facts(scope)}
        out = {}
        for c, k in pairs:
            camp, creator = facts.get(UUID(c)), creators.get(k)
            if camp is None or creator is None:
                out[(c, k)] = ("unknown", [])
                continue
            decisions = evaluate(creator, camp)
            failing = [d.rule.value for d in decisions if d.status == EligibilityStatus.FAIL]
            if failing:
                hint = failing[0].lower()
            elif decisions:
                hint = "review"
            else:
                hint = "eligible"
            out[(c, k)] = (hint, failing)
        return out

    def build(self, plan_rows: Iterable[Mapping[str, Any]], ps: pc.PairSet,
              held_out: Iterable[str], as_of: date) -> BuiltCards:
        rows = list(plan_rows)
        pairs = [(str(r["campaign_id"]), str(r["creator_id"])) for r in rows]
        ordered = pc.order_pairs(pairs, ps)
        campaigns = self.repo.campaigns(c for c, _ in ordered)
        creators = self.repo.creators(k for _, k in ordered)
        missing = {
            "campaigns": sorted({c for c, _ in ordered if c not in campaigns}),
            "creators": sorted({k for _, k in ordered if k not in creators}),
        }
        hints = self.hints(ordered, as_of)
        cards = []
        for n, (c, k) in enumerate(ordered, start=1):
            if c not in campaigns or k not in creators:
                continue
            hint, failing = hints.get((c, k), ("unknown", []))
            cards.append(
                {
                    "id": pc.card_id(ps.prefix, n),
                    "campaign_id": c,
                    "creator_id": k,
                    "eligibility_hint": hint,
                    "failing_rules": failing,
                    "kept_from_v1": False,
                    "campaign": campaigns[c],
                    "creator": creators[k],
                }
            )
        result = pc.checks(
            cards,
            ps,
            self.repo.campaign_splits(c for c, _ in ordered),
            held_out,
            self.repo.labelled_pairs(),
        )
        result["missing_campaign_or_creator"] = missing["campaigns"] + missing["creators"]
        return BuiltCards(
            cards=cards,
            checks=result,
            groups=dict(sorted(Counter(str(r.get("group")) for r in rows).items())),
            missing=missing,
        )
