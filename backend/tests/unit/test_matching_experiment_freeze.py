"""Stage 6 freeze helpers (no database)."""

from __future__ import annotations

import uuid

from app.ml.training.matching_experiment import freeze as fz


def _row(src, split, camp, cre, b, c, rater="claude-code:x", why="ok"):
    return {"id": uuid.uuid4(), "campaign_id": camp, "creator_id": cre, "rater_id": rater,
            "brand_rating": b, "creator_rating": c, "label_source": src, "rubric_version": "pair-rubric-v1",
            "rationale": why, "ml_split": split}


def test_coverage_counts_campaigns_with_each_kind_of_positive():
    rows = [_row("pairs-v5-ai-val", "validation", "c1", "k1", 2, 3),
            _row("pairs-v5-ai-val", "validation", "c1", "k2", 0, 0),
            _row("pairs-v5-ai-val", "validation", "c2", "k3", 3, 1),
            _row("pairs-v5-ai-val", "validation", "c3", "k4", 0, 2)]
    (res,) = fz.per_source(rows)
    assert res["campaigns"] == 3 and res["pairs"] == 4
    assert res["campaigns_with_mutual_positive"] == 1
    assert res["campaigns_with_brand_positive"] == 2 and res["campaigns_with_creator_positive"] == 2


def test_human_ratings_are_averaged_per_pair():
    rows = [_row("pairs-v1-human", "test", "c1", "k1", 3, 1, rater="a@x"),
            _row("pairs-v1-human", "test", "c1", "k1", 1, 3, rater="b@x")]
    (res,) = fz.per_source(rows)
    assert res["pairs"] == 1 and res["mutual_positive_pairs"] == 1


def test_export_flags_excluded_v5_rows_and_pseudonymises_people():
    rows = [_row("pairs-v5-ai-train", "train", "c1", "k1", 1, 0, why="[unsure] thin"),
            _row("pairs-v5-ai-train", "train", "c1", "k2", 2, 2),
            _row("pairs-v1-human", "test", "c9", "k9", 2, 2, rater="person@example.org"),
            _row("pairs-v4-ai-train", "train", "c1", "k1", 2, 2)]
    out = fz.export_rows(rows, {("c1", "k1"): "EXCLUDED", ("c1", "k2"): "ELIGIBLE"})
    by = {(r["label_source"], r["creator_id"]): r for r in out}
    assert by[("pairs-v5-ai-train", "k1")]["use"] == fz.EXCLUDED_USE
    assert by[("pairs-v5-ai-train", "k1")]["unsure"] is True
    assert by[("pairs-v5-ai-train", "k2")]["use"] == fz.DEFAULT_USE
    assert by[("pairs-v4-ai-train", "k1")]["use"] == fz.DEFAULT_USE  # the flag is for v5 rows only
    assert by[("pairs-v1-human", "k9")]["rater"] == "H1"
    assert all("rationale" not in r and "@" not in r["rater"] for r in out)


def test_status_table():
    plans = {"s": {"status": {"A": "ELIGIBLE", "B": "EXCLUDED"}}}
    ratings = {"s": {"A": {"brand_rating": 2, "creator_rating": 2}, "B": {"brand_rating": 0, "creator_rating": 3}}}
    t = fz.status_table(plans, ratings)["s"]
    assert t["ELIGIBLE"]["mutual_positive"] == 1 and t["EXCLUDED"]["creator_positive"] == 1
