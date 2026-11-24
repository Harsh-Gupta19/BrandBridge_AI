"""Rubric labels for the train and validation splits (pair-rubric-v2 engine, no human labels).

The freeze split puts every human pair label on TEST campaigns (they are the final test labels).
Train and validation campaigns have none, so this service samples pairs for them with the pairs-v2
recipe (app/ml/labels/pair_sampler.py), builds each pair's card from the database and labels it
with the ported engine (app/ml/labels/rubric_v2.py).

* Label sets: pairs-v3-rubric-train and pairs-v3-rubric-val (pair_labels.label_source),
  rater_id rubric-v2-engine, rubric_version pair-rubric-v2, rationale = the engine's reasons.
* Never for test: a test split is refused, and creators the freeze holds out (test_only) never
  appear in train or validation pairs.
* Deterministic and idempotent: same database + same inputs -> same pairs and labels; ids are
  uuid5 of the pair; inserts are ON CONFLICT DO NOTHING.

These are RUBRIC labels. Models trained on them learn the rubric; report them as such.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.ml.labels import rubric_v2
from app.ml.labels.pair_sampler import PoolCreator, Sampler
from app.repositories.label_card_repo import LabelCardRepository

LABEL_SETS = {"train": "pairs-v3-rubric-train", "validation": "pairs-v3-rubric-val"}
RATER_ID = "rubric-v2-engine"
NAMESPACE = uuid.UUID("6f1c2a52-7b1d-4b8e-9f3a-b7c0b5e1a001")  # same as the pair-label loader


class RubricLabellingError(ValueError):
    pass


def label_id(campaign_id: str, creator_id: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, f"pair-label:{campaign_id}:{creator_id}:{RATER_ID}:pairs-v3")


@dataclass
class LabelPlan:
    split: str
    label_source: str
    rows: list[dict[str, Any]]
    campaigns: int
    creators_in_pool: int
    excluded_test_only: int
    test_only_found: int = 0

    def report(self) -> dict[str, Any]:
        b = Counter(r["brand_rating"] for r in self.rows)
        c = Counter(r["creator_rating"] for r in self.rows)
        groups = Counter(r["group"] for r in self.rows)
        mr = sum(1 for r in self.rows if r["brand_rating"] >= 2 and r["creator_rating"] >= 2)
        return {
            "split": self.split,
            "label_source": self.label_source,
            "rater_id": RATER_ID,
            "rubric_version": rubric_v2.RUBRIC_VERSION,
            "engine": rubric_v2.ENGINE_VERSION,
            "campaigns": self.campaigns,
            "pairs": len(self.rows),
            "creators_in_pool": self.creators_in_pool,
            "test_only_creators_excluded": self.excluded_test_only,
            "test_only_creators_found_in_db": self.test_only_found,
            "distinct_creators": len({r["creator_id"] for r in self.rows}),
            "groups": dict(groups),
            "brand_ratings": dict(sorted(b.items())),
            "creator_ratings": dict(sorted(c.items())),
            "mutually_relevant": mr,
            "deal_type_unknown": sum(1 for r in self.rows if r["deal_unknown"]),
        }


class RubricLabellingService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = LabelCardRepository(db)

    def plan(
        self,
        split: str,
        test_only_creators: Iterable[str],
        campaign_meta: Mapping[str, Mapping[str, Any]] | None = None,
        *,
        per_campaign: int = 9,
        quota: dict | None = None,
        max_use: int = 3,
    ) -> LabelPlan:
        if split not in LABEL_SETS:
            raise RubricLabellingError(
                f"split must be train or validation, not {split!r}: test pairs keep the human labels"
            )
        test_only = {str(x) for x in test_only_creators}
        campaigns = self.repo.campaign_cards(split, campaign_meta)
        pool_raw = self.repo.creator_pool(exclude=test_only)
        pool = [PoolCreator(cid, v["reach"], v["snap"]) for cid, v in pool_raw.items()]
        taken = self.repo.existing_pairs(except_rater=RATER_ID)
        sampler = Sampler(max_use=max_use, per_campaign=per_campaign)
        if quota:
            sampler.quota = dict(quota)
        rows = []
        for cid, camp in sorted(campaigns.items()):
            for ch in sampler.choose(cid, camp, pool, skip={k for c, k in taken if c == cid}):
                card = {
                    "id": f"{cid}:{ch.creator_id}",
                    "campaign": camp,
                    "creator": pool_raw[ch.creator_id]["snap"],
                }
                f = rubric_v2.features(card)
                b, c, rb, rc = rubric_v2.suggest(f)
                rows.append(
                    {
                        "id": label_id(cid, ch.creator_id),
                        "campaign_id": cid,
                        "creator_id": ch.creator_id,
                        "brand_rating": b,
                        "creator_rating": c,
                        "group": ch.group,
                        "rationale": f"[{ch.group}] brand: {'; '.join(rb) or '-'} | creator: {'; '.join(rc) or '-'}",
                        "deal_unknown": f["deal"] == "unknown",
                    }
                )
        return LabelPlan(
            split,
            LABEL_SETS[split],
            rows,
            len(campaigns),
            len(pool),
            len(test_only),
            self.repo.count_creators(test_only),
        )

    def apply(self, plan: LabelPlan) -> int:
        rows = [
            {
                "id": r["id"],
                "campaign_id": r["campaign_id"],
                "creator_id": r["creator_id"],
                "rater_id": RATER_ID,
                "brand_rating": r["brand_rating"],
                "creator_rating": r["creator_rating"],
                "rationale": r["rationale"],
                "label_source": plan.label_source,
                "rubric_version": rubric_v2.RUBRIC_VERSION,
            }
            for r in plan.rows
        ]
        try:
            written = self.repo.insert_labels(rows)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return written

    def remove(self, split: str) -> int:
        if split not in LABEL_SETS:
            raise RubricLabellingError(f"unknown split {split!r}")
        try:
            removed = self.repo.delete_label_set(LABEL_SETS[split])
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return removed

    def counts(self) -> dict[str, int]:
        return self.repo.label_counts()
