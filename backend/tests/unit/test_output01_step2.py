"""Offline fixtures only; no source database or model calls."""

import copy
import json
from pathlib import Path

import pytest
from experiments.output_01.step2.duplicates import components
from experiments.output_01.step2.preprocessing import prepare
from experiments.output_01.step2.splits import assign, inherit
from experiments.output_01.step2.targets import eligibility_flags, targets

ROOT = Path(__file__).resolve().parents[3]
ASSET = json.loads((ROOT / "experiments/output_01/configs/preprocessing_v1.json").read_text())
TAX = json.loads((ROOT / "experiments/output_01/taxonomies/user_taxonomy_v1_0.json").read_text())
POLICY = {"minimum_body_words": 6, "minimum_distinct_words": 3}
SPLIT = {
    "ratios": {"train": 0.8, "validation": 0.1, "test": 0.1},
    "maximum_component_fraction": 0.5,
}


def row(creator="a", text="Cooking a delicious homemade meal for the whole family today", post="1"):
    return {
        "post_id": post,
        "creator_id": creator,
        "identity_group": None,
        "account_id": creator,
        "category_id": "food_and_cooking",
        "prep": prepare(text, [], ASSET),
        "targets": {"category": {"observed": True}},
        "values": {"category": "food_and_cooking"},
        "reasons": [],
    }


@pytest.mark.parametrize(
    "caption", ["123 😍😍 #viral #ad", "https://example.com @friend", "#viral", "@user [URL]"]
)
def test_gate_placeholder_reach_disclosure(caption):
    p = prepare(caption, [], ASSET)
    assert p["gate_unclear"]
    assert p["rule_output"]["head_status"]["category"] == "not_executed"


def test_hashtags_unknown_overlap_and_input():
    p = prepare("Try #Cooking today 😊😊 #ad #AmazonSale #VIRAL", ["ad", "newtopic"], ASSET)
    assert p["ht_total"] == 5
    assert p["ht_marketplace"] == p["ht_commercial"] == 1
    assert p["ht_disclosure"] == p["ht_reach"] == 1
    assert "newtopic" in p["unknown_hashtags"]
    assert p["body"] == "Try Cooking today 😊"
    assert p["model_text"] == "query: Try Cooking today 😊 </s> cooking ad amazonsale newtopic"
    assert not p["gate_unclear"]
    assert prepare("#newtopic", [], ASSET)["gate_unclear"] is False


def test_unicode_and_malformed():
    assert prepare("कैसे खाना बनाएं", [], ASSET)["gate_unclear"] is False
    assert prepare("e\u0301", [], ASSET)["nfc_caption"] == "é"
    with pytest.raises(ValueError):
        prepare("text", "[]", ASSET)
    with pytest.raises(ValueError):
        prepare("text", ["two words"], ASSET)


def test_verified_duplicates_and_generic_flag_only():
    rows = [row(), row("b", post="2"), row("c", "Hello world", "3"), row("d", "Hello world", "4")]
    mapping, audit, _ = components(rows, POLICY)
    assert mapping["a"] == mapping["b"]
    assert mapping["c"] != mapping["d"]
    assert rows[0]["duplicate_cluster_id"] == rows[1]["duplicate_cluster_id"]
    assert any(a["generic_flag_only"] for a in audit)


def test_meaningful_hashtags_prevent_conservative_merger():
    rows = [row(text="A shared moment #food"), row("b", "A shared moment #travel", "2")]
    mapping, _, _ = components(rows, {"minimum_body_words": 1, "minimum_distinct_words": 1})
    assert mapping["a"] != mapping["b"]


def test_conflicts_unknown_creator_account_and_identity():
    rows = [row(), row("b", post="2"), row(None, "Different text", "3")]
    rows[1]["values"]["category"] = "travel"
    _, _, _ = components(rows, POLICY)
    assert any("duplicate_label_conflict" in reason for reason in rows[0]["reasons"])
    assert rows[2]["component"] is None and "unknown_creator" in rows[2]["reasons"]
    rows = [row(), row("b", "Unrelated caption", "2")]
    rows[1]["account_id"] = "a"
    _, _, bad = components(rows, POLICY)
    assert bad == ["a"]
    assert all("inconsistent_account_creator" in r["reasons"] for r in rows)
    rows = [row(), row("b", "Unrelated caption", "2")]
    for r in rows:
        r["identity_group"] = "documented_link"
    m, _, _ = components(rows, POLICY)
    assert m["a"] == m["b"]


def test_hash_collision_compares_text():
    rows = [row(), row("b", "A totally different caption with many words and details here", "2")]
    for r in rows:
        r["prep"]["raw_hash"] = "simulated_collision"
    m, _, _ = components(rows, POLICY)
    assert m["a"] != m["b"]


def test_deterministic_components_and_giant_guard():
    rows = [row(str(i), f"Caption number {i}", "p" + str(i)) for i in range(40)]
    components(rows, POLICY)
    m, a = assign(rows, SPLIT, 42)
    m2, _ = assign(list(reversed(rows)), SPLIT, 42)
    assert m == m2 and set(m.values()) == {"train", "validation", "test"}
    assert sum(a["posts"].values()) == 40
    for r in rows:
        r["component"] = "giant"
    assert assign(rows, SPLIT, 42)[1]["blocked"]


def source_row():
    return {
        "field_metadata": {},
        "mapping_metadata": {"finalized": "false"},
        "run_id": "import",
        "category_id": "food_and_cooking",
        "subcategory_id": None,
        "intent_id": None,
        "subject_tag_ids": [],
        "editorial_format_ids": [],
        "original_labels": {},
    }


def test_unknown_empty_negative_and_provenance():
    r = source_row()
    t, _ = targets(r, TAX, "ai")
    assert not t["subject_tags"]["available"]
    r["mapping_metadata"]["finalized"] = "true"
    t, _ = targets(r, TAX, "ai")
    assert t["subject_tags"]["available"] and t["subject_tags"]["state"] == "known_empty"
    assert t["subcategory"]["state"] == "known_empty" and not t["subcategory"]["available"]
    assert t["editorial_format"]["target"] == [0] * 16
    assert sum(t["subject_tags"]["element_mask"]) < 90
    for split in ("validation", "test"):
        f = eligibility_flags(t, split, [], True)
        assert not any(v["train"] for v in f.values())
        assert f["editorial_format"]["reference_eval"] and not f["editorial_format"]["human_eval"]
    r["field_metadata"]["category"] = {"human_verified": True}
    t, _ = targets(r, TAX, "ai")
    assert eligibility_flags(t, "test", [], True)["category"]["human_eval"]
    assert not any(
        v["train"] for v in eligibility_flags(t, "train", ["gate_unclear"], True).values()
    )


def test_ai_finalization_bound_run():
    r = source_row()
    r["run_id"] = "ai"
    r["field_metadata"] = {"completion": {"state": "ai_finalized"}}
    t, _ = targets(r, TAX, "ai")
    assert t["editorial_format"]["available"]
    with pytest.raises(ValueError):
        targets(r, TAX, "different")


def test_future_inheritance_and_cross_split_conflicts():
    old = [("a", "train"), ("b", "test")]
    original = copy.deepcopy(old)
    mapping, audit = inherit(old, ["a", "b", "new"], [("a", "b")])
    assert mapping == {"a": "train", "b": "test", "new": None}
    assert audit["cross_split_links"] and old == original
    with pytest.raises(ValueError):
        inherit([("a", "train"), ("a", "test")], ["a"])


def test_pipeline_readonly_snapshot_no_fallback(tmp_path, monkeypatch):
    import gzip

    import yaml
    from experiments.output_01.audit import digest
    from experiments.output_01.step2.pipeline import run

    source = tmp_path / "verified"
    source.mkdir()
    records = []
    for i in range(30):
        r = source_row()
        from experiments.output_01.step2.preprocessing import sha

        caption = f"Preparing meal number {i} with fresh seasonal vegetables for family"
        r.update(
            post_id=str(i),
            creator_id="creator" + str(i),
            account_id="account" + str(i),
            identity_group=None,
            caption=caption,
            caption_sha256=sha(caption),
            hashtags=[],
            platform="INSTAGRAM",
            language_id="english",
            data_provenance="SYNTHETIC",
            partition="validation",
            split_version="old",
            taxonomy_id=TAX["taxonomy_id"],
        )
        records.append(r)
    with gzip.open(source / "pool_database_source_records.jsonl.gz", "wt") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")
    for name, value in [
        ("audit.json", {"passed": True}),
        ("source_identity.json", {}),
        (
            "taxonomy_validation.json",
            {"semantic_sha256": "182d031030cd45cb01ec5d457178e202deca1a574730367f804a451a25620a1e"},
        ),
    ]:
        (source / name).write_text(json.dumps(value))
    (source / "manifest.json").write_text(json.dumps({p.name: digest(p) for p in source.iterdir()}))
    before = {p.name: digest(p) for p in source.iterdir()}
    cfg = {
        "source": {"ai_finalized_run": "ai"},
        "seed": 42,
        "roots": {
            "output_env": "TEST_OUTPUT",
            "holder_env": "TEST_HOLDER",
            "taxonomy_env": "TEST_TAX",
        },
        "taxonomy_asset": str(ROOT / "experiments/output_01/taxonomies/user_taxonomy_v1_0.json"),
        "step2": {
            "verified_step1_snapshot": str(source),
            "step1_manifest_sha256": digest(source / "manifest.json"),
            "preprocessing_asset": str(
                ROOT / "experiments/output_01/configs/preprocessing_v1.json"
            ),
            "duplicates": POLICY,
            "split": {**SPLIT, "version": "fixture_v1"},
            "coverage": {"minimum_posts": 30, "minimum_components": 3},
        },
    }
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(cfg))
    for k, v in {
        "TEST_OUTPUT": tmp_path / "output",
        "TEST_HOLDER": tmp_path / "holder",
        "TEST_TAX": tmp_path / "taxonomy",
    }.items():
        monkeypatch.setenv(k, str(v))
    out, passed = run(path)
    assert passed
    assert {p.name: digest(p) for p in source.iterdir()} == before
    with gzip.open(out / "canonical_posts.jsonl.gz", "rt") as f:
        saved = [json.loads(line) for line in f]
    assert len(saved) == 30 and all(r["source"]["partition"] == "validation" for r in saved)
    assert {r["membership"]["split"] for r in saved} == {"train", "validation", "test"}
    assert not json.loads((out / "audit.json").read_text())["model_executed"]
    (source / "audit.json").write_text("{}")
    with pytest.raises(ValueError, match="hash mismatch"):
        run(path)


def test_commercial_patterns_are_not_substring_disclosure():
    p = prepare("#gympartner #ideal #ad #amazonoffer", [], ASSET)
    assert p["disclosure_hashtags"] == ["ad"]
    assert p["ht_commercial"] == p["ht_marketplace"] == 1


def test_urls_do_not_supply_fragment_hashtags_and_flags_do_not_connect():
    p = prepare("Visit https://example.com/#viral @friend #food", [], ASSET)
    assert p["hashtags"] == ["food"]
    rows = [
        row(text="See this cooking recipe at https://brandA.com today for dinner"),
        row("b", "See this cooking recipe at https://brandB.com today for dinner", "2"),
    ]
    m, a, _ = components(rows, POLICY)
    assert m["a"] != m["b"]
    assert any(v["kind"] == "aggressive" for v in a)


def test_missing_parent_masks_home_tags_but_keeps_assessed_cross_cutting():
    r = source_row()
    r["category_id"] = None
    r["mapping_metadata"]["finalized"] = "true"
    t, _ = targets(r, TAX, "ai")
    tags = [i["id"] for i in TAX["label_indexes"]["subject_tag"]]
    terms = {term["id"]: term for term in TAX["terms"] if term["kind"] == "subject_tag"}
    assert t["subject_tags"]["available"]
    assert t["subject_tags"]["element_mask"] == [terms[tag]["parent_id"] is None for tag in tags]
    assert not t["category"]["available"] and not t["subcategory"]["available"]


def test_cross_platform_accounts_share_creator_component():
    rows = [row(), row(text="Entirely different post", post="2")]
    rows[1]["account_id"] = "another_platform_account"
    m, _, _ = components(rows, POLICY)
    assert len(m) == 1 and rows[0]["component"] == rows[1]["component"]
