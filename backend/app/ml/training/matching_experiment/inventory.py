"""Stage 1 of the dataset: an aggregate inventory of the local pair labels (read-only).

Per label source: pairs, ratings, raters, campaigns, creators, pairs per campaign, creators per
creator split (train / validation / test pool / held-out), "[unsure]", positives per side and
mutually_relevant. Creator overlaps between the label splits, and per brand split the campaigns with
requirements and the campaigns without any label. Aggregates only: no ids leave this module.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

UNSURE_MARK = "[unsure]"  # app/services/matching_evaluation.py:48
POSITIVE = 2


def _frame(db: Session, sql: str) -> pd.DataFrame:
    result = db.execute(text(sql))
    return pd.DataFrame(result.fetchall(), columns=list(result.keys()))


def labels(db: Session) -> pd.DataFrame:
    return _frame(db, """
        select l.label_source, coalesce(l.ml_split, 'NULL') as label_split, l.campaign_id::text as campaign_id,
               l.creator_id::text as creator_id, l.rater_id, l.brand_rating, l.creator_rating,
               l.mutually_relevant, coalesce(l.rationale, '') like '[unsure]%' as unsure,
               coalesce(p.ml_split, 'NULL') as creator_split
        from pair_labels l left join creator_profiles p on p.id = l.creator_id""")


def creator_group(split: str, creator_id: str, held_out: set[str]) -> str:
    if creator_id in held_out:
        return "held-out"
    return {"test": "test (pool)"}.get(split, split)


def by_label_source(lab: pd.DataFrame, held_out: Iterable[str]) -> pd.DataFrame:
    held = {str(c) for c in held_out}
    rows: list[dict[str, Any]] = []
    for src, g in lab.groupby("label_source"):
        pairs = g.groupby(["campaign_id", "creator_id"])
        per_camp = g.groupby("campaign_id").creator_id.nunique()
        creators = g.drop_duplicates("creator_id")
        groups = creators.apply(lambda r: creator_group(r.creator_split, r.creator_id, held), axis=1)
        row = {"label_source": src, "label_split": ";".join(sorted(g.label_split.unique())),
               "pairs": pairs.ngroups, "ratings": len(g), "raters": g.rater_id.nunique(),
               "campaigns": g.campaign_id.nunique(), "creators": g.creator_id.nunique(),
               "pairs_per_campaign_min": int(per_camp.min()), "pairs_per_campaign_median": float(per_camp.median()),
               "pairs_per_campaign_max": int(per_camp.max()), "unsure": int(g.unsure.sum()),
               "brand_positive": int((g.brand_rating >= POSITIVE).sum()),
               "creator_positive": int((g.creator_rating >= POSITIVE).sum()),
               "mutually_relevant": int(g.mutually_relevant.astype(bool).sum())}
        for name in ("train", "validation", "test (pool)", "held-out", "NULL"):
            row[f"creators_{name}"] = int((groups == name).sum())
        rows.append(row)
    return pd.DataFrame(rows)


def overlaps(lab: pd.DataFrame) -> dict[str, int]:
    by = {s: set(g.creator_id) for s, g in lab.groupby("label_split")}
    tr, va, te = by.get("train", set()), by.get("validation", set()), by.get("test", set())
    return {"creators_in_train_labels": len(tr), "creators_in_validation_labels": len(va),
            "creators_in_test_labels": len(te),
            "creators_in_validation_and_train_labels": len(va & tr),
            "creators_in_test_and_train_labels": len(te & tr),
            "creators_in_test_and_validation_labels": len(te & va)}


def campaigns(db: Session) -> pd.DataFrame:
    return _frame(db, """
        select coalesce(b.ml_split, 'NULL') as brand_split, count(*) as campaigns,
               count(r.campaign_id) as with_requirements,
               count(*) filter (where not exists (select 1 from pair_labels l where l.campaign_id = c.id)) as without_any_label,
               count(r.campaign_id) filter (where not exists (select 1 from pair_labels l where l.campaign_id = c.id))
                   as with_requirements_without_label
        from campaigns c join brand_profiles b on b.id = c.brand_profile_id
        left join campaign_requirements r on r.campaign_id = c.id
        group by 1 order by 1""")


def creators_per_split(db: Session, held_out: Iterable[str]) -> dict[str, int]:
    held = {str(c) for c in held_out}
    df = _frame(db, "select id::text as creator_id, coalesce(ml_split, 'NULL') as split from creator_profiles")
    groups = df.apply(lambda r: creator_group(r.split, r.creator_id, held), axis=1)
    return {k: int(v) for k, v in groups.value_counts().sort_index().items()}


def inventory(db: Session, held_out: Iterable[str]) -> dict[str, Any]:
    lab = labels(db)
    return {"by_label_source": by_label_source(lab, held_out), "overlaps": overlaps(lab),
            "campaigns": campaigns(db), "creators_per_split": creators_per_split(db, held_out)}
