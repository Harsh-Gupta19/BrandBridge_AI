"""Small saved-output fixtures only; no model imports, inference or source databases."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.ml.inference.category_files import file_hash
from app.ml.inference.category_review.core import (
    ANNOTATION_FIELDS,
    ROOT,
    annotations,
    definitions,
    generate,
    load_source,
    read_csv,
)
from app.ml.inference.colab_batch.persistence import commit_chunk, json_verified


def write_csv(path, records):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)


@pytest.fixture
def saved(tmp_path):
    source = tmp_path / "captions.csv"
    captions = [
        "Lifestyle morning ✨",
        "Painting with colours",
        "Food or nutrition?",
        "No caption context",
        "=1+1\nआज की शुरुआत 💪",
        "Unreviewed text",
    ]
    write_csv(
        source,
        [
            {
                "post_id": str(i),
                "caption": c,
                "provenance": "SYNTHETIC",
                "database_category": "unverified",
            }
            for i, c in enumerate(captions)
        ],
    )
    sha = file_hash(source)
    inputs = [
        {
            "row_id": f"{sha}:{i}",
            "row_position": i,
            "supplied_id": str(i),
            "caption": c,
            "caption_sha256": hashlib.sha256(c.encode()).hexdigest(),
            "metadata": {"provenance": "SYNTHETIC", "database_category": "unverified"},
            "input_status": "pending",
        }
        for i, c in enumerate(captions)
    ]
    run = tmp_path / "batch"
    run.mkdir()
    json_verified(run / "input_snapshot.json", inputs)
    json_verified(
        run / "input_manifest.json",
        {
            "purpose": "exploratory",
            "source_sha256": sha,
            "parsing": {
                "encoding": "utf-8-sig",
                "caption_column": "caption",
                "id_column": "post_id",
                "metadata_columns": ["provenance", "database_category"],
            },
        },
    )
    manifest = {
        "purpose": "exploratory",
        "run_id": "fixture_run",
        "input_snapshot_sha256": file_hash(run / "input_snapshot.json"),
        "contract": {"input_sha256": sha, "row_ids": [r["row_id"] for r in inputs]},
        "candidate_runs": {"first": "first_run", "second": "second_run"},
    }
    json_verified(run / "session_manifest.json", manifest)
    json_verified(
        run / "status.json",
        {
            "candidates": {
                "first": {"state": "complete", "completed_rows": 6},
                "second": {"state": "failed", "completed_rows": 5},
            }
        },
    )
    for key, labels in [
        ("first", ["lifestyle", "art", "food", "travel", "fitness", "tech"]),
        ("second", ["fashion", "auto", "nutrition", "travel", "fitness"]),
    ]:
        preds = [
            {
                **r,
                "candidate_id": key,
                "candidate_run_id": key + "_run",
                "execution_status": "success",
                "original_predicted_category": label,
            }
            for r, label in zip(inputs, labels, strict=False)
        ]
        commit_chunk(tmp_path / "scratch", run, key, preds)
    return {
        "input_csv": str(source),
        "prediction_run": str(run),
        "annotations_csv": None,
        "findings_csv": None,
        "output_root": str(tmp_path / "reviews"),
        "annotation_policy_version": "",
        "reviewer": "",
    }


def annotated(config):
    prepared = Path(generate(config, "prepare")["output"])
    records = read_csv(prepared / "blind_annotations.csv")
    cases = [
        ("clear", "lifestyle", ""),
        ("clear", "art", ""),
        ("ambiguous", "", "food|nutrition"),
        ("outside_original_taxonomy", "", ""),
        ("insufficient_information", "", ""),
    ]
    for row, (status, primary, alternatives) in zip(records, cases, strict=False):
        row.update(
            reviewer="Reviewer A",
            review_status=status,
            primary_category_original_23=primary,
            alternative_categories_original_23=alternatives,
            notes="=notes <script>alert(1)</script>",
        )
    path = prepared.parent / "completed.csv"
    write_csv(path, records)
    return {**config, "annotations_csv": str(path)}, records


def test_blind_file_is_blind_and_ordered(saved):
    out = Path(generate(saved, "prepare")["output"])
    blind = read_csv(out / "blind_annotations.csv")
    assert set(blind[0]) == {"row_id", "post_id", "caption", "provenance", *ANNOTATION_FIELDS}
    assert all(not r[k] for r in blind for k in ANNOTATION_FIELDS)
    assert [r["post_id"] for r in blind] == list(map(str, range(6)))
    assert all(r["provenance"] == "SYNTHETIC" for r in blind)
    assert (out / "annotation_guide.md").is_file()
    assert len(read_csv(out / "findings.csv")) == 12
    assert "database_category" not in (out / "blind_annotations.csv").read_text()


def test_report_mapping_mismatch_denominators_and_safe_text(saved):
    config, _ = annotated(saved)
    result = generate(config, "report")
    out = Path(result["output"])
    assert result["summary"]["reviewed"] == 5 and result["summary"]["unreviewed"] == 1
    original = result["summary"]["mismatches"]["original_23"]
    reduced = result["summary"]["mismatches"]["reduced_12"]
    assert original["first"]["denominator"] == 2 and original["second"]["label_mismatch_count"] == 2
    assert (
        reduced["first"]["denominator"] == 1
        and reduced["first"]["reviewer_outside_reduced_rows"] == 1
    )
    exact = json.loads((out / "review_exact.json").read_text())
    assert exact["rows"][0]["reviewer_reduced_12"]["label"] == "lifestyle"
    assert exact["rows"][1]["review_status"] == "clear"
    assert exact["rows"][1]["reviewer_reduced_12"]["status"] == "outside_reduced_taxonomy"
    assert exact["rows"][3]["review_status"] == "outside_original_taxonomy"
    assert exact["rows"][4]["caption"].startswith("=1+1\n")
    assert exact["rows"][4]["notes"].startswith("=notes")
    assert "'=notes" in (out / "model_assisted_review.csv").read_text()
    html = (out / "report.html").read_text()
    assert "</script>alert" not in html and "\\u003cscript\\u003e" in html
    assert "Synthetic exploratory human review — not formal Test evaluation." in html
    assert "pageSize=25" in html and "textContent" in html


@pytest.mark.parametrize(
    "field,value,message",
    [
        ("review_status", "bad", "invalid review_status"),
        ("primary_category_original_23", "beauty_fashion", "invalid primary"),
        ("primary_category_original_23", "", "clear requires"),
        ("alternative_categories_original_23", "food| wrong", "alternatives must"),
        ("reviewer", "", "reviewer is required"),
        ("caption", "changed", "caption differs"),
    ],
)
def test_invalid_annotations_actionable(saved, field, value, message):
    config, records = annotated(saved)
    records[0][field] = value
    write_csv(Path(config["annotations_csv"]), records)
    with pytest.raises(ValueError, match=message):
        generate(config, "validate")


@pytest.mark.parametrize("case", ["duplicate", "unknown", "missing", "blank"])
def test_annotation_id_alignment_missing_and_blank(saved, case):
    config, records = annotated(saved)
    if case == "duplicate":
        records.append(records[0])
    if case == "unknown":
        records[0]["row_id"] = "unknown"
    if case == "missing":
        records = records[1:]
    if case == "blank":
        for row in records:
            for field in ANNOTATION_FIELDS:
                row[field] = ""
    write_csv(Path(config["annotations_csv"]), records)
    if case in {"duplicate", "unknown"}:
        with pytest.raises(ValueError, match=case):
            generate(config, "validate")
    else:
        result = generate(config, "validate")
        assert result["valid"]
        assert result["unreviewed_rows"] == (2 if case == "missing" else 6)


@pytest.mark.parametrize("case", ["source", "prediction", "snapshot"])
def test_source_prediction_identity_checks(saved, case):
    run = Path(saved["prediction_run"])
    if case == "source":
        with Path(saved["input_csv"]).open("a") as stream:
            stream.write("changed")
    elif case == "snapshot":
        with (run / "input_snapshot.json").open("a") as stream:
            stream.write(" ")
    else:
        path = next((run / "chunks/first").glob("*.complete.json"))
        info = json.loads(path.read_text())
        data = path.parent / info["file"]
        values = json.loads(data.read_text())
        values[0]["caption"] = "changed"
        json_verified(data, values)
        info["sha256"] = file_hash(data)
        json_verified(path, info)
    with pytest.raises(ValueError, match="differ|mismatch"):
        generate(saved, "prepare")


def test_findings_and_sources_remain_immutable(saved):
    config, records = annotated(saved)
    run = Path(config["prediction_run"])
    original = {p: p.read_bytes() for p in run.rglob("*") if p.is_file()}
    original[Path(config["annotations_csv"])] = Path(config["annotations_csv"]).read_bytes()
    findings = run.parent / "findings.csv"
    write_csv(
        findings,
        [
            {
                "row_id": records[0]["row_id"],
                "candidate_id": "first",
                "finding": "taxonomy_ambiguity",
                "finding_note": "<img src=x>",
                "review_mode": "model_assisted",
            }
        ],
    )
    config["findings_csv"] = str(findings)
    first = generate(config, "report")
    second = generate(config, "report")
    assert first["output"] != second["output"]
    assert all(p.read_bytes() == raw for p, raw in original.items())
    wrong = read_csv(findings)
    wrong[0]["finding"] = "automatic_error"
    write_csv(findings, wrong)
    with pytest.raises(ValueError, match="invalid finding"):
        generate(config, "validate")


def test_import_and_generation_without_model_dependencies(saved):
    command = """import sys,importlib.abc,json
class Block(importlib.abc.MetaPathFinder):
 def find_spec(self,fullname,path=None,target=None):
  if fullname.split('.')[0] in {'torch','transformers','sentence_transformers','sklearn','numpy','pandas'}:
   raise RuntimeError('Forbidden model dependency: '+fullname)
sys.meta_path.insert(0,Block())
from app.ml.inference.category_review.core import generate
print(json.dumps(generate(json.loads(sys.argv[1]),'prepare')))
"""
    env = {**os.environ, "PYTHONPATH": str(ROOT / "backend")}
    result = subprocess.run(
        [sys.executable, "-c", command, json.dumps(saved)], env=env, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


def test_header_only_annotations_are_validated(saved):
    path = Path(saved["prediction_run"]).parent / "bad.csv"
    path.write_text("wrong_header\n")
    source, _, _ = load_source(Path(saved["input_csv"]), Path(saved["prediction_run"]))
    with pytest.raises(ValueError, match="required CSV columns"):
        annotations(path, source, definitions())


def test_expected_all_synthetic_provenance_is_not_coerced(saved):
    generate({**saved, "expected_provenance": "SYNTHETIC"}, "prepare")
    with pytest.raises(ValueError, match="provenance differs"):
        generate({**saved, "expected_provenance": "PUBLIC_OBSERVABLE"}, "prepare")


def test_declared_provenance_cannot_override_csv(saved):
    result = generate(
        {**saved, "declared_provenance": "PUBLIC_OBSERVABLE", "expected_provenance": "SYNTHETIC"},
        "prepare",
    )
    manifest = json.loads((Path(result["output"]) / "review_manifest.json").read_text())
    assert manifest["provenance_counts"] == {"SYNTHETIC": 6}
    assert manifest["provenance_evidence_counts"] == {"csv": 6}
