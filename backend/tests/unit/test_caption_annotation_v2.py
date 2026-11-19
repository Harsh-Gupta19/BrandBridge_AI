"""Fixture-only coverage for v2's preserve-existing, fill-missing workflow."""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import sys
from copy import deepcopy
from pathlib import Path
from uuid import UUID

import pytest

from app.ml.training.caption_annotation.contracts import caption_hash


@pytest.fixture(scope="module")
def api():
    path = Path(__file__).resolve().parents[3] / "scripts" / "annotate_caption_v2.py"
    spec = importlib.util.spec_from_file_location("caption_annotation_v2_fixture_module", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def features():
    return {
        "category": "technology_gaming",
        "subcategory": "Phone settings",
        "topics": ["Phone battery settings"],
        "style": "instructional",
        "purpose": "teach",
        "intended_audience": "Smartphone users",
        "language": "english",
        "language_detail": "Predominantly English",
    }


def source(number=0, *, existing=None, caption=None):
    text = caption or f"Phone battery settings tutorial {number}. #PhoneTips"
    return {
        "caption_id": str(UUID(int=number + 1)),
        "creator_id": str(UUID(int=1000 + number)),
        "identity_group": str(UUID(int=2000 + number)),
        "platform": "YOUTUBE",
        "data_provenance": "PUBLIC_OBSERVABLE",
        "creator_role": "pool",
        "caption": text,
        "caption_sha256": caption_hash(text),
        "metrics_json": {"fixture_marker": "preserve raw source"},
        "existing_features": {} if existing is None else existing,
    }


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
    return path


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line]


def initialize(api, tmp_path, rows, reuse=None, *, scope="all"):
    source_path = write_jsonl(tmp_path / "fixture-source.jsonl", rows)
    metadata = {
        "status": "exported",
        "source_name": "brandbridge-freeze:v2",
        "container": "freeze_v2",
        "user": "trainer",
        "database": "brandbridge",
        "transaction_read_only": True,
        "membership_safety": {"protected_links": 0, "orphan_posts": 0},
        "unknown_creator_roles": 0,
        "pool_posts": len(rows),
        "reserved_caption_contents_exported": False,
    }
    Path(str(source_path) + ".metadata.json").write_text(json.dumps(metadata))
    reuse_path = None
    if reuse is not None:
        reuse_path = write_jsonl(tmp_path / "fixture-reuse.jsonl", reuse)
    root = tmp_path / "v2-workspace"
    api.init_workspace(root, source_path, reuse_path, scope=scope)
    return root


def exported_rows(api, root):
    api.export_workspace(root)
    return read_jsonl(root / "current" / "annotations.jsonl")


def delta(row, **updates):
    result = {
        "caption_id": row["caption_id"],
        "caption_sha256": row["caption_sha256"],
        "guide_version": "v2_missing_v1",
        "features": {name: features()[name] for name in row["needed_fields"]},
        "category_confidence": "high",
        "language_confidence": "high",
        "review_note": "",
        "evidence": row["caption"][:70],
        "new_category_candidate": "",
    }
    result.update(updates)
    return result


def batch_files(api, tmp_path, batch, changes=None, reviewed_ids=None):
    inputs = read_jsonl(batch["input_path"])
    labels = [delta(row) for row in inputs]
    if changes:
        for index, updates in changes.items():
            labels[index].update(updates)
    labels_path = write_jsonl(tmp_path / "authored.jsonl", labels)
    review_rows = labels if reviewed_ids is None else [
        item for item in labels if item["caption_id"] in reviewed_ids
    ]
    review = {
        "batch_id": batch["batch_id"],
        "review_type": "AI_consistency_review",
        "notes": "Fixture-only independent consistency review; no human review claimed.",
        "rows": [
            {
                "caption_id": item["caption_id"],
                "decision": "retain",
                "note": "Checked exact caption evidence and requested feature coverage.",
                "annotation_sha256": api.annotation_hash(item),
            }
            for item in review_rows
        ],
    }
    review_path = tmp_path / "review.json"
    review_path.write_text(json.dumps(review))
    return labels_path, review_path, labels


def test_preserves_existing_taxonomy_scalar_topics_and_assumption_provenance(api, tmp_path):
    existing = features() | {"category": "tech", "topics": "Existing scalar topic"}
    row = source(existing=existing)
    root = initialize(api, tmp_path, [row])
    result = exported_rows(api, root)[0]
    assert result["features"] == existing
    assert result["metrics_json"] == row["metrics_json"]
    assert set(result["field_sources"].values()) == {"v2_existing_assumed_correct"}
    assert result["assumed_human_labelled"] is True
    assert not result.get("human_review_status")
    assert api.status(root)["rows_complete"] == 1


@pytest.mark.parametrize("populated", [False, 0, "unclear", "Not stated"])
def test_nonempty_existing_values_are_preserved_without_truthiness_coercion(
    api, tmp_path, populated
):
    existing = features() | {"intended_audience": populated}
    root = initialize(api, tmp_path, [source(existing=existing)])
    result = exported_rows(api, root)[0]
    assert result["features"]["intended_audience"] == populated
    assert type(result["features"]["intended_audience"]) is type(populated)
    assert result["field_sources"]["intended_audience"] == "v2_existing_assumed_correct"


@pytest.mark.parametrize("missing", [None, "", "  ", [], {}])
def test_empty_existing_features_remain_pending_and_prepare_is_blinded(api, tmp_path, missing):
    row = source(existing=features() | {"topics": missing})
    root = initialize(api, tmp_path, [row])
    assert api.status(root)["rows_complete"] == 0
    batch = api.prepare_batch(root, size=1)
    inputs = read_jsonl(batch["input_path"])
    assert inputs[0]["needed_fields"] == ["topics"]
    assert inputs[0]["caption"] == row["caption"]
    assert "existing_features" not in inputs[0]
    assert "metrics_json" not in inputs[0]
    assert "category" not in inputs[0]


@pytest.mark.parametrize("role", ["test_only", "unknown", None])
def test_rejects_protected_or_unknown_roles(api, tmp_path, role):
    row = source()
    row["creator_role"] = role
    with pytest.raises(ValueError):
        initialize(api, tmp_path, [row])


def test_rejects_duplicate_ids_and_wrong_source_hash(api, tmp_path):
    row = source()
    with pytest.raises(ValueError):
        initialize(api, tmp_path, [row, deepcopy(row)])
    row["caption_sha256"] = "0" * 64
    with pytest.raises(ValueError):
        initialize(api, tmp_path, [row])


def test_exact_reuse_fills_only_gaps_and_never_overwrites_v2(api, tmp_path):
    row = source(existing={"category": "tech", "topics": "Original v2 topic"})
    reuse = {
        "caption_id": row["caption_id"],
        "creator_id": row["creator_id"],
        "caption_sha256": row["caption_sha256"],
        "annotation_status": "complete",
        "features": features(),
    }
    root = initialize(api, tmp_path, [row], [reuse])
    result = exported_rows(api, root)[0]
    assert result["features"] == features() | {
        "category": "tech", "topics": "Original v2 topic"
    }
    assert result["field_sources"]["category"] == "v2_existing_assumed_correct"
    assert result["field_sources"]["style"] == "reused_v1_ai"
    assert api.status(root)["rows_complete"] == 1


@pytest.mark.parametrize(
    "updates",
    [
        {"caption_sha256": "0" * 64},
        {"creator_id": str(UUID(int=9999))},
        {"annotation_status": "draft"},
    ],
)
def test_changed_or_unfinished_old_annotations_are_not_reused(api, tmp_path, updates):
    row = source()
    reuse = {
        "caption_id": row["caption_id"],
        "creator_id": row["creator_id"],
        "caption_sha256": row["caption_sha256"],
        "annotation_status": "complete",
        "features": features(),
    } | updates
    root = initialize(api, tmp_path, [row], [reuse])
    result = exported_rows(api, root)[0]
    assert not any(value == "reused_v1_ai" for value in result["field_sources"].values())
    assert api.status(root)["rows_complete"] == 0


def test_delta_completes_only_requested_fields_and_is_idempotent(api, tmp_path):
    row = source(existing=features() | {"topics": None})
    root = initialize(api, tmp_path, [row])
    batch = api.prepare_batch(root, size=1)
    assert api.prepare_batch(root, size=1)["batch_id"] == batch["batch_id"]
    labels, review, _ = batch_files(api, tmp_path, batch)
    api.complete_batch(root, batch["batch_id"], labels, review)
    api.complete_batch(root, batch["batch_id"], labels, review)
    result = exported_rows(api, root)[0]
    assert result["features"] == features()
    assert result["field_sources"]["topics"] == "v2_ai_missing"
    assert result["field_sources"]["category"] == "v2_existing_assumed_correct"
    assert api.status(root)["rows_complete"] == 1
    assert api.status(root)["remaining_rows"] == 0


@pytest.mark.parametrize(
    "updates",
    [
        {"caption_id": str(UUID(int=8888))},
        {"caption_sha256": "0" * 64},
        {"guide_version": "v1"},
        {"features": {}},
        {"features": {"topics": ["Phone settings"], "category": "technology_gaming"}},
        {"evidence": "This evidence does not occur in the caption"},
        {"features": {"topics": "String is not an authored topic list"}},
    ],
)
def test_invalid_delta_cannot_complete_or_overwrite_existing_features(api, tmp_path, updates):
    root = initialize(api, tmp_path, [source(existing=features() | {"topics": None})])
    batch = api.prepare_batch(root, size=1)
    labels, review, _ = batch_files(api, tmp_path, batch, changes={0: updates})
    with pytest.raises(ValueError):
        api.complete_batch(root, batch["batch_id"], labels, review)
    assert api.status(root)["remaining_rows"] == 1


def test_review_is_required_bound_to_final_payload_and_is_not_human_review(api, tmp_path):
    root = initialize(api, tmp_path, [source()])
    batch = api.prepare_batch(root, size=1)
    labels, review, data = batch_files(api, tmp_path, batch)
    item = json.loads(review.read_text())
    item["rows"][0]["annotation_sha256"] = "0" * 64
    review.write_text(json.dumps(item))
    with pytest.raises(ValueError):
        api.complete_batch(root, batch["batch_id"], labels, review)
    item["rows"] = []
    review.write_text(json.dumps(item))
    with pytest.raises(ValueError):
        api.complete_batch(root, batch["batch_id"], labels, review)
    assert api.status(root)["remaining_rows"] == 1
    assert data[0]["caption_id"] == source()["caption_id"]


def test_completed_labels_are_immutable(api, tmp_path):
    root = initialize(api, tmp_path, [source()])
    batch = api.prepare_batch(root, size=1)
    labels, review, data = batch_files(api, tmp_path, batch)
    api.complete_batch(root, batch["batch_id"], labels, review)
    data[0]["features"]["topics"] = ["Different post-completion topic"]
    write_jsonl(labels, data)
    with pytest.raises(ValueError):
        api.complete_batch(root, batch["batch_id"], labels, review)


def test_internal_snapshot_tampering_stops_resumption(api, tmp_path):
    root = initialize(api, tmp_path, [source()])
    copies = list((root / "inputs").glob("*.jsonl"))
    assert copies
    source_copy = next(path for path in copies if "source" in path.name)
    source_copy.write_text(source_copy.read_text() + "\n")
    with pytest.raises(ValueError):
        api.prepare_batch(root, size=1)


def test_csv_formula_safety_does_not_change_canonical_caption(api, tmp_path):
    text = '=HYPERLINK("fixture") #PhoneTips'
    row = source(existing=features(), caption=text)
    root = initialize(api, tmp_path, [row])
    result = exported_rows(api, root)[0]
    assert result["caption"] == text
    csv_content = (root / "current" / "annotations.csv").read_text(encoding="utf-8-sig")
    exported = list(csv.DictReader(io.StringIO(csv_content)))
    assert exported[0]["caption"] == "'" + text
    assert result["hashtags"] == ["#PhoneTips"]


@pytest.mark.parametrize(
    "metadata_updates",
    [
        {"source_name": "brandbridge-freeze:v1"},
        {"container": "freeze"},
        {"user": "postgres"},
        {"transaction_read_only": False},
        {"reserved_caption_contents_exported": True},
        {"unknown_creator_roles": 1},
        {"pool_posts": 999},
        {"membership_safety": {"protected_links": 1, "orphan_posts": 0}},
        {"membership_safety": {"protected_links": 0, "orphan_posts": 1}},
    ],
)
def test_source_requires_positive_v2_read_only_membership_proof(api, tmp_path, metadata_updates):
    rows = [source()]
    source_path = write_jsonl(tmp_path / "fixture-source.jsonl", rows)
    metadata = {
        "status": "exported",
        "source_name": "brandbridge-freeze:v2",
        "container": "freeze_v2",
        "user": "trainer",
        "database": "brandbridge",
        "transaction_read_only": True,
        "membership_safety": {"protected_links": 0, "orphan_posts": 0},
        "unknown_creator_roles": 0,
        "pool_posts": 1,
        "reserved_caption_contents_exported": False,
    } | metadata_updates
    Path(str(source_path) + ".metadata.json").write_text(json.dumps(metadata))
    with pytest.raises(ValueError):
        api.init_workspace(tmp_path / "invalid-workspace", source_path)


def test_uncertain_case_after_first_five_clear_rows_also_requires_review(api, tmp_path):
    root = initialize(api, tmp_path, [source(number=i) for i in range(6)])
    batch = api.prepare_batch(root, size=6)
    inputs = read_jsonl(batch["input_path"])
    selected = {row["caption_id"] for row in inputs[:5]}
    labels, review, _ = batch_files(
        api,
        tmp_path,
        batch,
        changes={5: {
            "language_confidence": "medium",
            "review_note": "Fixture uncertainty requires independent semantic review.",
        }},
        reviewed_ids=selected,
    )
    with pytest.raises(ValueError):
        api.complete_batch(root, batch["batch_id"], labels, review)
    assert api.status(root)["rows_complete"] == 0


def test_same_caption_at_another_id_is_not_automatically_semantically_reused(api, tmp_path):
    first = source()
    second = source(number=1, caption=first["caption"])
    reuse = {
        "caption_id": first["caption_id"],
        "creator_id": first["creator_id"],
        "caption_sha256": first["caption_sha256"],
        "annotation_status": "complete",
        "features": features(),
    }
    root = initialize(api, tmp_path, [first, second], [reuse])
    results = {row["caption_id"]: row for row in exported_rows(api, root)}
    assert results[first["caption_id"]]["annotation_status"] == "complete"
    assert results[second["caption_id"]]["annotation_status"] == "pending"
    assert api.status(root)["remaining_rows"] == 1


def test_categorized_scope_defers_initially_category_missing_rows_even_with_reuse(api, tmp_path):
    categorized = source(existing={"category": "tech"})
    deferred = source(number=1)
    reuse = {
        "caption_id": deferred["caption_id"],
        "creator_id": deferred["creator_id"],
        "caption_sha256": deferred["caption_sha256"],
        "annotation_status": "complete",
        "features": features(),
    }
    root = initialize(api, tmp_path, [categorized, deferred], [reuse], scope="categorized")
    batch = api.prepare_batch(root, size=500)
    inputs = read_jsonl(batch["input_path"])
    assert [row["caption_id"] for row in inputs] == [categorized["caption_id"]]
    assert "category" not in inputs[0]["needed_fields"]
    results = {row["caption_id"]: row for row in exported_rows(api, root)}
    assert results[deferred["caption_id"]]["annotation_status"] == "deferred"
    assert not any(
        value == "reused_v1_ai"
        for value in results[deferred["caption_id"]]["field_sources"].values()
    )
    assert results[categorized["caption_id"]]["features"]["category"] == "tech"
    assert api.status(root)["remaining_rows"] == 1


def test_categorized_scope_preserves_existing_category_after_delta_completion(api, tmp_path):
    row = source(existing={"category": "food"})
    root = initialize(api, tmp_path, [row], scope="categorized")
    batch = api.prepare_batch(root, size=1)
    labels, review, _ = batch_files(api, tmp_path, batch)
    api.complete_batch(root, batch["batch_id"], labels, review)
    result = exported_rows(api, root)[0]
    assert result["features"]["category"] == "food"
    assert result["field_sources"]["category"] == "v2_existing_assumed_correct"
    assert api.status(root)["rows_complete"] == 1


def test_authored_unclear_outcome_resolves_optional_blanks_without_fake_labels(api, tmp_path):
    row = source(caption="✨")
    root = initialize(api, tmp_path, [row])
    batch = api.prepare_batch(root, size=1)
    unclear = {
        "category": "unclear",
        "subcategory": "",
        "topics": [],
        "style": "unclear",
        "purpose": "unclear",
        "intended_audience": "Not stated",
        "language": "unclear",
        "language_detail": "",
    }
    labels, review, _ = batch_files(
        api,
        tmp_path,
        batch,
        changes={0: {
            "features": unclear,
            "category_confidence": "low",
            "language_confidence": "low",
            "review_note": "Emoji-only fixture lacks sufficient subject or language context.",
        }},
    )
    api.complete_batch(root, batch["batch_id"], labels, review)
    result = exported_rows(api, root)[0]
    assert result["features"] == unclear
    assert api.status(root)["remaining_rows"] == 0
    assert set(result["field_sources"].values()) == {"v2_ai_missing"}


def test_blank_authored_topic_cannot_complete_supported_category(api, tmp_path):
    row = source(existing=features() | {"topics": None})
    root = initialize(api, tmp_path, [row])
    batch = api.prepare_batch(root, size=1)
    labels, review, _ = batch_files(
        api, tmp_path, batch, changes={0: {"features": {"topics": []}}}
    )
    with pytest.raises(ValueError):
        api.complete_batch(root, batch["batch_id"], labels, review)
    assert api.status(root)["remaining_rows"] == 1


@pytest.mark.parametrize("relative", ["guides/annotation_guide.json", "guides/taxonomy.json", "inputs/reuse.jsonl"])
def test_preserved_guides_and_reuse_cannot_change_silently(api, tmp_path, relative):
    root = initialize(api, tmp_path, [source()])
    path = root / relative
    path.write_text(path.read_text() + "\n")
    with pytest.raises(ValueError):
        api.status(root)


def test_interrupted_completion_remains_pending_and_can_resume(api, tmp_path, monkeypatch):
    root = initialize(api, tmp_path, [source()])
    batch = api.prepare_batch(root, size=1)
    labels, review, _ = batch_files(api, tmp_path, batch)
    original_rename = Path.rename

    def interrupted_rename(path, target):
        if path.name.startswith(".pending_completion_"):
            raise OSError("Fixture interruption before completion publication")
        return original_rename(path, target)

    with monkeypatch.context() as context:
        context.setattr(Path, "rename", interrupted_rename)
        with pytest.raises(OSError, match="Fixture interruption"):
            api.complete_batch(root, batch["batch_id"], labels, review)
    assert api.status(root)["rows_complete"] == 0
    assert api.status(root)["remaining_rows"] == 1
    api.complete_batch(root, batch["batch_id"], labels, review)
    assert api.status(root)["rows_complete"] == 1


def test_interrupted_export_can_restore_previous_view_and_resume(api, tmp_path, monkeypatch):
    root = initialize(api, tmp_path, [source(existing=features())])
    before = exported_rows(api, root)
    original_rename = Path.rename

    def interrupted_rename(path, target):
        if path.name.startswith(".pending_export_") and Path(target).name == "current":
            raise OSError("Fixture interruption before export publication")
        return original_rename(path, target)

    with monkeypatch.context() as context:
        context.setattr(Path, "rename", interrupted_rename)
        with pytest.raises(OSError, match="Fixture interruption"):
            api.export_workspace(root)
    assert api.status(root)["rows_complete"] == 1
    assert exported_rows(api, root) == before


def test_modified_current_export_is_preserved_and_refresh_refused(api, tmp_path):
    root = initialize(api, tmp_path, [source(existing=features())])
    exported_rows(api, root)
    path = root / "current" / "annotations.csv"
    edited = path.read_bytes() + b"\nmanual edit fixture\n"
    path.write_bytes(edited)
    with pytest.raises(ValueError):
        api.export_workspace(root)
    assert path.read_bytes() == edited


@pytest.mark.parametrize(
    ("confidence", "note", "allowed"),
    [
        ("low", "The preserved category is retained, but this caption has no supported specific topic.", True),
        ("high", "No specific topic is supported by this caption despite the preserved source category.", False),
        ("low", "", False),
        ("low", "Too vague.", False),
    ],
)
def test_preserved_category_can_retain_no_topic_only_with_explicit_low_confidence_explanation(
    api, tmp_path, confidence, note, allowed
):
    row = source(existing=features() | {"category": "abstract", "topics": None}, caption="✨")
    root = initialize(api, tmp_path, [row], scope="categorized")
    batch = api.prepare_batch(root, size=1)
    labels, review, _ = batch_files(
        api,
        tmp_path,
        batch,
        changes={0: {
            "features": {"topics": []},
            "category_confidence": confidence,
            "review_note": note,
        }},
    )
    if not allowed:
        with pytest.raises(ValueError):
            api.complete_batch(root, batch["batch_id"], labels, review)
        assert api.status(root)["remaining_rows"] == 1
    else:
        api.complete_batch(root, batch["batch_id"], labels, review)
        result = exported_rows(api, root)[0]
        assert result["features"]["category"] == "abstract"
        assert result["features"]["topics"] == []
        assert result["field_sources"]["topics"] == "v2_ai_missing"
        assert result["field_sources"]["category"] == "v2_existing_assumed_correct"
        assert api.status(root)["remaining_rows"] == 0


def test_seventy_five_hundred_default_keeps_categories_and_pending_tail(api, tmp_path):
    rows = [source(number=i, existing={"category": "tech"}) for i in range(7501)]
    root = initialize(api, tmp_path, rows, scope="categorized")
    batch = api.prepare_batch(root)
    inputs = read_jsonl(batch["input_path"])
    assert len(inputs) == 7500
    assert len({row["caption_id"] for row in inputs}) == 7500
    assert all("category" not in row["needed_fields"] for row in inputs)
    assert batch["allocation_policy"] == "public_first_creator_round_robin_7500"
    assert batch["batch_size_requested"] == 7500
    assert api.status(root)["remaining_rows"] == 7501
    assert api.prepare_batch(root)["batch_id"] == batch["batch_id"]


@pytest.mark.parametrize("size", [500, 2000, 5000])
def test_existing_allocation_resumes_under_new_7500_default(api, tmp_path, size):
    rows = [source(number=i, existing={"category": "tech"}) for i in range(size + 1)]
    root = initialize(api, tmp_path, rows, scope="categorized")
    previous = api.prepare_batch(root, size=size)
    resumed = api.prepare_batch(root)
    assert resumed["batch_id"] == previous["batch_id"]
    assert len(read_jsonl(resumed["input_path"])) == size


@pytest.mark.parametrize("size", [0, -1, 7501, True, 1.5])
def test_batch_size_outside_updated_boundaries_rejected(api, tmp_path, size):
    with pytest.raises(ValueError, match="between 1 and 7500"):
        api.prepare_batch(tmp_path / "unused", size=size)
