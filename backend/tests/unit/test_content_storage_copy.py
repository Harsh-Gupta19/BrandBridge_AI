"""Phase 1 copy mappings: old 0019 rows -> squashed layout (no database needed)."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from scripts import content_storage_copy as c

NOW = datetime(2026, 11, 20, tzinfo=UTC)
H = "ab" * 32


def shared(**extra):
    return {
        "id": uuid4(), "content_item_id": uuid4(), "model_version": "m", "input_hash": H,
        "input_index": 3, "status": "completed", "error_code": None, "needs_review": False,
        "score": 0.9, "predicted_at": NOW, **extra,
    }


def test_conninfo_refuses_hosted_databases():
    with pytest.raises(ValueError):
        c.conninfo("postgresql+psycopg://u:p@db.abc.supabase.co:5432/postgres")
    info = c.conninfo("postgresql+psycopg://u:p@127.0.0.1:55440/bb_content_squash")
    assert info.startswith("postgresql://") and "55440" in info


def test_output02_keeps_only_probabilities_as_ids():
    models = {"m": uuid4()}
    row = shared(
        commercial_intent="Affiliate-marketplace", confidence_band="high", decided_by="MODEL",
        rule_name=None, organic_or_sponsored_candidate="SPONSORED",
        dependency_prediction_id=uuid4(),
        payload={
            "evidence": {"flags": {"HAS_URL": True}},
            "probabilities": {"Organic": 0.1, "Affiliate / marketplace": 0.7,
                              "Brand-sponsored": 0.1, "Self-promotion": 0.1},
        },
    )
    out = c.map_output02(row, models)
    assert out["commercial_intent_id"] == "affiliate_marketplace"
    assert out["model_version_id"] == models["m"] and out["input_sha256"] == bytes.fromhex(H)
    assert out["sponsored_candidate"] == "SPONSORED"
    assert out["evidence"].obj == {"probabilities": {
        "organic": 0.1, "affiliate_marketplace": 0.7, "brand_sponsored": 0.1,
        "self_promotion": 0.1}}
    rule = c.map_output02(dict(row, payload={"probabilities": {}}), models)
    assert rule["evidence"].obj == {}


def test_output03_keeps_script_shares_reason_and_iso_warning():
    row = shared(
        language_group="Other Indian languages & dialects", script="Other Indic",
        iso_languages=["ta"], label_source="MODEL", rule_name=None,
        payload={"evidence": {"script_shares": {"Tamil": 1.0}, "review_reason": "",
                              "iso_mapping_warning": "x"}, "model_version": "m"},
    )
    out = c.map_output03(row, {"m": uuid4()})
    assert out["language_group_id"] == "other_indian_languages_and_dialects"
    assert out["iso_codes"] == ["ta"]
    assert set(out["evidence"].obj) == {"script_shares", "review_reason", "iso_mapping_warning"}
    failed = c.map_output03(dict(row, language_group=None, payload={}), {"m": uuid4()})
    assert failed["language_group_id"] is None and failed["evidence"].obj == {}


def test_output01_failed_row_without_hash_and_renamed_column():
    row = shared(
        input_hash=None, status="failed", error_code="invalid_input", gate_reason=None,
        head_execution_status={}, category_id=None, category_score=None, category_top3=[],
        subcategory_id=None, subcategory_score=None, subject_tags=[], editorial_format=[],
        intent_id=None, intent_score=None, truncated=None, original_token_count=None,
        review_flags=[],
    )
    out = c.map_output01(row, {"m": uuid4()})
    assert out["input_sha256"] is None and out["editorial_formats"].obj == []
    with pytest.raises(ValueError):
        c.hash_bytes("ab" * 16)


def test_human_label_becomes_polymorphic_reference():
    target = uuid4()
    row = {
        "id": uuid4(), "content_item_id": uuid4(), "head": "commercial_intent",
        "label_value": "Organic", "labelled_by": uuid4(), "labelled_at": NOW, "source": "manual",
        "model_version": "m", "supersedes_id": None, "prediction_id": None, "input_hash": H,
        "commercial_prediction_id": target, "language_prediction_id": None,
    }
    out = c.map_human(row)
    assert (out["prediction_table"], out["prediction_id"]) == ("output02", target)
    assert out["label_value"].obj == "organic"
    with pytest.raises(ValueError):
        c.map_human(dict(row, prediction_id=uuid4()))


def test_snapshot_labels_become_ids_and_typed_evidence_is_computed():
    def mix(labels, denominator):
        return {"denominator": denominator, "labels": [
            {"id": k, "count": n, "percentage": 100 * n / denominator} for k, n in labels]}

    outputs = {
        "01": {"completed_posts": 10, "category": mix([("travel", 8), ("food_and_cooking", 2)], 10)},
        "02": {"completed_posts": 10, "commercial_intent": mix(
            [("Organic", 5), ("Self-promotion", 5)], 10),
            "high_band_sponsored": {"count": 1, "denominator": 10, "percentage": 10.0}},
        "03": {"completed_posts": 10, "language_group": mix([("Hinglish", 6), ("English", 4)], 10),
               "iso_languages": mix([("en", 10), ("hi", 6)], 10)},
    }
    models = {"a": uuid4(), "b": uuid4(), "c": uuid4()}
    row = {
        "id": uuid4(), "creator_id": uuid4(), "contract_hash": "0" * 64, "input_digest": "1" * 64,
        "policy_version": "creator_all_outputs_v1", "computed_at": NOW,
        "model_versions": {"01": "a", "02": "b", "03": "c"},
        "summary": {"outputs": outputs, "sufficient_support": {"01": True, "02": True, "03": True}},
    }
    out = c.map_snapshot(row, models)
    summary = out["summary"].obj
    # Ties re-sorted by id exactly as the live aggregate sorts them.
    assert [x["id"] for x in summary["outputs"]["02"]["commercial_intent"]["labels"]] == [
        "organic", "self_promotion"]
    assert [x["id"] for x in summary["outputs"]["03"]["language_group"]["labels"]] == [
        "hinglish", "english"]
    assert out["model_version_ids"] == [models["a"], models["b"], models["c"]]
    assert out["evidence_category_ids"] == ["travel", "food_and_cooking"]
    assert out["evidence_iso_codes"] == ["en", "hi"]
    assert out["sponsored_share"] == 0.1 and out["posts_analysed"] == 10
    assert row["summary"]["outputs"]["02"]["commercial_intent"]["labels"][0]["id"] == "Organic"
