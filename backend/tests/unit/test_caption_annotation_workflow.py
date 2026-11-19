"""Fixture-only safety checks for the offline direct-Codex annotation workflow."""

from __future__ import annotations

import csv
import io
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.ml.training.caption_annotation.contracts import (
    caption_hash,
    csv_text,
    extract_hashtags,
    file_hash,
    validate_annotation,
    validate_source_metadata,
    validate_source_record,
)
from app.ml.training.caption_annotation.workspace import (
    complete_batch,
    init_workspace,
    merge,
    prepare_batch,
    register_snapshot,
    status,
)
from app.repositories import caption_annotation_repo


def record(number: int, *, platform: str = "YOUTUBE", provenance="PUBLIC_OBSERVABLE"):
    """One synthetic fixture; UUIDs carry no external account information."""
    return {
        "caption_id": str(UUID(int=number + 1)),
        "creator_id": str(UUID(int=10_000 + number % 10)),
        "identity_group": str(UUID(int=20_000 + number % 10)),
        "caption": f"Phone setting tip {number}. सीखें #हिंदी #PhoneTips",
        "platform": platform,
        "data_provenance": provenance,
        "creator_role": "pool",
        "existing_category": "tech",
        "existing_topic": "Fixture source label; never an annotation hint",
    }


def metadata():
    return {
        "status": "exported",
        "user": "trainer",
        "database": "brandbridge",
        "transaction_read_only": True,
        "read_only_proof": {
            "user": "trainer",
            "database": "brandbridge",
            "transaction_read_only": "on",
        },
        "membership_safety": {"protected_links": 0, "orphan_posts": 0},
        "source_name": "fixture-frozen-source",
    }


def annotation(source, **updates):
    result = {
        "caption_id": source["caption_id"],
        "caption_sha256": caption_hash(source["caption"]),
        "guide_version": "v1",
        "category": "technology_gaming",
        "subcategory": "Phone settings",
        "new_category_candidate": "",
        "topics": ["Phone settings"],
        "style": "instructional",
        "purpose": "teach",
        "intended_audience": "Smartphone users",
        "language": "hinglish",
        "language_detail": "English and Hindi",
        "category_confidence": "high",
        "language_confidence": "high",
        "review_note": "",
        "evidence": source["caption"][:70],
    }
    result.update(updates)
    return result


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text().split("\n") if line]


def batch_rows(root, batch):
    return read_jsonl(root / "batches" / batch["batch_id"] / "input.jsonl")


def labels_file(tmp_path, sources, *, name="authored.jsonl"):
    file = tmp_path / name
    file.write_text(
        "".join(json.dumps(annotation(r), ensure_ascii=False) + "\n" for r in sources),
        encoding="utf-8",
    )
    return file


@pytest.fixture
def records():
    instagram = [record(i, platform="INSTAGRAM") for i in range(30)]
    youtube = [record(i) for i in range(30, 60)]
    synthetic = [record(i, platform="INSTAGRAM", provenance="SYNTHETIC") for i in range(60, 65)]
    return instagram + youtube + synthetic


@pytest.fixture
def fresh_workspace(tmp_path, records):
    root = tmp_path / "annotation-workspace"
    init_workspace(root)
    register_snapshot(root, records, metadata())
    return root


@pytest.fixture
def workspace(fresh_workspace, tmp_path):
    calibration = prepare_batch(fresh_workspace, calibration=True)
    complete_batch(
        fresh_workspace,
        calibration["batch_id"],
        labels_file(tmp_path, batch_rows(fresh_workspace, calibration), name="calibration.jsonl"),
    )
    return fresh_workspace


@pytest.mark.parametrize("role", ["test_only", "unknown", "", None])
def test_source_contract_refuses_non_pool_membership(role):
    source = record(0)
    source["creator_role"] = role
    with pytest.raises(ValueError):
        validate_source_record(source)


def test_hashtags_preserve_devanagari_marks_occurrences_and_exclude_url_fragments():
    assert extract_hashtags(
        "#हिंदी #योगाभ्यास फिर #हिंदी #PhoneTips https://example.test/page#not_a_caption_tag"
    ) == [
        "#हिंदी",
        "#योगाभ्यास",
        "#हिंदी",
        "#PhoneTips",
    ]


def test_csv_quotes_multiline_unicode_and_neutralises_spreadsheet_formulas():
    text = csv_text(
        [
            {"caption_id": "one", "caption": "हिंदी\ncaption, with commas"},
            {"caption_id": "two", "caption": '=HYPERLINK("fixture")'},
        ],
        ["caption_id", "caption"],
    )
    values = list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    assert values[0]["caption"] == "हिंदी\ncaption, with commas"
    assert values[1]["caption"].startswith("'=")


@pytest.mark.parametrize(
    "updates",
    [
        {"caption_id": "another-id"},
        {"caption_sha256": "0" * 64},
        {"guide_version": "unregistered"},
        {"category": "invented_category"},
        {"language": "guessed"},
        {"category_confidence": "100%"},
        {"evidence": "Text not present in this caption"},
        {"human_review_status": "reviewed"},
    ],
)
def test_annotation_contract_rejects_wrong_identity_or_unsupported_claims(updates):
    source = record(0)
    with pytest.raises(ValueError):
        validate_annotation(annotation(source, **updates), source)


def test_unclear_is_completed_judgement_and_does_not_require_invented_topics():
    source = record(0)
    result = validate_annotation(
        annotation(
            source,
            category="unclear",
            subcategory="",
            topics=[],
            category_confidence="low",
            review_note="Insufficient context for a reliable subject.",
        ),
        source,
    )
    assert result["category"] == "unclear"


@pytest.mark.parametrize(
    "updates",
    [
        {"database": "application-database"},
        {"user": "postgres"},
        {"transaction_read_only": False},
        {"transaction_read_only": "true"},
        {"membership_safety": {}},
        {"membership_safety": {"protected_links": False, "orphan_posts": 0}},
        {"unknown_creator_roles": 1},
    ],
)
def test_source_metadata_requires_positive_trainer_and_membership_proof(updates):
    proof = metadata()
    proof.update(updates)
    with pytest.raises(ValueError):
        validate_source_metadata(proof)


@pytest.mark.parametrize(
    "updates",
    [
        {"category": "other", "new_category_candidate": "", "review_note": "Missing subject"},
        {"category": "unclear", "subcategory": "Invented detail", "category_confidence": "low"},
        {"language": "other", "language_detail": ""},
        {"language": "unclear", "language_confidence": "high"},
        {"topics": []},
        {"topics": ["One", "One"]},
        {"category_confidence": "medium", "review_note": ""},
    ],
)
def test_semantic_contract_keeps_unknowns_and_new_category_candidates_explicit(updates):
    source = record(0)
    with pytest.raises(ValueError):
        validate_annotation(annotation(source, **updates), source)


@pytest.mark.parametrize("unsafe", ["protected_links", "orphan_posts"])
def test_snapshot_refuses_unsafe_membership_before_recording_inputs(tmp_path, unsafe):
    root = tmp_path / "workspace"
    init_workspace(root)
    proof = metadata()
    proof["membership_safety"][unsafe] = 1
    with pytest.raises(ValueError):
        register_snapshot(root, [record(0)], proof)
    assert not (root / "inputs" / "pool_v1" / "manifest.json").exists()


def test_snapshot_rejects_reserved_records_and_modified_repeat_import(tmp_path):
    root = tmp_path / "workspace"
    init_workspace(root)
    protected = record(0)
    protected["creator_role"] = "test_only"
    with pytest.raises(ValueError):
        register_snapshot(root, [protected], metadata())
    register_snapshot(root, [record(0)], metadata())
    changed = record(0)
    changed["caption"] = "Modified fixture content"
    with pytest.raises(ValueError):
        register_snapshot(root, [changed], metadata())


def test_snapshot_roundtrip_preserves_unicode_separators_and_inert_caption_text(tmp_path):
    root = tmp_path / "workspace"
    init_workspace(root)
    source = record(0)
    source["caption"] = "पहली पंक्ति\nदूसरी\u2028तीसरी\u2029</script><img src=x>"
    register_snapshot(root, [source], metadata())
    restored = read_jsonl(root / "inputs" / "pool_v1" / "records.jsonl")
    assert len(restored) == 1
    assert restored[0]["caption"] == source["caption"]


def test_init_and_identical_snapshot_import_are_idempotent(workspace, records):
    before = (workspace / "inputs" / "pool_v1" / "records.jsonl").read_bytes()
    init_workspace(workspace)
    register_snapshot(workspace, records, metadata())
    assert (workspace / "inputs" / "pool_v1" / "records.jsonl").read_bytes() == before


def test_calibration_has_25_per_platform_and_blinds_metadata(fresh_workspace, records):
    batch = prepare_batch(fresh_workspace, calibration=True)
    rows = batch_rows(fresh_workspace, batch)
    lookup = {r["caption_id"]: r for r in records}
    assert len(rows) == 50
    platforms = [lookup[r["caption_id"]]["platform"] for r in rows]
    assert platforms.count("INSTAGRAM") == platforms.count("YOUTUBE") == 25
    assert all(lookup[r["caption_id"]]["data_provenance"] == "PUBLIC_OBSERVABLE" for r in rows)
    assert all(set(r) == {"caption_id", "caption", "caption_sha256", "guide_version"} for r in rows)
    assert all(r["caption"] == lookup[r["caption_id"]]["caption"] for r in rows)


def test_regular_batch_waits_for_completed_calibration(fresh_workspace):
    with pytest.raises(ValueError):
        prepare_batch(fresh_workspace, size=10)


def test_only_one_active_batch_can_be_allocated(workspace):
    first = prepare_batch(workspace, size=10)
    assert prepare_batch(workspace, size=10) == first
    with pytest.raises(ValueError):
        prepare_batch(workspace, size=11)
    assert len(batch_rows(workspace, first)) == 10


@pytest.mark.parametrize("case", ["missing", "duplicate", "unexpected", "wrong_hash"])
def test_completion_requires_exact_caption_coverage(workspace, tmp_path, case):
    batch = prepare_batch(workspace, size=10)
    rows = batch_rows(workspace, batch)
    labels = [annotation(r) for r in rows]
    if case == "missing":
        labels.pop()
    elif case == "duplicate":
        labels[-1] = deepcopy(labels[0])
    elif case == "unexpected":
        labels[-1]["caption_id"] = str(UUID(int=999_999))
    else:
        labels[-1]["caption_sha256"] = "0" * 64
    file = tmp_path / f"{case}.jsonl"
    file.write_text("".join(json.dumps(row) + "\n" for row in labels))
    with pytest.raises(ValueError):
        complete_batch(workspace, batch["batch_id"], file)
    assert not (workspace / "batches" / batch["batch_id"] / "completion.json").exists()


def test_completed_ids_are_not_allocated_again(workspace, tmp_path):
    first = prepare_batch(workspace, size=10)
    first_rows = batch_rows(workspace, first)
    complete_batch(workspace, first["batch_id"], labels_file(tmp_path, first_rows))
    second = prepare_batch(workspace, size=10)
    second_rows = batch_rows(workspace, second)
    assert {r["caption_id"] for r in first_rows}.isdisjoint(r["caption_id"] for r in second_rows)


@pytest.mark.parametrize("kind", ["source", "guide", "batch_input"])
def test_tampering_is_detected_before_completion(workspace, tmp_path, kind):
    batch = prepare_batch(workspace, size=10)
    rows = batch_rows(workspace, batch)
    file = labels_file(tmp_path, rows)
    if kind == "source":
        target = workspace / "inputs" / "pool_v1" / "records.jsonl"
    elif kind == "guide":
        target = workspace / "guides" / "v1" / "annotation_guide.json"
    else:
        target = workspace / "batches" / batch["batch_id"] / "input.jsonl"
    target.write_text(target.read_text() + "\n", encoding="utf-8")
    with pytest.raises(ValueError):
        complete_batch(workspace, batch["batch_id"], file)


def test_selection_is_reproducible_and_spreads_creator_work(tmp_path):
    sources = [record(i, platform="INSTAGRAM") for i in range(30)]
    sources += [record(i) for i in range(30, 60)]
    selected = []
    for name in ["first", "second"]:
        root = tmp_path / name
        init_workspace(root)
        register_snapshot(root, sources, metadata())
        selected.append(batch_rows(root, prepare_batch(root, calibration=True, seed=42)))
    assert [r["caption_id"] for r in selected[0]] == [r["caption_id"] for r in selected[1]]
    lookup = {r["caption_id"]: r for r in sources}
    assert len({lookup[r["caption_id"]]["creator_id"] for r in selected[0]}) == 10


def test_partial_merge_never_claims_all_rows_complete_or_human_reviewed(workspace, tmp_path):
    batch = prepare_batch(workspace, size=10)
    complete_batch(
        workspace, batch["batch_id"], labels_file(tmp_path, batch_rows(workspace, batch))
    )
    progress = status(workspace)
    assert progress["source_total"] == 65
    assert progress["current_complete"] == 60
    assert progress["remaining"] == 5
    result = merge(workspace)
    directory = Path(result["output_directory"])
    rows = list(
        csv.DictReader((directory / "annotations.csv").open(encoding="utf-8-sig", newline=""))
    )
    assert len(rows) == 60
    assert all(r["human_review_status"] == "not_reviewed" for r in rows)
    assert all(r["caption"] for r in rows)
    assert status(workspace)["remaining"] == 5


def test_legacy_drafts_are_preserved_but_not_current_guide_completions(tmp_path, records):
    legacy = tmp_path / "legacy-source"
    legacy.mkdir()
    legacy_ids = {records[0]["caption_id"], records[30]["caption_id"]}
    payload = [
        {
            "post_id": r["caption_id"],
            "creator_id": r["creator_id"],
            "caption": r["caption"],
            "data_provenance": r["data_provenance"],
            "creator_role": "pool",
            "annotation": {"category": "tech", "human_review_status": "not_reviewed"},
        }
        for r in records
        if r["caption_id"] in legacy_ids
    ]
    original = json.dumps(payload, ensure_ascii=False).encode()
    (legacy / "annotated_captions.json").write_bytes(original)
    root = tmp_path / "workspace"
    init_workspace(root, legacy_dir=legacy)
    register_snapshot(root, records, metadata())
    progress = status(root)
    assert progress["current_complete"] == 0
    assert progress["legacy_pending"] == 2
    batch = prepare_batch(root, calibration=True)
    assert legacy_ids.isdisjoint(r["caption_id"] for r in batch_rows(root, batch))
    assert (root / "legacy" / "v1_2000" / "annotated_captions.json").read_bytes() == original


def test_legacy_import_refuses_reserved_caption_data(tmp_path):
    legacy = tmp_path / "legacy-source"
    legacy.mkdir()
    protected = record(0)
    protected["post_id"] = protected.pop("caption_id")
    protected["creator_role"] = "test_only"
    (legacy / "annotated_captions.json").write_text(json.dumps([protected]), encoding="utf-8")
    with pytest.raises(ValueError):
        init_workspace(tmp_path / "workspace", legacy_dir=legacy)


@pytest.mark.parametrize(
    "updates",
    [
        {"membership_safety": {"protected_links": 1, "orphan_posts": 0}},
        {"membership_safety": {"protected_links": 0, "orphan_posts": 1}},
        {"transaction_read_only": False},
        {"user": "postgres"},
        {"database": "application_database"},
        {"unknown_creator_roles": 1},
        {"required_columns": []},
    ],
)
def test_docker_reader_stops_at_failed_preflight_before_any_caption_read(monkeypatch, updates):
    proof = {
        **metadata(),
        "pool_posts": 1,
        "reserved_posts_counted_only": 10,
        "required_columns": sorted(caption_annotation_repo.REQUIRED_COLUMNS),
    }
    proof.update(updates)
    calls = []

    def query(sql):
        calls.append(sql)
        if sql != caption_annotation_repo.PREFLIGHT_QUERY:
            pytest.fail("Caption query must not run after failed preflight")
        return [proof]

    def no_subprocess(*args, **kwargs):
        pytest.fail("Docker subprocess must not run after failed preflight")

    monkeypatch.setattr(caption_annotation_repo, "_query", query)
    monkeypatch.setattr(caption_annotation_repo.subprocess, "run", no_subprocess)
    with pytest.raises(ValueError):
        caption_annotation_repo.read_pool_from_docker()
    assert calls == [caption_annotation_repo.PREFLIGHT_QUERY]


def test_docker_reader_uses_only_verified_frozen_pool_and_preserves_full_caption(monkeypatch):
    source = record(0)
    source["caption"] = "पहली\u2028दूसरी\u2029line\n#हिंदी"
    proof = {
        **metadata(),
        "pool_posts": 1,
        "reserved_posts_counted_only": 10,
        "required_columns": sorted(caption_annotation_repo.REQUIRED_COLUMNS),
    }
    queries = []

    def query(sql):
        queries.append(sql)
        return [proof] if sql == caption_annotation_repo.PREFLIGHT_QUERY else [source]

    def docker_identity(args, **kwargs):
        assert args[:2] == ["docker", "inspect"]
        assert args[-1] == "freeze"
        return SimpleNamespace(
            stdout="sha256:" + "a" * 64 if args[3] == "{{.Image}}" else "brandbridge-freeze:v1"
        )

    monkeypatch.setattr(caption_annotation_repo, "_query", query)
    monkeypatch.setattr(caption_annotation_repo.subprocess, "run", docker_identity)
    rows, identity = caption_annotation_repo.read_pool_from_docker()
    assert len(queries) == 2 and queries[0] == caption_annotation_repo.PREFLIGHT_QUERY
    assert "WHERE r.role='pool'" in queries[1]
    assert "protected.role='test_only'" in queries[1]
    assert rows[0]["caption"] == source["caption"]
    assert rows[0]["creator_role"] == "pool"
    assert identity["reserved_caption_contents_exported"] is False


def test_docker_jsonl_reader_uses_lf_and_explicit_read_only_trainer(monkeypatch):
    payload = {"caption": "one\u2028two\u2029three\n#हिंदी"}
    calls = []

    def subprocess_result(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(stdout=json.dumps(payload, ensure_ascii=False) + "\n")

    monkeypatch.setattr(caption_annotation_repo.subprocess, "run", subprocess_result)
    result = caption_annotation_repo._query("SELECT fixture")
    assert result == [payload]
    args = calls[0]
    assert args[:3] == ["docker", "exec", "-e"]
    assert "default_transaction_read_only=on" in args[3]
    assert args[args.index("-U") + 1] == "trainer"
    assert args[args.index("-d") + 1] == "brandbridge"
    assert args[-1] == "BEGIN READ ONLY; SELECT fixture; ROLLBACK;"


def test_rolling_exports_update_coverage_and_preserve_immutable_history(workspace, tmp_path):
    archive = merge(workspace)
    archive_csv = Path(archive["output_directory"]) / "annotations.csv"
    archive_digest = file_hash(archive_csv)
    first = merge(workspace, rolling=True)
    batch = prepare_batch(workspace, size=10)
    complete_batch(
        workspace, batch["batch_id"], labels_file(tmp_path, batch_rows(workspace, batch))
    )
    second = merge(workspace, rolling=True)
    assert first["output_directory"] == second["output_directory"]
    assert (first["completed_rows"], second["completed_rows"]) == (50, 60)
    assert second["pending_rows"] == 5
    assert second["export_kind"] == "refreshable_current"
    assert file_hash(archive_csv) == archive_digest
    folders = [p for p in (workspace / "combined").iterdir() if not p.name.startswith(".")]
    assert len(folders) == 2  # one preserved historical export plus one current view


@pytest.mark.parametrize("modification", ["edited_csv", "unrelated_file", "wrong_snapshot"])
def test_rolling_export_refuses_to_overwrite_user_changes(workspace, modification):
    report = merge(workspace, rolling=True)
    folder = Path(report["output_directory"])
    if modification == "edited_csv":
        file = folder / "annotations.csv"
        file.write_text("My human corrections must survive")
    elif modification == "unrelated_file":
        file = folder / "my_notes.txt"
        file.write_text("Private reviewer notes")
    else:
        file = folder / ".derived_export.json"
        marker = json.loads(file.read_text())
        marker["snapshot_sha256"] = "another-source"
        file.write_text(json.dumps(marker))
    original = file.read_bytes()
    with pytest.raises(ValueError):
        merge(workspace, rolling=True)
    assert file.read_bytes() == original


def test_rolling_export_recovers_interrupted_known_file_replacements(
    workspace, tmp_path, monkeypatch
):
    from app.ml.training.caption_annotation import workspace as module

    merge(workspace, rolling=True)
    batch = prepare_batch(workspace, size=10)
    complete_batch(
        workspace, batch["batch_id"], labels_file(tmp_path, batch_rows(workspace, batch))
    )
    original = module.os.replace

    def interrupted(source, destination):
        if Path(source).name == "annotations.jsonl":
            raise OSError("Fixture interruption after the CSV was replaced")
        return original(source, destination)

    monkeypatch.setattr(module.os, "replace", interrupted)
    with pytest.raises(OSError, match="Fixture interruption"):
        merge(workspace, rolling=True)
    marker = json.loads((workspace / "combined/current/.derived_export.json").read_text())
    assert marker["state"] == "writing"
    monkeypatch.setattr(module.os, "replace", original)
    report = merge(workspace, rolling=True)
    assert report["completed_rows"] == 60
    assert (
        json.loads((workspace / "combined/current/.derived_export.json").read_text())["state"]
        == "committed"
    )
    for name, digest in report["files"].items():
        assert file_hash(workspace / "combined/current" / name) == digest
