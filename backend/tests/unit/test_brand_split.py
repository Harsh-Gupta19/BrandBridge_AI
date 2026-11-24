"""The brand split restored from the data freeze (app/ml/brand_split.py): pure, no database."""

import json

import pytest

from app.ml import brand_split as bs


def freeze_doc():
    return {
        "seed": 20261102,
        "rules_version": "splits-rules-v1",
        "train": {"brand_ids": ["b1", "b2"], "campaign_ids": ["c1", "c2", "c3"]},
        "validation": {"brand_ids": ["b3"], "campaign_ids": ["c4"]},
        "test": {"brand_ids": ["b4"], "campaign_ids": ["c5", "c6"]},
        "creator_roles": {"k1": "pool", "k2": "test_only"},
    }


def write(tmp_path, doc):
    path = tmp_path / "splits_v1.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_load_checks_the_freeze_hash(tmp_path):
    path = write(tmp_path, freeze_doc())
    with pytest.raises(bs.FreezeSplitError, match="not the freeze's"):
        bs.load(path)  # a test file is not the freeze's splits_v1.json
    freeze = bs.load(path, expected_sha256=bs.sha256_file(path))
    assert freeze.brand == {"b1": "train", "b2": "train", "b3": "validation", "b4": "test"}
    assert freeze.counts()["campaigns"] == {"train": 3, "validation": 1, "test": 2}
    assert freeze.test_only_creators == frozenset({"k2"})


def test_an_id_in_two_splits_is_refused(tmp_path):
    doc = freeze_doc()
    doc["test"]["brand_ids"].append("b1")
    with pytest.raises(bs.FreezeSplitError, match="b1"):
        bs.parse(doc, "x")


def test_plan_keeps_the_freeze_split_and_leaves_new_brands_null():
    freeze = bs.parse(freeze_doc(), "x")
    owners = {"c1": "b1", "c2": "b1", "c3": "b2", "c4": "b3", "c5": "b4", "c6": "b4"}
    p = bs.plan(freeze, ["b1", "b2", "b3", "b4", "b-new"], owners)
    assert p.ok and p.assignment == freeze.brand
    assert p.not_in_freeze == ["b-new"] and p.missing_in_db == []
    report = bs.report(freeze, p)
    assert report["counts"] == {"train": 2, "validation": 1, "test": 1}
    assert report["campaigns_checked"] == 6 and report["matches_freeze_counts"] is False


def test_a_campaign_whose_brand_disagrees_blocks_the_plan():
    freeze = bs.parse(freeze_doc(), "x")
    p = bs.plan(
        freeze, ["b1", "b2", "b3", "b4"], {"c5": "b1"}
    )  # test campaign owned by a train brand
    assert not p.ok
    assert p.campaign_mismatches == [
        {"campaign_id": "c5", "campaign_split": "test", "brand_id": "b1", "brand_split": "train"}
    ]


def test_brands_missing_from_the_database_are_reported():
    p = bs.plan(bs.parse(freeze_doc(), "x"), ["b1"], {})
    assert p.assignment == {"b1": "train"} and p.missing_in_db == ["b2", "b3", "b4"]


def test_nested_creator_roles_as_objects_are_read():
    # splits_v1.json nests creators.test_only / creators.pool as {id, reason} objects
    doc = freeze_doc()
    del doc["creator_roles"]
    doc["creators"] = {
        "test_only": [{"id": "k2", "reason": "held out"}, {"id": "k3", "reason": "held out"}],
        "pool": [{"id": "k1"}, "k4"],
    }
    freeze = bs.parse(doc, "x")
    assert freeze.test_only_creators == frozenset({"k2", "k3"})
    assert freeze.pool_creators == frozenset({"k1", "k4"})


def test_a_creator_in_both_roles_is_refused():
    doc = freeze_doc()
    doc["creators"] = {"test_only": ["k1"], "pool": ["k1"]}
    with pytest.raises(bs.FreezeSplitError, match="both test_only and pool"):
        bs.parse(doc, "x")


def test_v2_creators_are_split_70_15_15_with_every_held_out_in_test():
    held = [f"h{i:03d}" for i in range(15)]
    pool = [f"p{i:03d}" for i in range(85)]
    doc = freeze_doc()
    del doc["creator_roles"]
    doc["creators"] = {"test_only": [{"id": c} for c in held], "pool": pool}
    freeze = bs.parse(doc, "x")
    db = {c: "train" for c in held}  # 0016 had put some held-out creators in train
    db.update({c: None for c in pool})
    db.update({"new1": "validation", "new2": None})  # created after v2
    reach = {c: (5_000 if i % 2 else 50_000) for i, c in enumerate(pool)}
    p = bs.creator_split(freeze, db, reach)
    assert p.counts == {"train": 70, "validation": 15, "test": 15}
    assert all(p.target[c] == "test" for c in held)  # 15 held-out fill the test share
    assert p.target["new1"] is None and p.target["new2"] is None
    assert p.changes["new1"] == ("validation", None) and "new2" not in p.changes
    for band in p.pool_by_band.values():  # stratified: each band keeps train ≈ 82 % of the pool
        assert abs(band["train"] / sum(band.values()) - 70 / 85) < 0.05
    again = bs.creator_split(freeze, db, reach)
    assert again.target == p.target  # deterministic
    r = bs.creator_report(freeze, p)
    assert r["all_held_out_in_test"] and r["non_v2_creators_cleared"] == 1


def test_more_held_out_than_the_test_share_keeps_all_of_them_in_test():
    doc = freeze_doc()
    del doc["creator_roles"]
    doc["creators"] = {
        "test_only": [f"h{i}" for i in range(30)],
        "pool": [f"p{i}" for i in range(70)],
    }
    freeze = bs.parse(doc, "x")
    db = {c: None for c in freeze.test_only_creators | freeze.pool_creators}
    p = bs.creator_split(freeze, db)
    assert p.counts["test"] == 30 and sum(p.counts.values()) == 100
    assert all(p.target[c] == "test" for c in freeze.test_only_creators)
