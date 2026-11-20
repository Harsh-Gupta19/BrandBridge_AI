"""Protected workflow fixtures only. No real protected inference or performance."""

from __future__ import annotations

import copy
import csv
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.ml.evaluation.protected_category.audit import compare
from app.ml.evaluation.protected_category.common import (
    directory,
    file_hash,
    json_verified,
    read_json,
)
from app.ml.evaluation.protected_category.metrics import paired_bootstrap, score
from app.ml.evaluation.protected_category.preparation import sample, validate_annotations
from app.ml.evaluation.protected_category.protocol import (
    Protocol,
    approval_content,
    freeze,
    readiness,
    validate_package,
)
from app.ml.evaluation.protected_category.selection import recommend
from app.ml.evaluation.protected_category.source import export, validate_source
from app.ml.inference.category_review.core import definitions, read_csv


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        w = csv.DictWriter(stream, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def approved():
    p = Protocol(protocol_id="fixture_only", version="1").model_dump()
    p.update(
        evaluation_role="held_out_selection",
        intended_product_use="fixture caption-only demo",
        primary_scenario="original_23",
        annotation_policy_version="fixture_policy",
        exposure_history_complete=True,
        reserved_test_role="not_used",
        near_duplicate_risk_acknowledged=True,
        selection_policy={
            "rule": "paired_ci_dominance",
            "minimum_supported_categories": 1,
            "tie_policy": "unresolved",
        },
        practical_constraints={"status": "not_required", "limits": {}},
    )
    p["uncertainty"].update(repetitions=8, minimum_groups=2)
    p["frozen_bindings"] = {"fixture": "for readiness-only checks"}
    p["approval"] = {
        "status": "approved",
        "owner": "fixture_owner",
        "reviewed_at": "2026-11-15T00:00:00+00:00",
        "content_hash": approval_content(p),
    }
    return p


@pytest.fixture
def cohort(tmp_path):
    records = [
        {
            "post_id": str(i),
            "creator_id": "c" + str(i // 2),
            "identity_group": "u" + str(i // 2),
            "group_id": "g" + str(i // 2),
            "caption": "=SUM(1,2)\n<script>alert(1)</script>"
            if i == 0
            else "fixture\u2028caption " + str(i),
            "sampling_category": "lifestyle",
            "provenance": "PUBLIC_OBSERVABLE",
            "creator_role": "pool",
            "primary_eligible": True,
            "inclusion_reasons": [],
        }
        for i in range(6)
    ]
    audit = tmp_path / "records.jsonl"
    audit.write_text("\n".join(json.dumps(r) for r in records) + "\n")
    summary = tmp_path / "summary.json"
    json_verified(
        summary,
        {
            "exposure_history_complete": True,
            "exclusion_counts": {},
            "query_version": "fixture",
            "raw_source_sha256": file_hash(audit),
        },
    )
    config = {
        "overlap_records": str(audit),
        "overlap_summary": str(summary),
        "seed": 42,
        "max_posts_per_group": 2,
        "max_groups": None,
        "cohort_id": "fixture_cohort",
        "role": "held_out_selection",
        "allow_protected_assignment": False,
    }
    target = directory(tmp_path, "sampling")
    sample(config, target)
    return target, config


@pytest.fixture
def frozen(cohort, tmp_path):
    package, _ = cohort
    a = read_csv(package / "blind_reviewer_A.csv")
    b = copy.deepcopy(a)
    f = read_csv(package / "adjudication_template.csv")
    for rows, name in [(a, "reviewer_A"), (b, "reviewer_B"), (f, "adjudicator")]:
        for i, row in enumerate(rows):
            row.update(
                reviewer=name,
                primary_category_original_23="lifestyle" if i % 2 == 0 else "art",
                review_status="clear",
                policy_version="fixture_policy",
                review_timestamp="2026-11-15T00:00:00+00:00",
                predictions_visible="false",
                visual_media_used="false",
            )
            if name == "adjudicator":
                row.update(
                    adjudicator=name,
                    adjudicated_at="2026-11-15T01:00:00+00:00",
                    reviewer_ids="reviewer_A|reviewer_B",
                    resolution_reason="Independent agreement reviewed",
                    caption_supported="true",
                )
    paths = [tmp_path / "review_A.csv", tmp_path / "review_B.csv", tmp_path / "adjudication.csv"]
    for path, rows in zip(paths, [a, b, f], strict=True):
        write_csv(path, rows)
    protocol = tmp_path / "protocol.json"
    json_verified(protocol, approved())
    register = tmp_path / "register.json"
    json_verified(
        register,
        {
            "dataset": {"fixture": True},
            "candidates": [
                {
                    "candidate_id": "first",
                    "run_id": "run_first",
                    "trained_class_order": definitions()["original_23"]["definition"][
                        "original_labels"
                    ],
                },
                {
                    "candidate_id": "second",
                    "run_id": "run_second",
                    "trained_class_order": definitions()["original_23"]["definition"][
                        "original_labels"
                    ],
                },
            ],
        },
    )
    source_inventory = tmp_path / "source_inventory.json"
    json_verified(
        source_inventory,
        {"status": "exported", "transaction_read_only": True, "source_name": "fixture"},
    )
    config = {
        "source_inventory": str(source_inventory),
        "source_records": str(
            Path(read_json(package / "sampling_manifest.json")["sampling"]["overlap_records"])
        ),
        "protocol": str(protocol),
        "sampling_package": str(package),
        "reviewers": [str(p) for p in paths[:2]],
        "adjudication": str(paths[2]),
        "register": str(register),
    }
    from app.ml.evaluation.protected_category.protocol import input_bindings

    bound = approved()
    bound["frozen_bindings"] = input_bindings(config)
    bound["approval"]["content_hash"] = approval_content(bound)
    json_verified(protocol, bound)
    target = directory(tmp_path, "frozen")
    result = freeze(config, target)
    assert result["ready"]
    return target, file_hash(target / "evaluation_manifest.json"), config


def test_source_requires_explicit_frozen_readonly_configuration():
    for cfg in [
        {},
        {"transport": "postgres", "database": "application", "user": "trainer"},
        {
            "transport": "postgres",
            "database": "brandbridge",
            "user": "trainer",
            "host": "supabase",
            "port": 5432,
        },
        {
            "transport": "docker_exec",
            "database": "brandbridge",
            "user": "trainer",
            "container": "freeze",
            "roles": ["test_only"],
        },
    ]:
        with pytest.raises(ValueError):
            validate_source(cfg)


def test_readonly_export_unicode_and_no_mutations(tmp_path, monkeypatch):
    from app.ml.evaluation.protected_category import source

    fields = [
        {"table": t, "column": c}
        for t, cols in {
            "public.creator_content_items": [
                "id",
                "creator_id",
                "caption",
                "metrics_json",
                "data_provenance",
            ],
            "public.creator_profiles": ["id", "user_id", "languages"],
            "splits.creator_role": ["creator_id", "role"],
        }.items()
        for c in cols
    ]
    responses = [
        [{"user": "trainer", "transaction_read_only": "on"}],
        fields,
        [{"protected_links": 0, "orphan_posts": 0}],
        [{"role": "pool", "posts": 1}],
        [{"post_id": "p", "caption": "Unicode\u2028separator", "creator_role": "pool"}],
    ]
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        if command[:2] == ["docker", "exec"]:
            assert (
                "BEGIN READ ONLY;" in command[-1]
                and "default_transaction_read_only=on" in command[3]
            )
            return SimpleNamespace(
                returncode=0,
                stdout="\n".join(json.dumps(r, ensure_ascii=False) for r in responses.pop(0))
                + "\n",
            )
        return SimpleNamespace(
            returncode=0, stdout="sha256:fixture\n" if command[1] == "inspect" else "[]\n"
        )

    monkeypatch.setattr(source.subprocess, "run", run)
    result = export(
        {
            "transport": "docker_exec",
            "container": "freeze",
            "database": "brandbridge",
            "user": "trainer",
        },
        tmp_path,
    )
    assert result["status"] == "exported" and result["records"] == 1
    assert (
        json.loads((tmp_path / "source_records.jsonl").read_text())["caption"]
        == "Unicode\u2028separator"
    )
    assert all(not any(x in c for x in ["pull", "build", "restart", "migrate"]) for c in calls)


def test_overlap_separates_identity_duplicates_templates_exposure():
    used = [
        {
            "post_id": "seen",
            "creator_id": "old",
            "identity_group": "u0",
            "group_id": "g0",
            "original_caption": "Travel 123 #today",
        }
    ]
    groups = [{"creator_id": "alias", "identity_group": "u0", "group_id": "g0"}]
    rows = [
        {
            "post_id": "new1",
            "creator_id": "alias",
            "identity_group": "u0",
            "caption": "Different caption",
            "creator_role": "pool",
            "provenance": "PUBLIC_OBSERVABLE",
        },
        {
            "post_id": "new2",
            "creator_id": "new",
            "identity_group": "unew",
            "caption": "Travel 999 #tomorrow",
            "creator_role": "pool",
            "provenance": "PUBLIC_OBSERVABLE",
        },
        {
            "post_id": "new3",
            "creator_id": "unknown",
            "identity_group": None,
            "caption": "Unknown identity",
            "creator_role": "pool",
            "provenance": "PUBLIC_OBSERVABLE",
        },
        {
            "post_id": "new4",
            "creator_id": "valid",
            "identity_group": "u4",
            "caption": "Fresh caption",
            "creator_role": "pool",
            "provenance": "PUBLIC_OBSERVABLE",
        },
    ]
    result = compare(rows, used, groups, [{"post_id": "new4", "caption": "Fresh caption"}])
    assert "seen_creator_or_group" in result[0]["inclusion_reasons"]
    assert result[1]["independence_status"] == "duplicate_template_concern"
    assert "template_overlap_heuristic" in result[1]["inclusion_reasons"]
    assert "unknown_identity" in result[2]["inclusion_reasons"]
    assert "previous_exploratory_exposure" in result[3]["inclusion_reasons"]
    assert not any(r["primary_eligible"] for r in result)


def test_sampling_determinism_and_blind_fields(cohort, tmp_path):
    package, config = cohort
    other = directory(tmp_path, "repeat")
    sample(config, other)
    assert read_json(package / "private_samples.json") == read_json(other / "private_samples.json")
    rows = read_csv(package / "blind_reviewer_A.csv")
    assert len(rows) == 6 and all(not r["primary_category_original_23"] for r in rows)
    assert not {"creator_id", "sampling_category", "provenance", "model_prediction"} & set(rows[0])
    assert read_json(package / "sampling_manifest.json")["groups"] == 3


def test_protocol_draft_blocks_approval_and_scenario():
    result = readiness(Protocol(protocol_id="draft", version="1").model_dump())
    assert not result["ready"] and any("primary_scenario" in r for r in result["blockers"])
    p = approved()
    assert readiness(p)["ready"]
    p["primary_scenario"] = "reduced_12"
    assert not readiness(p)["ready"]  # approval must bind exact decisions, not just status


def test_frozen_identity_and_approval(frozen):
    package, sha, _ = frozen
    m, p, inputs, labels = validate_package(package, sha)
    assert len(inputs) == 6 and len(labels) == 6 and len(m["primary_sample_ids"]) == 6
    with pytest.raises(ValueError, match="manifest hash"):
        validate_package(package, "bad")
    with (package / "labels.json").open("a") as stream:
        stream.write(" ")
    with pytest.raises(ValueError, match="checksum"):
        validate_package(package, sha)


@pytest.mark.parametrize("case", ["same_reviewer", "visible_predictions", "missing_final"])
def test_adjudication_validation(frozen, case):
    package, sha, config = frozen
    path = Path(config["reviewers"][1])
    rows = read_csv(path)
    if case == "same_reviewer":
        for row in rows:
            row["reviewer"] = "reviewer_A"
    if case == "visible_predictions":
        rows[0]["predictions_visible"] = "true"
    write_csv(path, rows)
    if case == "missing_final":
        path = Path(config["adjudication"])
        rows = read_csv(path)
        rows = rows[1:]
        write_csv(path, rows)
    with pytest.raises(ValueError):
        validate_annotations(
            Path(config["sampling_package"]),
            [Path(p) for p in config["reviewers"]],
            Path(config["adjudication"]),
            "fixture_policy",
            definitions(),
        )


def test_reduced_matrix_fixed_macro_creator_average_and_bootstrap():
    defs = definitions()
    rows = [
        {"primary_category_original_23": "lifestyle", "creator_id": "a", "group_id": "g1"},
        {"primary_category_original_23": "lifestyle", "creator_id": "a", "group_id": "g1"},
        {"primary_category_original_23": "art", "creator_id": "b", "group_id": "g2"},
        {"primary_category_original_23": "food", "creator_id": "c", "group_id": "g3"},
    ]
    guesses = ["lifestyle", "art", "art", "nutrition"]
    original, per, matrix = score(rows, guesses, defs["original_23"])
    assert len(matrix["counts"]) == 23 and len(matrix["columns"]) == 23
    assert original["accuracy"] == 0.5 and original["creator_average_accuracy"] == pytest.approx(
        (0.5 + 1 + 0) / 3
    )
    reduced, per, matrix = score(rows, guesses, defs["reduced_12"])
    assert reduced["posts"] == 3 and reduced["correct"] == 2 and len(matrix["columns"]) == 13
    assert reduced["macro_f1"] == pytest.approx(sum(p["f1"] for p in per) / 12)
    assert sum(map(sum, matrix["counts"])) == 3
    settings = {"seed": 42, "repetitions": 8, "confidence": 0.95, "minimum_groups": 2}
    one = paired_bootstrap(
        rows,
        {"first": guesses, "second": ["lifestyle", "lifestyle", "art", "food"]},
        defs["original_23"],
        settings,
    )
    assert one == paired_bootstrap(
        rows,
        {"first": guesses, "second": ["lifestyle", "lifestyle", "art", "food"]},
        defs["original_23"],
        settings,
    )
    assert not paired_bootstrap(
        rows, {"first": guesses}, defs["original_23"], {**settings, "minimum_groups": 4}
    )["available"]


def evidence():
    return {
        "comparable": True,
        "protocol": approved(),
        "results": {
            "original_23": {
                "first": {"metrics": {"macro_f1": 0.9, "supported_labels": 23}},
                "second": {"metrics": {"macro_f1": 0.8, "supported_labels": 23}},
            }
        },
        "uncertainty": {
            "original_23": {
                "available": True,
                "paired_differences": {"first__minus__second": {"low": 0.02, "high": 0.15}},
            }
        },
        "operational": {},
    }


def test_recommendation_unresolved_and_no_hardcoded_method03():
    e = evidence()
    assert recommend(e)["selected_candidate"] == "first"
    e["uncertainty"]["original_23"]["paired_differences"]["first__minus__second"]["low"] = -0.01
    assert recommend(e)["selection"] == "unresolved"
    e = evidence()
    e["protocol"]["practical_constraints"]["status"] = "unresolved"
    assert recommend(e)["selection"] == "unresolved"
    e = evidence()
    e["results"]["original_23"]["first"]["metrics"]["supported_labels"] = 0
    assert recommend(e)["selection"] == "unresolved"


def test_new_notebook_defaults_to_validate_and_syntax():
    from app.ml.evaluation.protected_category.common import ROOT

    notebook = read_json(
        ROOT / "notebooks/model_experiments/BrandBridge_Final_Evaluation_and_Selection.ipynb"
    )
    source = "".join("".join(c["source"]) for c in notebook["cells"])
    assert 'MODE = "VALIDATE"' in source and "ALLOW_PREDICT = False" in source
    for cell in notebook["cells"]:
        if cell["cell_type"] == "code":
            compile("".join(cell["source"]), "formal-notebook", "exec")
            assert cell["outputs"] == []


def test_formal_execution_gate_population_resume_and_complete_report(frozen, tmp_path, monkeypatch):
    from app.ml.evaluation.protected_category import execution
    from app.ml.evaluation.protected_category.reporting import report
    from app.ml.inference.colab_batch import session as batch

    package, sha, _ = frozen
    m, p, _, _ = validate_package(package, sha)
    candidates = read_json(package / "candidate_register.json")["candidates"]
    config = execution.FormalConfig(
        artifact_root=str(tmp_path / "artifacts"),
        output_root=str(tmp_path / "predictions"),
        staging_root=str(tmp_path / "scratch"),
        input_csv=str(package / "inputs.json"),
        purpose="held_out_selection",
        row_limit=None,
        candidate_ids=["first", "second"],
        readiness_runs={"first": "explicit", "second": "explicit"},
        device="cpu",
    )
    specs = {
        c["candidate_id"]: {
            "candidate_id": c["candidate_id"],
            "candidate": c,
            "sources": {},
            "expected_sklearn": None,
            "expected_joblib": None,
            "device": "cpu",
            "dtype": "float32",
        }
        for c in candidates
    }
    monkeypatch.setattr(execution, "configure", lambda runtime: (config, m, p, {}))
    monkeypatch.setattr(execution, "references", lambda config: (specs, {}))
    monkeypatch.setattr(batch, "references", lambda config: (specs, {}))
    monkeypatch.setattr(batch, "code_identity", lambda config: {"fixture": "v1"})
    monkeypatch.setattr(batch, "environment", lambda path: {"fixture": True})

    def stub(spec, rows, batch_size, chunk_size, persist):
        persist(
            [
                {
                    **r,
                    "candidate_id": spec["candidate_id"],
                    "candidate_run_id": spec["candidate"]["run_id"],
                    "execution_status": "success",
                    "original_predicted_category": "lifestyle",
                }
                for r in rows
            ]
        )
        return {"status": "complete", "inference_seconds": 1, "completed": len(rows)}

    runtime = {"evaluation_manifest_sha256": sha}
    with pytest.raises(ValueError, match="explicitly enabled"):
        execution.predict(runtime, executor=stub)
    outcome = execution.predict(runtime, explicit_predict=True, executor=stub)
    assert outcome["complete"] and not outcome["scores_shown"]
    result = report(
        package, sha, Path(outcome["prediction_run"]), directory(tmp_path, "fixture_report")
    )
    assert result["comparable"]
    metrics = read_json(Path(result["output"]) / "metrics.json")
    assert metrics["flow"]["primary_metric_rows"] == 6
    assert metrics["results"]["reduced_12"]["first"]["metrics"]["posts"] == 3
    config.resume_run = outcome["prediction_run"]
    again = execution.predict(
        runtime,
        explicit_predict=True,
        executor=lambda *args: pytest.fail("Do not repeat verified successes"),
    )
    assert again["complete"]
    changed = read_json(package / "protocol.json")
    changed["primary_scenario"] = "reduced_12"
    json_verified(package / "protocol.json", changed)
    with pytest.raises(ValueError):
        validate_package(package, sha)


def test_incomplete_predictions_do_not_expose_partial_scores(frozen, tmp_path, monkeypatch):
    from app.ml.evaluation.protected_category.reporting import report
    from app.ml.inference.colab_batch.persistence import commit_chunk

    package, sha, _ = frozen
    m, p, inputs, labels = validate_package(package, sha)
    candidates = read_json(package / "candidate_register.json")["candidates"]
    run = tmp_path / "partial"
    run.mkdir()
    session = {
        "contract": {
            "protected_evaluation": {
                "evaluation_manifest_sha256": sha,
                "protocol_sha256": m["protocol_sha256"],
                "labels_sha256": m["labels_sha256"],
                "inference_settings": p["inference"],
            },
            "input_sha256": m["inputs_sha256"],
            "candidates": {c["candidate_id"]: {"candidate": c} for c in candidates},
        },
        "candidate_runs": {c["candidate_id"]: c["run_id"] for c in candidates},
    }
    json_verified(run / "session_manifest.json", session)
    for c in candidates:
        rows = [
            {
                "row_id": "fixture" + str(i),
                "supplied_id": r["sample_id"],
                "caption": r["caption"],
                "candidate_id": c["candidate_id"],
                "candidate_run_id": c["run_id"],
                "execution_status": "success",
                "original_predicted_category": "lifestyle",
            }
            for i, r in enumerate(inputs)
        ]
        if c["candidate_id"] == "second":
            rows = rows[:2]
        commit_chunk(tmp_path / "local", run, c["candidate_id"], rows)
    target = directory(tmp_path, "incomplete_report")
    result = report(package, sha, run, target)
    assert not result["comparable"] and result["coverage"]["second"]["missing_or_failed"] == 4
    assert not (target / "metrics.json").exists()
    assert read_json(target / "readiness.json")["metrics_exposed"] is False


def test_reduced_bootstrap_counts_only_retained_true_label_groups():
    rows = [
        {"primary_category_original_23": "lifestyle", "creator_id": "a", "group_id": "g1"},
        {"primary_category_original_23": "art", "creator_id": "b", "group_id": "g2"},
        {"primary_category_original_23": "pets", "creator_id": "c", "group_id": "g3"},
    ]
    interval = paired_bootstrap(
        rows,
        {"first": ["lifestyle", "art", "pets"]},
        definitions()["reduced_12"],
        {"seed": 42, "repetitions": 5, "confidence": 0.95, "minimum_groups": 2},
    )
    assert not interval["available"] and interval["groups"] == 1


def test_cross_role_sampling_group_separation(cohort, tmp_path):
    package, config = cohort
    confirm = {
        **config,
        "role": "untouched_confirmation",
        "cohort_id": "fixture_confirm",
        "prior_role_manifests": [str(package / "sampling_manifest.json")],
    }
    target = directory(tmp_path, "confirmation_proposal")
    result = sample(confirm, target)
    assert result["selected"] == 0


def test_formal_html_and_csv_escape_user_content(frozen, tmp_path):
    from app.ml.evaluation.protected_category.common import verify_seal
    from app.ml.evaluation.protected_category.reporting import report
    from app.ml.inference.colab_batch.persistence import commit_chunk

    package, sha, _ = frozen
    m, p, inputs, _ = validate_package(package, sha)
    candidates = read_json(package / "candidate_register.json")["candidates"]
    run = tmp_path / "safe_report_fixture"
    run.mkdir()
    session = {
        "contract": {
            "protected_evaluation": {
                "evaluation_manifest_sha256": sha,
                "protocol_sha256": m["protocol_sha256"],
                "labels_sha256": m["labels_sha256"],
                "inference_settings": p["inference"],
            },
            "input_sha256": m["inputs_sha256"],
            "candidates": {c["candidate_id"]: {"candidate": c, "sources": {}} for c in candidates},
        },
        "candidate_runs": {c["candidate_id"]: c["run_id"] for c in candidates},
        "formal_artifacts": {},
    }
    json_verified(run / "session_manifest.json", session)
    json_verified(
        run / "status.json",
        {"candidates": {c["candidate_id"]: {"state": "complete"} for c in candidates}},
    )
    for c in candidates:
        commit_chunk(
            tmp_path / "scratch",
            run,
            c["candidate_id"],
            [
                {
                    "row_id": str(i),
                    "supplied_id": r["sample_id"],
                    "caption": r["caption"],
                    "candidate_id": c["candidate_id"],
                    "candidate_run_id": c["run_id"],
                    "execution_status": "success",
                    "original_predicted_category": "lifestyle",
                }
                for i, r in enumerate(inputs)
            ],
        )
    output = directory(tmp_path, "escaped_report")
    result = report(package, sha, run, output)
    assert result["comparable"] and (output / "report.html").is_file()
    assert (output / "error_inspection.jsonl").is_file()
    assert "<script>" not in (output / "report.html").read_text()
    assert "&lt;script&gt;" in (output / "report.html").read_text()
    assert "'=SUM" in (output / "error_inspection.csv").read_text()
    verify_seal(output)


def test_adjudication_sheet_keeps_final_labels_blank(frozen, tmp_path):
    from app.ml.evaluation.protected_category.preparation import adjudication_review

    _, _, config = frozen
    target = directory(tmp_path, "adjudication_comparison")
    result = adjudication_review(config, target)
    assert (
        result["rows"] == 6
        and result["disagreements"] == 0
        and not result["final_labels_auto_filled"]
    )
    rows = read_csv(target / "adjudication_review.csv")
    assert all(not r["primary_category_original_23"] for r in rows)
    assert all(r["reviewer_A__primary_category_original_23"] for r in rows)


def test_decision_requires_explicit_acceptance_and_preserves_evidence(tmp_path):
    from app.ml.evaluation.protected_category.common import seal
    from app.ml.evaluation.protected_category.selection import decision

    e = evidence()
    for v in e["results"]["original_23"].values():
        v["per_category"] = []
    e.update(
        primary_scenario="original_23",
        candidates=[
            {"candidate_id": "first", "run_id": "frozen_first"},
            {"candidate_id": "second", "run_id": "frozen_second"},
        ],
        source_sampling_annotation_audit={"group_assignments": {"fixture": "g1"}},
        selection_caveat="Fixture only; not real selection evidence",
    )
    source = directory(tmp_path, "fixture_evidence")
    json_verified(source / "metrics.json", e)
    json_verified(
        source / "report_identity.json",
        {"metrics_sha256": file_hash(source / "metrics.json"), "protocol_sha256": "fixture"},
    )
    seal(source)
    result = decision(source, directory(tmp_path, "recommendation"))
    assert result["status"] == "recommended" and not result["production_changed"]
    with pytest.raises(ValueError):
        decision(source, directory(tmp_path, "no_owner"), accept_candidate="first")
    result = decision(
        source,
        directory(tmp_path, "accepted_fixture"),
        accept_candidate="first",
        owner="fixture_owner",
    )
    assert (
        result["status"] == "accepted" and result["candidate_identity"]["run_id"] == "frozen_first"
    )
    assert result["selection_identity_groups"] == ["g1"]


def test_exposure_identity_alias_is_not_mistaken_for_unseen():
    rows = [
        {
            "post_id": "new_post",
            "creator_id": "new_alias",
            "identity_group": "shared_user",
            "caption": "Different fresh caption",
            "creator_role": "pool",
            "provenance": "PUBLIC_OBSERVABLE",
        }
    ]
    result = compare(
        rows,
        [],
        [
            {
                "creator_id": "exposed_creator",
                "identity_group": "shared_user",
                "group_id": "old_group",
            }
        ],
        [
            {
                "post_id": "old_post",
                "creator_id": "exposed_creator",
                "caption": "Earlier exposed text",
            }
        ],
    )
    assert not result[0]["primary_eligible"]
    assert "previous_exploratory_exposure" in result[0]["inclusion_reasons"]


POSTGRES_SOURCE = {
    "transport": "postgres",
    "database": "brandbridge",
    "user": "trainer",
    "host": "127.0.0.1",
    "port": 5433,
}


def test_postgres_export_without_injected_reader_is_unavailable(tmp_path):
    # app.ml never imports the database layer; the caller must supply the pool reader.
    result = export(dict(POSTGRES_SOURCE), tmp_path)
    assert result["status"] == "unavailable"
    assert not (tmp_path / "source_records.jsonl").exists()


def test_postgres_export_uses_injected_reader(tmp_path):
    import pandas as pd

    seen = []

    def reader(source):
        seen.append((source.host, source.port, source.database, source.user))
        frame = pd.DataFrame(
            [{"post_id": "p1", "caption": "नमस्ते", "category": "food", "data_provenance": "SYNTHETIC"}]
        )
        return frame, {"source_identity": "fixture"}

    result = export(dict(POSTGRES_SOURCE), tmp_path, pool_reader=reader)
    assert seen == [("127.0.0.1", 5433, "brandbridge", "trainer")]
    assert result["status"] == "exported" and result["records"] == 1
    assert result["source_identity"] == "fixture"
    row = json.loads((tmp_path / "source_records.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert row["sampling_category"] == "food" and row["provenance"] == "SYNTHETIC"
    assert row["caption"] == "नमस्ते"
