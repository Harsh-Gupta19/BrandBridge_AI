"""Phase 7 / MQ8 pieces on synthetic data: ablation weights, false exclusions, missingness, rank movement, R4
bookkeeping, recomputed content_fit and authenticity, rater bias, stage timings, the facts pass and the
caption-count hook."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from decimal import Decimal

import numpy as np
import pytest

from app.ml.training.matching_experiment import creator_documents as cd
from app.ml.training.matching_experiment import metrics as mx
from app.ml.training.matching_experiment import phase7 as p7
from app.ml.training.matching_experiment import phase7_facts as pf
from app.ml.training.matching_experiment import rater_bias as rb
from app.ml.training.matching_experiment import scoring as sc
from app.ml.training.matching_experiment import stage_timings as st
from app.ml.training.matching_experiment.config import APPROVED_LANGUAGE_MAP
from app.ml.training.matching_experiment.features_cache import FEATURES

V4 = "pairs-v4-ai-val"


def _row(campaign, pid, *, tie=0, source=V4, status="ELIGIBLE", failing="", review="", sr=0.5, missing=(),
         scored=True):
    row = {"split": "validation", "campaign_id": campaign, "creator_pid": pid, "tie_order": tie,
           "label_sources": source, "status": status, "failing_rules": failing, "review_rules": review,
           "scored": scored, "sr": sr, "sb": sr, "sc": 0.6, "gate_pass": True, "objective": "AWARENESS",
           "followers": 5000.0, "view": "clean"}
    for f in FEATURES:
        row[f"{f}__value"], row[f"{f}__confidence"], row[f"{f}__missing"] = 0.5, 0.0 if f in missing else 1.0, f in missing
    return row


def test_renormalised_without_keeps_the_total_and_zeroes_the_feature():
    out = p7.renormalised_without({"a": 0.5, "b": 0.3, "c": 0.2}, "a")
    assert out["a"] == 0.0 and sum(out.values()) == pytest.approx(1.0) and out["b"] == pytest.approx(0.6)
    assert p7.renormalised_without({"a": 1.0, "b": 0.0}, "a") == {"a": 1.0, "b": 0.0}
    assert p7.renormalised_without({"a": 1.0}, "z") == {"a": 1.0}


def test_without_feature_drops_a_brand_feature_in_every_objective_only():
    w = sc.Weights({"AWARENESS": {"budget_fit": 0.5, "category_fit": 0.5}, "SALES": {"budget_fit": 1.0}},
                   {"pay_fit": 0.5, "rules_fit": 0.5})
    out = p7.without_feature(w, "budget_fit")
    assert out.brand["AWARENESS"] == {"budget_fit": 0.0, "category_fit": 1.0}
    assert out.brand["SALES"] == {"budget_fit": 1.0} and out.creator == w.creator
    assert p7.without_feature(w, "pay_fit").creator == {"pay_fit": 0.0, "rules_fit": 1.0}


def test_language_slices_follow_the_approved_map():
    regional = p7.regional_codes(APPROVED_LANGUAGE_MAP, "other_indian_languages_and_dialects")
    assert "ta" in regional and "en" not in regional
    assert p7.language_group("none", ("en", "hi"), regional) == "none required"
    assert p7.language_group("en+hi", ("en", "hi"), regional) == "en/hi only"
    assert p7.language_group("en+ta", ("en", "hi"), regional) == "regional"
    assert p7.language_group("fr", ("en", "hi"), regional) == "other"


def test_false_exclusions_count_positives_per_rule_and_alone():
    rows = [_row("c1", "a", status="EXCLUDED", failing="BUDGET"),
            _row("c1", "b", status="EXCLUDED", failing="BUDGET;GEOGRAPHY"),
            _row("c1", "c")]
    ratings = {("c1", "a", V4): mx.Rating(3, 2), ("c1", "b", V4): mx.Rating(2, 0), ("c1", "c", V4): mx.Rating(0, 0)}
    out = p7.false_exclusions(rows, ratings, (V4,), ("BUDGET", "GEOGRAPHY", "PLATFORM"))[V4]
    assert out["totals"] == {"pairs": 3, "excluded": 2, "brand_positive": 2, "creator_positive": 1, "mutual_positive": 1}
    assert out["rules"]["BUDGET"] == {"fails": 2, "fails_alone": 1, "brand_positive": 2, "brand_positive_alone": 1,
                                      "creator_positive": 1, "creator_positive_alone": 1, "mutual_positive": 1,
                                      "mutual_positive_alone": 1}
    assert out["rules"]["GEOGRAPHY"]["fails_alone"] == 0 and out["rules"]["PLATFORM"] == {}


def test_missing_rates_and_budget_positive_rate():
    rows = [_row("c1", "a", missing=("budget_fit",)), _row("c1", "b"), _row("c2", "c", missing=("budget_fit",))]
    ratings = {("c1", "a", V4): mx.Rating(3, 3), ("c1", "b", V4): mx.Rating(0, 3), ("c2", "c", V4): mx.Rating(2, 2)}
    out = p7.missing_rates(rows, ratings, (V4,))
    assert out["rates"][V4]["budget_fit"] == pytest.approx(0.6667, abs=1e-4) and out["rates"][V4]["pay_fit"] == 0.0
    assert out["rates"][f"{V4} | mutual positive"]["budget_fit"] == 1.0
    assert out["budget_fit_vs_label"][V4] == {"missing": {"pairs": 2, "mutual_positive_rate": 1.0},
                                              "present": {"pairs": 1, "mutual_positive_rate": 0.0}}


def test_missing_reasons_and_agreement():
    rows = [_row("c1", "a", missing=("budget_fit",))]
    missing = [{"split": "validation", "campaign_id": "c1", "creator_pid": "a", "label_sources": V4,
                "feature": "budget_fit", "reason": "no budget per creator on the campaign"}]
    ratings = {("c1", "a", V4): mx.Rating(2, 2)}
    reasons = p7.missing_reasons(missing, ratings, (V4,))
    assert reasons[f"budget_fit | {V4}"] == {"no budget per creator on the campaign": 1}
    assert reasons[f"budget_fit | {V4} | mutual positive"] == {"no budget per creator on the campaign": 1}
    assert p7.missing_agreement(rows, missing) == {"cache": 1, "facts": 1, "only_cache": 0, "only_facts": 0}


def test_rank_movement_counts_changed_ranks_and_topk():
    a = [_row("c1", p, tie=i, sr=s) for i, (p, s) in enumerate(zip("abcdefg", (0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3), strict=True))]
    b = [dict(r) for r in a]
    b[0]["sr"], b[6]["sr"] = 0.3, 0.9  # a and g swap: two ranks move by 6, the top 5 loses a and gains g
    out = p7.rank_movement(a, b, 5)
    assert out["campaigns"] == 1 and out["pairs"] == 7
    assert out["share_rank_changed"]["pooled"] == pytest.approx(2 / 7, abs=1e-4)
    assert out["abs_rank_change_changed"]["max"] == 6.0 and out["campaigns_topk_changed"] == 1.0
    with pytest.raises(ValueError):
        p7.rank_movement(a, b[:-1], 5)


def test_r4_outcomes_and_changes_by_slice():
    off = [_row("c1", "a"), _row("c2", "b")]
    on = [_row("c1", "a", status="REVIEW", review="LANGUAGE"), _row("c2", "b")]
    assert p7.r4_outcome(on[0]) == "REVIEW" and p7.r4_outcome(_row("c", "x", failing="LANGUAGE")) == "FAIL"
    changes = p7.r4_changes(off, on, lambda c: "regional" if c == "c1" else "en/hi only")
    assert changes["all"]["status ELIGIBLE -> REVIEW"] == 1 and changes["regional"]["R4 changed"] == 1
    assert "R4 changed" not in changes["en/hi only"]
    with pytest.raises(ValueError):
        p7.aligned(off, on[:1])


def test_authenticity_recomputed_with_production_formula():
    from app.ml.inference.reciprocal import authenticity

    rows = [_row("c1", "a"), _row("c1", "b")]
    out = p7.authenticity_with(rows, {"a": 0.6, "b": None}, 0.25)
    assert out[0]["authenticity__value"] == authenticity(0.6, tolerated=0.25) and out[1]["authenticity__value"] == 0.5
    assert p7.max_feature_difference(rows, out, "authenticity") > 0


def test_profile_fit_rescales_the_cosine_and_marks_missing_vectors():
    from app.ml.inference.reciprocal import rescale_similarity

    v = np.array([1.0, 0.0], dtype=np.float32)
    w = np.array([0.8, 0.6], dtype=np.float32)
    vectors = {("creator", "a"): (v, "x"), ("campaign", "c1"): (w, "x")}
    rows = [_row("c1", "a"), _row("c1", "b")]
    out = cd.with_profile_fit(rows, vectors, 0.7, 0.92, 0.5)
    assert out[0]["content_fit__value"] == pytest.approx(rescale_similarity(0.8, 0.7, 0.92))
    assert out[1]["content_fit__missing"] and out[1]["content_fit__value"] == 0.5
    check = cd.reproduction(rows, out)
    assert check["missing_flag_differs"] == 1 and check["scored_rows"] == 2
    assert cd.cosine_percentiles(rows, vectors, (50.0,)) == {"n": 1, "50.0": 0.8}
    assert set(cd.merged({("campaign", "c1"): 1, ("creator", "a"): 2}, {("creator", "z"): 3})) == {
        ("campaign", "c1"), ("creator", "z")}


def test_rater_leniency_and_signed_difference():
    tests = [{"label_source": "pairs-v1-human", "rater": "H1", "campaign_id": "c", "creator_id": "x",
              "brand_rating": 1.0, "creator_rating": 2.0},
             {"label_source": "pairs-v1-human", "rater": "H2", "campaign_id": "c", "creator_id": "x",
              "brand_rating": 3.0, "creator_rating": 2.0},
             {"label_source": "pairs-v1-human", "rater": "H1", "campaign_id": "c", "creator_id": "x",
              "brand_rating": 0.0, "creator_rating": 0.0}]
    judge = {("c", "x"): {"brand_rating": 2, "creator_rating": 2}}
    out = rb.report(tests, [], judge, "pairs-v1-human")
    assert out["leniency"]["pairs-v1-human | H1"]["n"] == 2
    brand = out["judge_vs_human"]["brand"]
    assert brand["comparisons"] == 2 and brand["mean_signed_difference"] == 0.0
    assert brand["judge_higher_share_of_disagreements"] == 0.5 and brand["by_rater"]["H1"]["mean_signed_difference"] == 1.0
    assert out["judge_vs_human"]["creator"]["disagreements"] == 0


def test_sealed_judge_refuses_a_changed_file(tmp_path):
    ratings = json.dumps({"T-1": {"brand_rating": 1, "creator_rating": 2}})
    (tmp_path / "ratings.json").write_text(ratings)
    (tmp_path / "plan.json").write_text(json.dumps({"pairs": {"T-1": ["c", "x"]}}))
    (tmp_path / "ratings.sha256").write_text(f"{hashlib.sha256(ratings.encode()).hexdigest()}  ratings.json\n")
    assert rb.sealed_judge(tmp_path) == {("c", "x"): {"brand_rating": 1, "creator_rating": 2}}
    (tmp_path / "ratings.json").write_text(ratings.replace("1", "3"))
    with pytest.raises(rb.SealError):
        rb.sealed_judge(tmp_path)


def test_stage_timings_rows(tmp_path):
    folder = tmp_path / "new_bundles_20261129T150021Z_2b1b3364"
    folder.mkdir()
    (folder / "environment.json").write_text(json.dumps({"platform": "macOS-15-arm64", "machine": "arm64"}))
    (folder / "timings.json").write_text(json.dumps([{"name": "predict", "items": 10, "seconds": 2.0,
                                                      "items_per_second": 5.0, "peak_rss_mb": 100.4}]))
    assert st.kind(folder) == "new_bundles" and st.kind(tmp_path / "x_20261129T150021Z_2b1b3364_2") == "x"
    assert st.table([folder])["stages"] == [{"run": "new_bundles", "stage": "predict", "machine": "macOS arm64",
                                            "items": 10, "unit": "posts", "seconds": 2.0, "per_second": 5.0,
                                            "peak_rss_mb": 100}]


@dataclass
class _Rate:
    platform: str
    content_type: str
    amount: Decimal
    currency: str = "INR"


@dataclass
class _Creator:
    rates: list = field(default_factory=list)
    bundles: list = field(default_factory=list)


@dataclass
class _Campaign:
    max_rate_inr: Decimal | None = Decimal(1000)
    deliverables: list = field(default_factory=list)
    platforms: list = field(default_factory=lambda: ["INSTAGRAM"])
    content_types: list = field(default_factory=lambda: ["INSTAGRAM_REEL"])


@dataclass
class _Pair:
    creator: _Creator
    campaign: _Campaign


def test_budget_reason_names_the_absent_input():
    reel = _Rate("INSTAGRAM", "REEL", Decimal(500))
    assert pf.budget_reason(_Pair(_Creator([reel]), _Campaign(max_rate_inr=None))) == "no budget per creator on the campaign"
    assert pf.budget_reason(_Pair(_Creator([]), _Campaign())).startswith("price unknown: the creator has no INR rate")
    story = _Rate("INSTAGRAM", "STORY", Decimal(500))
    assert pf.budget_reason(_Pair(_Creator([story]), _Campaign())) == (
        "price unknown: no rate for the campaign's platforms / content types")
    assert pf.budget_reason(_Pair(_Creator([story]), _Campaign(deliverables=[("INSTAGRAM_REEL", 1)]))) == (
        "price unknown: no rate or bundle for the confirmed deliverables")


def test_campaign_row_and_joined():
    @dataclass
    class C:
        objective: str | None = "SALES"
        brand_vertical: str | None = None
        platforms: list = field(default_factory=lambda: ["youtube", "INSTAGRAM", ""])
        languages: list = field(default_factory=lambda: ["HI", "en"])

    from uuid import UUID

    row = pf.campaign_row("validation", UUID(int=1), C())
    assert row["platforms"] == "INSTAGRAM+YOUTUBE" and row["languages"] == "en+hi" and row["vertical"] == "unknown"
    assert pf.joined([]) == "none"


def test_caption_count_hook_rewrites_only_the_caption_criterion():
    from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, func, select
    from sqlalchemy.orm import Session

    from scripts._matching_experiment_db import caption_count

    meta = MetaData()
    items = Table("items", meta, Column("id", Integer, primary_key=True), Column("creator", String),
                  Column("caption", String))
    engine = create_engine("sqlite://")
    meta.create_all(engine)
    with Session(engine) as db:
        db.execute(items.insert(), [{"id": i, "creator": "a", "caption": f"c{i}"} for i in range(1, 15)])
        ranked = select(items.c.creator, items.c.caption,
                        func.row_number().over(partition_by=items.c.creator, order_by=items.c.id).label("position")
                        ).subquery()
        query = select(ranked.c.caption).where(ranked.c.position <= 10, ranked.c.creator == "a")
        assert len(db.execute(query).all()) == 10
        with caption_count(db, 3) as rewritten:
            assert len(db.execute(query).all()) == 3
        assert dict(rewritten) == {"position <= 10": 1}
        with caption_count(db, 0):
            assert db.execute(query).all() == []
        assert len(db.execute(query).all()) == 10
