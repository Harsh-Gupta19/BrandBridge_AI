"""Reading pages must preserve safe display, provenance and separate human review."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest
from test_caption_annotation_workflow import annotation, batch_rows, metadata, record

from app.ml.training.caption_annotation.contracts import file_hash
from app.ml.training.caption_annotation.reporting import publish_review
from app.ml.training.caption_annotation.workspace import (
    complete_batch,
    init_workspace,
    prepare_batch,
    register_snapshot,
)


@pytest.fixture
def review_input(tmp_path):
    root = tmp_path / "private"
    init_workspace(root)
    rows = [record(i, platform="INSTAGRAM" if i < 25 else "YOUTUBE") for i in range(50)]
    for row in rows:
        row["caption"] += '\n<script>alert("fixture")</script> #हिंदी'
    register_snapshot(root, rows, metadata())
    batch = prepare_batch(root, calibration=True)
    sources = batch_rows(root, batch)
    labels = [annotation(row) for row in sources]
    labels[-1].update(category_confidence="medium", review_note="Fixture uncertain subject")
    authored = tmp_path / "labels.jsonl"
    authored.write_text("\n".join(json.dumps(row) for row in labels), encoding="utf-8")
    review = {
        "batch_id": batch["batch_id"],
        "review_type": "AI_consistency_review",
        "notes": "Fixture AI check, not a human review",
        "rows": [
            {
                "caption_id": row["caption_id"],
                "decision": "retain",
                "note": "Checked fixture subject and language",
            }
            for row in labels
        ],
    }
    quality = tmp_path / "quality.json"
    quality.write_text(json.dumps(review), encoding="utf-8")
    return root, batch, authored, quality, review


def test_reading_page_escapes_caption_html_and_separates_blank_human_fields(review_input):
    root, batch, authored, quality, _ = review_input
    complete_batch(root, batch["batch_id"], authored)
    completion_hash = file_hash(root / "batches" / batch["batch_id"] / "completion.json")
    report = publish_review(root, batch["batch_id"], quality)
    folder = Path(report["output_directory"])
    page = (folder / "index.html").read_text()
    assert '<script>alert("fixture")</script>' not in page
    assert "&lt;script&gt;alert(&quot;fixture&quot;)&lt;/script&gt;" in page
    assert "#हिंदी" in page
    assert "not human-reviewed" in page
    guide = (folder / "guide.html").read_text()
    assert "Food and Cooking" in guide and "Parenting and Child Development" in guide
    assert "Boundary:" in guide and "Language rules" in guide
    human = list(
        csv.DictReader(
            io.StringIO((folder / "human_review_template.csv").read_text(encoding="utf-8-sig"))
        )
    )
    assert len(human) == 50
    assert all(row["human_category"] == row["human_review_status"] == "" for row in human)
    assert all(row["caption_sha256"] and row["guide_version"] == "v1" for row in human)
    assert file_hash(root / "batches" / batch["batch_id"] / "completion.json") == completion_hash
    assert "50" in (root / "START_HERE.html").read_text()
    audit = json.loads((Path(report["implementation"]["directory"]) / "record.json").read_text())
    assert "scripts/annotate_caption_batches.py" in audit["code_sha256"]
    assert not any(".env" in name for name in audit["code_sha256"])
    for name, digest in report["files"].items():
        assert file_hash(folder / name) == digest


def test_incomplete_batch_cannot_publish_a_reading_page(review_input):
    root, batch, _, quality, _ = review_input
    with pytest.raises(ValueError, match="completed"):
        publish_review(root, batch["batch_id"], quality)
    assert not (root / "START_HERE.html").exists()


@pytest.mark.parametrize("missing", ["uncertain", "clear_sample"])
def test_quality_review_requires_all_uncertain_and_clear_sample(review_input, missing):
    root, batch, authored, quality, review = review_input
    complete_batch(root, batch["batch_id"], authored)
    review["rows"].pop(-1 if missing == "uncertain" else 0)
    quality.write_text(json.dumps(review))
    with pytest.raises(ValueError, match="every uncertain"):
        publish_review(root, batch["batch_id"], quality)
    assert not list((root / "reviews").iterdir())


@pytest.mark.parametrize("mutation", ["human_claim", "duplicate", "wrong_batch"])
def test_quality_review_refuses_false_human_claims_and_invalid_identity(review_input, mutation):
    root, batch, authored, quality, review = review_input
    complete_batch(root, batch["batch_id"], authored)
    if mutation == "human_claim":
        review["review_type"] = "human_review"
    elif mutation == "duplicate":
        review["rows"].append(review["rows"][0])
    else:
        review["batch_id"] = "wrong_batch"
    quality.write_text(json.dumps(review))
    with pytest.raises(ValueError):
        publish_review(root, batch["batch_id"], quality)


def test_republication_keeps_old_review_and_updates_only_navigation(review_input):
    root, batch, authored, quality, _ = review_input
    complete_batch(root, batch["batch_id"], authored)
    first = publish_review(root, batch["batch_id"], quality)
    old_page = Path(first["output_directory"]) / "index.html"
    digest = file_hash(old_page)
    second = publish_review(root, batch["batch_id"], quality)
    assert first["output_directory"] != second["output_directory"]
    assert file_hash(old_page) == digest
    assert Path(second["output_directory"]).name in (root / "START_HERE.html").read_text()
