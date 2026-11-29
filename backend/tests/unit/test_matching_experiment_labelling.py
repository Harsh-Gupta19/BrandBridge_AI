"""Stage 5 sampling and the v5 label rows (no database)."""

from __future__ import annotations

from collections import Counter

import pytest

from app.ml.training.matching_experiment import labelling as lb


def _statuses(n_camp=10, n_creators=30):
    sts = lb.STATUSES
    return {f"c{i}": {f"k{j}": sts[(i + j) % 3] for j in range(n_creators)} for i in range(n_camp)}


def test_validation_slots_are_three_two_two():
    slots = lb.campaign_slots(["a", "b"], "validation", "s")
    assert all(Counter(v) == Counter({"ELIGIBLE": 3, "REVIEW": 2, "EXCLUDED": 2}) for v in slots.values())


def test_train_slots_have_one_or_two_per_campaign_and_the_mix():
    camps = [f"c{i}" for i in range(364)]
    slots = lb.campaign_slots(camps, "train", "s")
    assert sum(map(len, slots.values())) == 450
    assert Counter(map(len, slots.values())) == {1: 278, 2: 86}
    mix = Counter(s for v in slots.values() for s in v)
    assert mix == {"ELIGIBLE": 193, "REVIEW": 129, "EXCLUDED": 128}
    assert slots == lb.campaign_slots(camps, "train", "s")
    with pytest.raises(ValueError):
        lb.campaign_slots(camps, "train", "s", train_total=800)


def test_sample_skips_taken_pairs_caps_creators_and_falls_back():
    st = _statuses()
    wanted = lb.campaign_slots(sorted(st), "validation", "s")
    taken = {("c0", "k0"), ("c1", "k5")}
    picked = lb.sample(st, wanted, taken, "s", max_per_creator=3)
    keys = [(r["campaign_id"], r["creator_id"]) for r in picked]
    assert len(keys) == len(set(keys)) == 70 and not taken & set(keys)
    assert max(Counter(k for _, k in keys).values()) <= 3
    assert all(r["status"] == st[r["campaign_id"]][r["creator_id"]] for r in picked)
    only_eligible = {"c0": {f"k{j}": "ELIGIBLE" for j in range(10)}}
    got = lb.sample(only_eligible, {"c0": ["ELIGIBLE", "REVIEW"]}, set(), "s", 4)
    assert [r["status"] for r in got] == ["ELIGIBLE", "ELIGIBLE"] and got[1]["wanted"] == "REVIEW"
    assert picked == lb.sample(st, wanted, taken, "s", max_per_creator=3)


def test_label_rows_mark_unsure_like_v4_and_leave_repeats_out():
    ratings = {"V-0001": {"brand_rating": 2, "creator_rating": 3, "unsure": True, "rationale": "thin card"},
               "V-0002": {"brand_rating": 0, "creator_rating": 0, "unsure": False, "rationale": "no"},
               "V-0003": {"brand_rating": 2, "creator_rating": 2, "unsure": False, "rationale": "again"}}
    pairs = {"V-0001": ["c1", "k1"], "V-0002": ["c2", "k2"]}
    rows = lb.label_rows(ratings, pairs, {"V-0003": "V-0001"}, "validation")
    assert [r["rationale"] for r in rows] == ["[unsure] thin card", "no"]
    assert {r["label_source"] for r in rows} == {"pairs-v5-ai-val"}
    assert all(len(r["rater_id"]) <= 40 and len(r["label_source"]) <= 24 for r in rows)
    assert rows[0]["id"] == str(lb.label_id("c1", "k1", "pairs-v5-ai-val"))
