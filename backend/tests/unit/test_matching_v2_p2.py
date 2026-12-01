"""Matching v2 P2: per-post dimensions, creator profiles, clusters and arm C campaign texts."""

import json
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from app.ml.training.matching_v2 import campaign_text as ct
from app.ml.training.matching_v2 import clusters as cl
from app.ml.training.matching_v2 import p2
from app.ml.training.matching_v2 import posts as po
from app.ml.training.matching_v2 import profiles as pr

SNAP = datetime(2026, 11, 29, tzinfo=UTC)


def _rows(pid, status="COMPLETED", sub="food__recipes", sub_score=0.8, ci="brand_sponsored", lang="english"):
    result = {"subcategory_score": sub_score, "subject_tags": [{"id": "t1", "score": 0.7}],
              "editorial_formats": [{"id": "review", "score": 0.9}, {"id": "vlog", "score": 0.4}],
              "intent": {"id": "inform", "score": 0.6}, "intent_abstain": True}
    out01 = {"post_id": pid, "output_type": "OUTPUT01", "status": status, "label": "food" if status == "COMPLETED"
             else "unclear", "label_score": 0.9 if status == "COMPLETED" else None,
             "sublabel": sub if status == "COMPLETED" else None,
             "result_json": json.dumps(result if status == "COMPLETED" else {"gate_reason": "x"})}
    return [out01,
            {"post_id": pid, "output_type": "COMMERCIAL_INTENT", "status": "COMPLETED", "label": ci, "label_score": 0.7,
             "result_json": "{}"},
            {"post_id": pid, "output_type": "LANGUAGE", "status": "COMPLETED", "label": lang, "label_score": 0.95,
             "result_json": "{}"}]


def test_post_values_reads_all_seven_dimensions():
    p = po.post_values(_rows("p1"))
    assert p["status"] == "COMPLETED"
    assert p["values"]["category"] == [("food", 0.9)]
    assert p["values"]["subcategory"] == [("food__recipes", 0.8)]
    assert p["values"]["editorial_formats"] == [("review", 0.9), ("vlog", 0.4)]
    assert p["values"]["intent"] == [("inform", 0.6)]
    assert p["values"]["commercial_intent"] == [("brand_sponsored", 0.7)]
    assert p["values"]["language"] == [("english", 0.95)]
    assert p["abstain"]["intent"] is True


def test_gated_post_has_only_its_auxiliary_dimensions_and_coverage_counts_it():
    posts = {"p1": po.post_values(_rows("p1")), "p2": po.post_values(_rows("p2", status="GATED"))}
    assert posts["p2"]["values"]["category"] == [] and posts["p2"]["values"]["language"]
    cov = po.coverage(posts)
    assert cov["gated_share"] == 0.5
    assert cov["dimensions"]["subcategory"]["posts_with_prediction"] == 1
    assert cov["dimensions"]["subcategory"]["gated"] == 1
    assert cov["dimensions"]["language"]["posts_with_prediction"] == 2
    assert cov["dimensions"]["language"]["gated"] == 0
    assert cov["dimensions"]["editorial_formats"]["values_per_post"] == {2: 1}
    assert cov["dimensions"]["intent"]["abstained"] == 1


def test_profile_is_confidence_weighted_and_excludes_organic_and_unclear():
    posts = [po.post_values(_rows("a", sub="x", sub_score=0.9, ci="organic")),
             po.post_values(_rows("b", sub="y", sub_score=0.3, lang="unclear")),
             po.post_values(_rows("c", status="GATED"))]
    sub = pr.profile(posts, "subcategory")
    assert sub["n"] == 2 and sub["shares"] == {"x": 0.75, "y": 0.25}
    assert sub["mean_confidence"] == pytest.approx(0.6)
    assert pr.profile(posts, "commercial_intent")["n"] == 1  # organic left out; gated post left out
    assert pr.profile(posts, "language")["shares"] == {"english": 1.0}


def test_build_writes_the_90_day_window():
    posts = {p: po.post_values(_rows(p)) for p in ("a", "b", "c")}
    dates = {"a": SNAP - timedelta(days=10), "b": SNAP - timedelta(days=200), "c": None}
    rows, extra = pr.build({"k1": ["a", "b", "c"]}, posts, dates, ["subcategory"], SNAP, 90)
    assert {(r["window"], r["n"]) for r in rows} == {("all", 3), ("last_90d", 1)}
    assert extra["window_completed_posts"] == {"k1": 1}
    summary = pr.summary(rows, 1, extra["window_completed_posts"], 3, "last_90d")
    assert summary["last_90d_creators_with_ge_3_completed_posts"] == 0


def test_recency_weight_halves_every_half_life():
    assert cl.recency_weight(SNAP - timedelta(days=180), SNAP, 180) == pytest.approx(0.5)
    assert cl.recency_weight(None, SNAP, 180) == 1.0
    assert cl.recency_weight(SNAP + timedelta(days=5), SNAP, 180) == 1.0


def test_weighted_centre_is_unit_norm_and_weighted():
    v = np.array([[1, 0], [0, 1]], dtype=np.float32)
    c = cl.weighted_centre(v, [3, 1])
    assert np.linalg.norm(c) == pytest.approx(1.0)
    assert c[0] > c[1]
    with pytest.raises(ValueError):
        cl.weighted_centre(v, [0, 0])


def _members(n, sub, category="food", start=0):
    return [{"post_id": f"p{start + i:03d}", "category": category, "subcategory": sub, "confidence": 0.8,
             "recency": 1.0, "row": start + i} for i in range(n)]


def test_v2a_small_subcategories_fall_back_to_v1_category():
    members = _members(5, "food__a") + _members(2, "food__b", start=5) + _members(2, "tech__x", "tech", start=7)
    plan = cl.v2a(members, 5, {"food"})
    assert [c["subcategory"] for c in plan["clusters"]] == ["food__a"]
    assert plan["fallback_categories"] == ["food"]  # tech has no v1 cluster


def test_v2b_k_rule_and_merge():
    rng = np.random.default_rng(0)
    vectors = rng.normal(size=(60, 8)).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    members = _members(25, "s") + _members(9, "s", "tech", start=25)
    kw = {"min_posts": 10, "max_k": 4, "posts_per_k": 10, "seed": 13, "n_init": 10, "min_cluster": 5}
    plan = cl.v2b(members, vectors, v1_categories={"tech"}, **kw)
    out = plan["clusters"]
    assert {c["category"] for c in out} == {"food"}  # tech has < 10 posts
    assert plan["fallback_categories"] == ["tech"]  # N07: same fallback as V2a
    assert cl.v2b(members, vectors, v1_categories=set(), **kw)["fallback_categories"] == []
    assert all(c["k"] == 2 for c in out)
    assert sum(c["n"] for c in out) == 25 and all(c["n"] >= 5 for c in out)
    again = cl.v2b(members, vectors, v1_categories={"tech"}, **kw)["clusters"]
    assert [c["rows"] for c in out] == [c["rows"] for c in again]


def test_merge_small_merges_into_nearest():
    v = np.array([[1, 0], [1, 0.1], [0.9, 0], [0, 1], [0, 1]], dtype=np.float32)
    labels = cl.merge_small(v, np.array([0, 0, 1, 2, 2]), [1] * 5, 2)
    assert labels.tolist() == [0, 0, 0, 1, 1]


def test_campaign_fields_apply_confidence_and_deal_type_rules():
    record = {"subcategories": [{"id": "a", "confidence": 0.9}, {"id": "b", "confidence": 0.4}],
              "commercial_intent": [{"id": "brand_sponsored", "confidence": 0.5, "evidence": ct.DEAL_TYPE}],
              "language_groups": "not_stated", "subject_tags": [{"id": "t", "confidence": 1}]}
    assert ct.campaign_fields(record, 0.5) == {"subcategory": ["a"], "commercial_intent": [], "language": []}


def test_structured_text_follows_n06():
    inputs = {"platforms": ["INSTAGRAM", "YOUTUBE"], "content_types": ["INSTAGRAM_REEL", "YOUTUBE_VIDEO", "REEL"]}
    fields = {"subcategory": ["s1", "s2"], "commercial_intent": ["affiliate_marketplace"], "language": ["english"]}
    text = ct.structured_text(inputs, fields, {"s1": "Recipes", "s2": "Street food", "english": "English"})
    assert text == ("Instagram and YouTube reels and videos about Recipes and Street food; affiliate or marketplace "
                    "promotion with codes or links; language: English.")
    bare = ct.structured_text({"platforms": ["INSTAGRAM"], "content_types": []},
                              {"subcategory": [], "commercial_intent": [], "language": []}, {})
    assert bare == "Instagram posts."


def test_verify_checks_sha256sums(tmp_path):
    f = tmp_path / "a.bin"
    f.write_bytes(b"x")
    from app.ml.training.matching_experiment.runs import sha256_file

    (tmp_path / "SHA256SUMS").write_text(f"{sha256_file(f)}  a.bin\n")
    assert p2.verify(f) == sha256_file(f)
    f.write_bytes(b"y")
    with pytest.raises(p2.InputError):
        p2.verify(f)
