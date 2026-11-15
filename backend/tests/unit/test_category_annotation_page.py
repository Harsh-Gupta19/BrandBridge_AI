"""Offline UI and explicit single-reviewer protocol fixtures; no real annotations."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from test_protected_category_evaluation import cohort as _cohort
from test_protected_category_evaluation import frozen as _frozen
from test_protected_category_evaluation import write_csv

from app.ml.evaluation.protected_category.annotation_page import build_page
from app.ml.evaluation.protected_category.common import (
    directory,
    file_hash,
    json_verified,
    read_json,
)
from app.ml.evaluation.protected_category.preparation import validate_single_annotations
from app.ml.evaluation.protected_category.protocol import (
    approval_content,
    freeze,
    input_bindings,
    validate_package,
)
from app.ml.inference.category_review.core import ROOT, definitions, read_csv


@pytest.fixture(name="cohort")
def cohort_fixture(tmp_path):
    return _cohort.__wrapped__(tmp_path)


@pytest.fixture(name="frozen")
def frozen_fixture(cohort, tmp_path):
    return _frozen.__wrapped__(cohort, tmp_path)


def single_csv(package, path):
    records = read_csv(package / "blind_reviewer_A.csv")
    for r in records:
        r.update(
            reviewer="fixture_single",
            review_status="clear",
            primary_category_original_23="lifestyle",
            policy_version="fixture_policy",
            review_timestamp="2026-11-15T00:00:00+00:00",
            predictions_visible="false",
            visual_media_used="false",
            caption_supported="true",
            finalised="true",
        )
    write_csv(path, records)
    return path


def test_page_is_blind_and_script_safe(cohort, tmp_path):
    package, _ = cohort
    target = directory(tmp_path, "page")
    output = build_page(package, target)
    text = Path(output["page"]).read_text()
    scripts = re.findall(r"<script(?: [^>]*)?>([\s\S]*?)</script>", text)
    data = json.loads(scripts[0])
    assert len(data["rows"]) == 6 and all(set(r) == {"row_id", "caption"} for r in data["rows"])
    assert "sampling_category" not in scripts[0] and "creator_id" not in scripts[0]
    assert "<script>" not in scripts[0]
    assert "localStorage" in text and "showSaveFilePicker" in text and "Download CSV" in text
    assert data["annotation_review_mode"] == "single_reviewer"


@pytest.mark.parametrize("case", ["valid", "unreviewed", "not_final", "wrong_policy"])
def test_single_reviewer_validation(cohort, tmp_path, case):
    package, _ = cohort
    path = single_csv(package, tmp_path / "single.csv")
    rows = read_csv(path)
    if case == "unreviewed":
        rows = rows[1:]
    if case == "not_final":
        rows[0]["finalised"] = ""
    if case == "wrong_policy":
        rows[0]["policy_version"] = "wrong"
    write_csv(path, rows)
    if case == "valid":
        labels = validate_single_annotations(package, path, "fixture_policy", definitions())
        assert len(labels) == 6 and all(not r["independent_review"] for r in labels)
        assert all(
            r["adjudicator"] is None and r["reviewer_ids"] == "fixture_single" for r in labels
        )
    else:
        with pytest.raises(ValueError):
            validate_single_annotations(package, path, "fixture_policy", definitions())


def test_single_reviewer_freeze_needs_no_second_person(frozen, tmp_path):
    _, _, config = frozen
    package = Path(config["sampling_package"])
    csv = single_csv(package, tmp_path / "single.csv")
    p = read_json(Path(config["protocol"]))
    p.update(annotation_review_mode="single_reviewer", approval=None)
    json_verified(Path(config["protocol"]), p)
    config = {**config, "single_reviewer_csv": str(csv), "reviewers": [], "adjudication": None}
    p["frozen_bindings"] = input_bindings(config)
    p["approval"] = {
        "status": "approved",
        "owner": "fixture_owner",
        "reviewed_at": "2026-11-15T00:00:00+00:00",
        "content_hash": approval_content(p),
    }
    json_verified(Path(config["protocol"]), p)
    target = directory(tmp_path, "single_freeze")
    result = freeze(config, target)
    assert result["ready"]
    m, _, _, labels = validate_package(target, file_hash(target / "evaluation_manifest.json"))
    assert m["annotation_review_mode"] == "single_reviewer" and len(m["annotation_files"]) == 1
    assert m["annotation_limitations"] and all(r["adjudicator"] is None for r in labels)


def test_annotation_page_javascript(cohort, tmp_path):
    node = shutil.which("node") or "/opt/anaconda3/envs/brandbridge/bin/node"
    if not Path(node).is_file():
        pytest.skip("Node unavailable")
    package, _ = cohort
    target = directory(tmp_path, "page")
    output = build_page(package, target)
    scripts = re.findall(
        r"<script(?: [^>]*)?>([\s\S]*?)</script>", Path(output["page"]).read_text()
    )
    (tmp_path / "payload.json").write_text(scripts[0])
    (tmp_path / "logic.js").write_text(scripts[1])
    result = subprocess.run(
        [node, str(ROOT / "backend/tests/fixtures/annotation_page_dom_check.js"), str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "passed" in result.stdout
