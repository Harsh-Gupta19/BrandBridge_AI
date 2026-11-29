"""The matching experiment's pair judge: sampling, batches, recording, comparison (no database)."""

from __future__ import annotations

import pytest

from app.ml.labels import pair_cards as pc
from app.ml.training.matching_experiment import judge as jg


def _rows(n: int = 120) -> list[dict]:
    objectives = ["AWARENESS", "SALES", "ENGAGEMENT"]
    return [{"campaign_id": f"c{i % 30:02d}", "creator_id": f"k{i:03d}", "objective": objectives[i % 3],
             "brand_rating": i % 4, "creator_rating": (i // 4) % 4} for i in range(n)]


def test_the_rubric_is_verbatim_and_its_hash_fixed():
    assert jg.RUBRIC_TEXT.splitlines()[-1] == "Rubric version pair-rubric-v1."
    assert jg.RUBRIC_TEXT in jg.prompt()
    assert jg.prompt().index("RUBRIC") < jg.prompt().index("NOTES") < jg.prompt().index("OUTPUT")
    assert len(jg.sha256_text(jg.RUBRIC_TEXT)) == 64
    assert jg.sha256_text(jg.RUBRIC_TEXT) == "f12144d0302e0577888a624803b2d11b9f10be7bc10033f15921221c74bad03c"
    assert jg.RUBRIC_TEXT in jg.prompt(jg.NOTES["v2"]) and jg.prompt(jg.NOTES["v2"]) != jg.prompt()


def test_allocate_is_proportional_and_exact():
    q = jg.allocate({"a": 50, "b": 30, "c": 20}, 10)
    assert q == {"a": 5, "b": 3, "c": 2}
    assert sum(jg.allocate({"a": 7, "b": 7, "c": 7}, 10).values()) == 10
    with pytest.raises(ValueError):
        jg.allocate({"a": 1}, 2)


def test_stratified_sample_is_seeded_and_respects_exclusions():
    rows = _rows()
    a = jg.stratified_sample(rows, 40, "s1")
    assert a == jg.stratified_sample(rows, 40, "s1")
    assert len(a) == 40 and len({(r["campaign_id"], r["creator_id"]) for r in a}) == 40
    taken = {(r["campaign_id"], r["creator_id"]) for r in a}
    b = jg.stratified_sample(rows, 40, "s2", exclude=taken)
    assert not taken & {(r["campaign_id"], r["creator_id"]) for r in b}


def test_plan_puts_repeats_in_a_later_batch_and_ids_hide_the_pair():
    pairs = [(f"c{i}", f"k{i}") for i in range(200)]
    doc = jg.plan(pairs, "D1-", "seed")
    assert len(doc["repeats"]) == 20
    assert sum(len(b) for b in doc["batches"]) == 220
    assert all(len(b) <= jg.BATCH_SIZE for b in doc["batches"])
    where = {c: i for i, b in enumerate(doc["batches"]) for c in b}
    assert all(where[r] > where[o] for r, o in doc["repeats"].items())
    assert sorted(doc["pairs"].values()) == sorted(list(p) for p in pairs)
    assert doc == jg.plan(pairs, "D1-", "seed")


def test_cards_use_the_v4_renderer_and_hide_ids():
    camp = {"title": "T", "brand": "B", "objective": "SALES", "platforms": ["INSTAGRAM"]}
    cre = {"headline": "H", "categories": ["fitness"]}
    doc = {"pairs": {"D1-0001": ["cid-1", "kid-1"]}, "repeats": {"D1-0002": "D1-0001"}}
    cards = jg.render_cards(doc, {"cid-1": camp}, {"kid-1": cre})
    assert cards["D1-0001"] == pc.compact("D1-0001", {"campaign": camp, "creator": cre})
    assert cards["D1-0002"].split("\n", 1)[1] == cards["D1-0001"].split("\n", 1)[1]
    assert jg.check_blind(cards.values(), ["cid-1", "kid-1", *pc.HIDDEN]) == []
    assert jg.check_blind(["has cid-1"], ["cid-1"]) == ["cid-1"]


def test_record_is_all_or_nothing_and_needs_every_card():
    ok = [{"card_id": "A", "brand_rating": 2, "creator_rating": 3, "unsure": False, "rationale": "fits"},
          {"card_id": "B", "brand_rating": 0, "creator_rating": 1, "unsure": True, "rationale": "excluded"}]
    got = jg.record(ok, ["A", "B"], {})
    assert got["B"] == {"brand_rating": 0, "creator_rating": 1, "unsure": True, "rationale": "excluded"}
    with pytest.raises(ValueError, match="missing"):
        jg.record(ok[:1], ["A", "B"], {})
    with pytest.raises(ValueError):
        jg.record([{**ok[0], "brand_rating": 4}, ok[1]], ["A", "B"], {})
    with pytest.raises(ValueError):
        jg.record(ok, ["A", "B"], {"A": {}})


def test_kappa_and_agreement():
    assert jg.quadratic_kappa([0, 1, 2, 3], [0, 1, 2, 3]) == 1.0
    assert jg.quadratic_kappa([0, 3, 0, 3], [3, 0, 3, 0]) < 0
    a, b = [0, 1, 2, 3, 2], [0, 2, 2, 1, 3]
    assert jg.quadratic_kappa(a, b) == jg.quadratic_kappa(b, a)
    s = jg.side_agreement(a, b)
    assert s["exact"] == 0.4 and s["within_1"] == 0.8 and s["same_side_of_positive"] == 0.6
    assert sum(map(sum, s["confusion_judge_rows_v4_cols"])) == 5


def test_compare_ignores_repeats_and_applies_the_pooling_rule():
    def r(b, c, u=False):
        return {"brand_rating": b, "creator_rating": c, "unsure": u, "rationale": "x"}
    judge = {"A": r(2, 2), "B": r(1, 3), "C": r(0, 0, True), "R": r(2, 3)}
    v4 = {"A": r(3, 2), "B": r(1, 2), "C": r(1, 0)}
    out = jg.compare(judge, v4, {"R": "A"})
    assert out["cards_compared"] == 3
    assert out["brand_rating"]["within_1"] == 1.0
    assert out["pooling_rule_within_1_ge_0_85_both_sides"] is True
    assert out["self_agreement"]["repeats_rated"] == 1
    assert out["unsure_share"]["judge"] == round(1 / 3, 3)
    picks = jg.disagreements(judge, v4, {"R": "A"}, 2, "s")
    assert len(picks) == 2 and set(picks) <= {"A", "B", "C"}


def _human(pairs, raters, f):
    rows = []
    for i, p in enumerate(pairs):
        for k, r in enumerate(raters[:2] if i % 2 else raters[1:]):
            rows.append({"campaign_id": p[0], "creator_id": p[1], "rater_id": r, "created_at": f"2026-01-0{k + 1}",
                         "brand_rating": f(i, k), "creator_rating": f(i, k)})
    return rows


def test_first_rating_per_rater_keeps_the_earliest():
    rows = [{"campaign_id": "c", "creator_id": "k", "rater_id": "a", "created_at": "2026-02-01", "brand_rating": 3},
            {"campaign_id": "c", "creator_id": "k", "rater_id": "a", "created_at": "2026-01-01", "brand_rating": 1}]
    assert jg.first_rating_per_rater(rows)[("c", "k")]["a"]["brand_rating"] == 1


def test_test_check_passes_a_judge_that_matches_the_humans_and_fails_a_random_one():
    pairs = [(f"c{i % 10}", f"k{i}") for i in range(80)]
    raters = ["a", "b", "c"]
    human = jg.first_rating_per_rater(_human(pairs, raters, lambda i, k: (i + (k and i % 3 == 0)) % 4))
    good = {p: {"brand_rating": i % 4, "creator_rating": i % 4} for i, p in enumerate(pairs)}
    res = jg.test_check(good, human, raters, n_boot=50)
    assert res["pass"] and res["brand_rating"]["judge_kappa_mean"] >= res["brand_rating"]["human_kappa"] - 0.05
    assert res["brand_rating"]["ci95"]["kappa_difference"] is not None
    bad = {p: {"brand_rating": (3 - i % 4), "creator_rating": (3 - i % 4)} for i, p in enumerate(pairs)}
    assert not jg.test_check(bad, human, raters, n_boot=0)["pass"]
