"""Explicit protocol decisions and immutable final-input freeze. No implicit approval."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ml.inference.category_review.core import definitions

from .common import (
    ROOT,
    digest,
    exposure,
    file_hash,
    json_verified,
    now,
    seal,
    verify_seal,
    write_verified,
)
from .preparation import timestamp, validate_annotations, validate_single_annotations


class Protocol(BaseModel):
    model_config = ConfigDict(extra="forbid")
    protocol_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    evaluation_role: Literal["held_out_selection", "untouched_confirmation"] | None = None
    intended_product_use: str | None = None
    primary_scenario: Literal["original_23", "reduced_12"] | None = None
    primary_metric: Literal["fixed_label_macro_f1"] = "fixed_label_macro_f1"
    secondary_metrics: list[str] = Field(
        default_factory=lambda: [
            "accuracy",
            "weighted_f1",
            "creator_average_accuracy",
            "supported_macro_f1",
            "per_category",
            "false_positives_negatives",
        ]
    )
    annotation_policy_version: str | None = None
    annotation_review_mode: Literal["independent_two_reviewers", "single_reviewer"] = (
        "independent_two_reviewers"
    )
    exposure_history_complete: bool = False
    reserved_test_role: (
        Literal[
            "preserve_untouched_confirmation",
            "held_out_selection",
            "untouched_confirmation",
            "not_used",
        ]
        | None
    ) = None
    near_duplicate_risk_acknowledged: bool = False
    uncertainty: dict = Field(
        default_factory=lambda: {
            "method": "paired_identity_group_bootstrap",
            "seed": 42,
            "repetitions": 1000,
            "confidence": 0.95,
            "minimum_groups": None,
        }
    )
    selection_policy: dict | None = None
    practical_constraints: dict = Field(
        default_factory=lambda: {"status": "unresolved", "limits": {}}
    )
    frozen_bindings: dict | None = None
    approval: dict | None = None
    changes_since_previous_version: dict = Field(
        default_factory=lambda: {
            "previous_protocol": None,
            "results_previously_seen": False,
            "reason": "Initial draft",
        }
    )
    inference: dict = Field(
        default_factory=lambda: {
            "device": "cuda",
            "precision": "float32",
            "batch_size": 1,
            "chunk_size": 25,
            "population": "all_sampled",
        }
    )
    zero_division: Literal[0] = 0
    missing_support_policy: Literal["fixed_denominator_flag_unsupported"] = (
        "fixed_denominator_flag_unsupported"
    )
    failure_policy: Literal["block_primary_comparison_until_complete"] = (
        "block_primary_comparison_until_complete"
    )
    primary_provenance: Literal["PUBLIC_OBSERVABLE"] = "PUBLIC_OBSERVABLE"
    confirmation_decision: str | None = None


def approval_content(protocol: dict):
    return digest({k: v for k, v in protocol.items() if k != "approval"})


def readiness(protocol: dict):
    p = Protocol.model_validate(protocol).model_dump()
    errors = []
    for key in [
        "evaluation_role",
        "intended_product_use",
        "primary_scenario",
        "annotation_policy_version",
        "reserved_test_role",
        "selection_policy",
        "frozen_bindings",
    ]:
        if not p.get(key):
            errors.append("Resolve protocol field: " + key)
    if not p["exposure_history_complete"]:
        errors.append(
            "Exposure history must be explicitly audited complete; do not claim untouched data otherwise"
        )
    if not p["near_duplicate_risk_acknowledged"]:
        errors.append("Acknowledge unassessed near-duplicate/semantic overlap risk")
    u = p["uncertainty"]
    if (
        u.get("method") != "paired_identity_group_bootstrap"
        or not isinstance(u.get("minimum_groups"), int)
        or u["minimum_groups"] < 2
        or not isinstance(u.get("repetitions"), int)
        or u["repetitions"] < 1
        or not 0 < u.get("confidence", 0) < 1
    ):
        errors.append(
            "Predeclare valid paired bootstrap seed, repetitions, confidence and minimum_groups (no universal adequacy claim)"
        )
    policy = p["selection_policy"] or {}
    if policy.get("rule") != "paired_ci_dominance" or not isinstance(
        policy.get("minimum_supported_categories"), int
    ):
        errors.append(
            "Predeclare selection_policy rule=paired_ci_dominance and minimum_supported_categories; no automatic tie breaker"
        )
    if policy.get("tie_policy") != "unresolved":
        errors.append("Predeclare tie_policy=unresolved")
    inf = p["inference"]
    if (
        inf.get("precision") != "float32"
        or inf.get("device") not in {"cpu", "cuda"}
        or not isinstance(inf.get("batch_size"), int)
        or inf["batch_size"] < 1
        or not isinstance(inf.get("chunk_size"), int)
        or inf["chunk_size"] < 1
        or inf.get("population") != "all_sampled"
    ):
        errors.append("Invalid frozen inference policy")
    if not isinstance(u.get("seed"), int):
        errors.append("Bootstrap seed must be an explicit integer")
    if policy.get("minimum_supported_categories") is not None and (
        not isinstance(policy["minimum_supported_categories"], int)
        or not 1
        <= policy["minimum_supported_categories"]
        <= (23 if p["primary_scenario"] == "original_23" else 12)
    ):
        errors.append(
            "minimum_supported_categories must lie within the declared primary target vocabulary"
        )
    for key, value in p["practical_constraints"].get("limits", {}).items():
        if (
            key
            not in {
                "load_seconds",
                "inference_seconds",
                "peak_process_rss_bytes",
                "peak_cuda_allocated_bytes",
            }
            or not isinstance(value, (int, float))
            or value <= 0
        ):
            errors.append("Invalid explicit practical constraint: " + key)
    a = p["approval"] or {}
    if (
        a.get("status") != "approved"
        or not a.get("owner")
        or a.get("content_hash") != approval_content(p)
    ):
        errors.append(
            "Explicit approval record required with owner, status=approved and matching approval content hash"
        )
    try:
        timestamp(a.get("reviewed_at"), "approval.reviewed_at")
    except ValueError:
        errors.append("Approval reviewed_at must be timezone-aware ISO timestamp")
    if (
        p["evaluation_role"] == "untouched_confirmation"
        and p["changes_since_previous_version"]["results_previously_seen"]
    ):
        errors.append("Previously exposed results cannot be called untouched confirmation")
    if p["evaluation_role"] == "untouched_confirmation" and not p["confirmation_decision"]:
        errors.append(
            "Confirmation requires an explicit accepted prior product decision; never choose a winner on confirmation"
        )
    return {
        "ready": not errors,
        "blockers": errors,
        "approval_content_hash": approval_content(p),
        "protocol": p,
    }


def freeze(config, target):
    p = json.loads(Path(config["protocol"]).read_text())
    check = readiness(p)
    if not check["ready"]:
        required = ["sampling_package"] + (
            ["adjudication"]
            if check["protocol"]["annotation_review_mode"] == "independent_two_reviewers"
            else []
        )
        for key in required:
            if not config.get(key) or not Path(config[key]).exists():
                check["blockers"].append("Missing preparation/annotation input: " + key)
        if check["protocol"]["annotation_review_mode"] == "single_reviewer":
            if (
                not config.get("single_reviewer_csv")
                or not Path(config["single_reviewer_csv"]).is_file()
            ):
                check["blockers"].append("Completed single_reviewer_csv is required")
        elif len(config.get("reviewers", [])) != 2 or any(
            not Path(path).is_file() for path in config.get("reviewers", [])
        ):
            check["blockers"].append("Two completed independent reviewer files are required")
        check["output"] = str(target)
        json_verified(target / "readiness.json", check)
        return check
    p = check["protocol"]
    package = Path(config["sampling_package"])
    verify_seal(package)
    sampling = json.loads((package / "sampling_manifest.json").read_text())
    if sampling["role"] != p["evaluation_role"]:
        raise ValueError("Sampling role and protocol role differ")
    previous = p["changes_since_previous_version"].get("previous_protocol")
    if previous:
        old = json.loads(Path(previous).read_text())
        if old["version"] == p["version"] or not p["changes_since_previous_version"].get("reason"):
            raise ValueError("Protocol/label changes require a new version and documented reason")
    if not sampling["source_summary"].get("exposure_history_complete"):
        raise ValueError("Overlap audit did not establish complete exposure history")
    source_identity = json.loads(Path(config["source_inventory"]).read_text())
    if (
        source_identity.get("status") != "exported"
        or source_identity.get("transaction_read_only") is not True
    ):
        raise ValueError("Verified read-only exported source inventory required")
    if file_hash(Path(config["source_records"])) != sampling["source_summary"]["raw_source_sha256"]:
        raise ValueError("Raw source export differs from audited source")
    rows = json.loads((package / "private_samples.json").read_text())
    if (
        any(r["creator_role"] == "test_only" for r in rows)
        and p["reserved_test_role"] != p["evaluation_role"]
    ):
        raise ValueError("Protected creator assignments have no matching explicitly approved role")
    if any(r["provenance"] != p["primary_provenance"] for r in rows):
        raise ValueError("Do not silently mix provenance in primary cohort")
    defs = definitions(config.get("scenario_paths"))
    if p["frozen_bindings"] != input_bindings(config, defs):
        raise ValueError(
            "Approved input/label/artifact bindings changed; bind and review a new protocol version"
        )
    files = annotation_files(config, p["annotation_review_mode"])
    if p["annotation_review_mode"] == "single_reviewer":
        labels = validate_single_annotations(
            package, files[0], p["annotation_policy_version"], defs
        )
    else:
        labels = validate_annotations(
            package, files[:2], files[2], p["annotation_policy_version"], defs
        )
    if not any(r["primary_included"] for r in labels):
        raise ValueError("No adjudicated clear caption-supported primary rows")
    register = json.loads(Path(config["register"]).read_text())
    candidates = register["candidates"]
    original_labels = defs["original_23"]["definition"]["evaluation_labels"]
    if (
        len(original_labels) != 23
        or len(defs["reduced_12"]["definition"]["evaluation_labels"]) != 12
        or any(c["trained_class_order"] != original_labels for c in candidates)
    ):
        raise ValueError("Frozen candidate/taxonomy label order or fixed denominators differ")
    if p["evaluation_role"] == "untouched_confirmation":
        decision = json.loads(Path(p["confirmation_decision"]).read_text())
        if decision.get("status") != "accepted" or not decision.get("selected_candidate"):
            raise ValueError("Confirmation needs an accepted selected-candidate decision")
        if not decision.get("selection_identity_groups") or set(
            decision["selection_identity_groups"]
        ) & {r["group_id"] for r in labels}:
            raise ValueError(
                "Confirmation groups overlap prior selection or prior group evidence is missing"
            )
        if not decision.get("selection_profile_user_ids") or set(
            decision["selection_profile_user_ids"]
        ) & {r["identity_group"] for r in labels}:
            raise ValueError(
                "Confirmation profile identities overlap selection or profile identity evidence is missing"
            )
        candidates = [c for c in candidates if c["candidate_id"] == decision["selected_candidate"]]
        if len(candidates) != 1:
            raise ValueError("Confirmation candidate differs from frozen register")
    inputs = [
        {
            "sample_id": r["row_id"],
            "caption": r["caption"],
            "creator_id": r["creator_id"],
            "group_id": r["group_id"],
            "provenance": r["provenance"],
        }
        for r in labels
    ]
    json_verified(target / "inputs.json", inputs)
    json_verified(target / "labels.json", labels)
    json_verified(target / "protocol.json", p)
    json_verified(
        target / "candidate_register.json",
        {"candidates": candidates, "dataset": register["dataset"]},
    )
    json_verified(target / "taxonomies.json", defs)
    from app.ml.training.category_classification.config import provenance

    executable_files = [
        p
        for folder in [
            "evaluation/protected_category",
            "inference/colab_readiness",
            "inference/colab_batch",
            "inference/category_console",
            "training/category_classification",
            "inference/category_review",
        ]
        for p in (ROOT / "backend/app/ml" / folder).rglob("*.py")
        if not ("category_console" in p.parts and p.name in {"web.py", "service.py", "worker.py"})
    ]
    executable_files += [
        ROOT / "backend/app/ml" / p
        for p in [
            "inference/category_files.py",
            "inference/category_classification.py",
            "evaluation/category_classification.py",
        ]
    ]
    code_hashes = {str(p.relative_to(ROOT)): file_hash(p) for p in executable_files}

    manifest = {
        "cohort_id": sampling["cohort_id"],
        "evaluation_role": p["evaluation_role"],
        "frozen_utc": now(),
        "protocol_sha256": file_hash(target / "protocol.json"),
        "inputs_sha256": file_hash(target / "inputs.json"),
        "labels_sha256": file_hash(target / "labels.json"),
        "taxonomy_sha256": file_hash(target / "taxonomies.json"),
        "candidate_register_sha256": file_hash(target / "candidate_register.json"),
        "original_register_sha256": file_hash(Path(config["register"])),
        "annotation_review_mode": p["annotation_review_mode"],
        "annotation_limitations": [
            "One reviewer; no independent review or adjudication; inter-reviewer agreement unavailable"
        ]
        if p["annotation_review_mode"] == "single_reviewer"
        else [],
        "annotation_files": {
            str(Path(path)): file_hash(Path(path))
            for path in annotation_files(config, p["annotation_review_mode"])
        },
        "sampling_manifest": sampling,
        "source_identity": source_identity,
        "source_inventory_sha256": file_hash(Path(config["source_inventory"])),
        "sampling_package_hash": file_hash(package / "checksums.json"),
        "sample_ids": [r["sample_id"] for r in inputs],
        "group_assignments": {r["sample_id"]: r["group_id"] for r in inputs},
        "profile_identity_assignments": {r["row_id"]: r["identity_group"] for r in labels},
        "primary_sample_ids": [r["row_id"] for r in labels if r["primary_included"]],
        "protected_boundary": "Frozen protocol; no predictions yet; selection evaluation is not independent final confirmation",
        "exposure_status": {
            "predictions_seen_before_freeze": p["changes_since_previous_version"][
                "results_previously_seen"
            ],
            "results_seen_before_freeze": p["changes_since_previous_version"][
                "results_previously_seen"
            ],
        },
        "code": provenance(),
        "code_execution_hashes": code_hashes,
        "code_bundle_sha256": file_hash(Path(config["code_bundle"]))
        if config.get("code_bundle")
        else None,
    }
    for index, path in enumerate(annotation_files(config, p["annotation_review_mode"])):
        write_verified(
            target / "annotation_sources" / (str(index) + ".csv"), Path(path).read_bytes()
        )
    json_verified(target / "evaluation_manifest.json", manifest)
    json_verified(
        target / "readiness.json",
        {
            "ready": True,
            "formal_inference_executed": False,
            "next_action": "Explicit VALIDATE then PREDICT with this manifest hash after review",
        },
    )
    exposure(
        target, sampling["cohort_id"], "labels_and_protocol_frozen_before_inference", labels=True
    )
    seal(target)
    return {
        "ready": True,
        "evaluation_manifest_sha256": file_hash(target / "evaluation_manifest.json"),
        "output": str(target),
    }


def validate_package(package: Path, expected_manifest_sha: str):
    verify_seal(package)
    if file_hash(package / "evaluation_manifest.json") != expected_manifest_sha:
        raise ValueError("Explicit evaluation manifest hash differs")
    m = json.loads((package / "evaluation_manifest.json").read_text())
    for filename, key in [
        ("protocol.json", "protocol_sha256"),
        ("inputs.json", "inputs_sha256"),
        ("labels.json", "labels_sha256"),
        ("taxonomies.json", "taxonomy_sha256"),
        ("candidate_register.json", "candidate_register_sha256"),
    ]:
        if file_hash(package / filename) != m[key]:
            raise ValueError("Frozen identity differs: " + filename)
    for name, sha in m["code_execution_hashes"].items():
        if file_hash(ROOT / name) != sha:
            raise ValueError("Frozen executable code differs: " + name)
    p = json.loads((package / "protocol.json").read_text())
    check = readiness(p)
    if not check["ready"]:
        raise ValueError("Frozen protocol decisions unresolved: " + str(check["blockers"]))
    inputs = json.loads((package / "inputs.json").read_text())
    labels = json.loads((package / "labels.json").read_text())
    if (
        [r["sample_id"] for r in inputs] != m["sample_ids"]
        or [r["row_id"] for r in labels] != m["sample_ids"]
        or len(set(m["sample_ids"])) != len(inputs)
    ):
        raise ValueError("Frozen population alignment differs")
    if [r["row_id"] for r in labels if r["primary_included"]] != m["primary_sample_ids"]:
        raise ValueError("Primary inclusion population differs")
    return m, p, inputs, labels


def draft(config, target):
    """Concrete immutable proposal, explicitly distinct from an approved freeze."""
    package = Path(config["sampling_package"])
    verify_seal(package)
    sampling = json.loads((package / "sampling_manifest.json").read_text())
    p = json.loads(Path(config["protocol"]).read_text())
    check = readiness(p)
    register = json.loads(Path(config["register"]).read_text())
    json_verified(target / "protocol.draft.json", check["protocol"])
    proposal = {
        "status": "proposal_not_approved_not_frozen_for_inference",
        "cohort_id": sampling["cohort_id"],
        "source_identity": json.loads(Path(config["source_inventory"]).read_text()),
        "sampling_manifest_sha256": file_hash(package / "sampling_manifest.json"),
        "sample_ids": sampling["selected_ids"],
        "identity_groups": sampling["group_assignments"],
        "private_samples_sha256": sampling["private_samples_sha256"],
        "final_label_hash": None,
        "protocol_draft_sha256": file_hash(target / "protocol.draft.json"),
        "candidate_identities": register["candidates"],
        "reference_fingerprints": register["dataset"],
        "taxonomy_definitions": definitions(),
        "exposure_history_complete": sampling["source_summary"]["exposure_history_complete"],
        "readiness": check,
        "created_utc": now(),
    }
    json_verified(target / "proposal_manifest.json", proposal)
    content = (
        f"# Proposed held-out caption evaluation\n\nStatus: draft; no approval, final labels or inference.\n\nSelected {sampling['posts']} captions across {sampling['groups']} groups from the recorded public-observable overlap-screened frame. This is a group-capped convenience sample, not deployment prevalence or a sample-size adequacy claim.\n\nSource role test_only remains preserved; campaign Test and pair labels are unrelated and unused.\n\nThe team must choose original_23 or reduced_12 as primary product scenario. Fixed-label macro-F1 is proposed; historical original-23 Development LR selection remains unchanged.\n\n## Missing decisions\n\n"
        + "\n".join("- " + v for v in check["blockers"])
        + (
            "\n\nComplete the declared single-reviewer labels before an approved freeze. This proposal cannot pass PREDICT validation.\n"
            if check["protocol"]["annotation_review_mode"] == "single_reviewer"
            else "\n\nComplete two independent blind reviews and adjudication before an approved freeze. This proposal cannot pass PREDICT validation.\n"
        )
    )
    write_verified(target / "protocol.md", content)
    seal(target)
    return {
        "output": str(target),
        "status": proposal["status"],
        "sampled": sampling["posts"],
        "groups": sampling["groups"],
        "blockers": check["blockers"],
    }


def input_bindings(config, defs=None):
    defs = defs or definitions(config.get("scenario_paths"))
    package = Path(config["sampling_package"])
    return {
        "source_inventory_sha256": file_hash(Path(config["source_inventory"])),
        "raw_source_sha256": file_hash(Path(config["source_records"])),
        "sampling_package_sha256": file_hash(package / "checksums.json"),
        "private_population_sha256": file_hash(package / "private_samples.json"),
        "annotation_file_sha256": {
            str(i): file_hash(Path(path)) for i, path in enumerate(annotation_files(config))
        },
        "original_candidate_register_sha256": file_hash(Path(config["register"])),
        "taxonomy_hashes": {s: v["sha256"] for s, v in defs.items()},
    }


def bind_protocol(config, target):
    p = Protocol.model_validate(json.loads(Path(config["protocol"]).read_text())).model_dump()
    p["frozen_bindings"] = input_bindings(config)
    p["approval"] = None
    json_verified(target / "protocol.bound_draft.json", p)
    check = readiness(p)
    json_verified(target / "readiness.json", check)
    seal(target)
    return {
        "output": str(target),
        "approval_content_hash": check["approval_content_hash"],
        "blockers": check["blockers"],
    }


def annotation_files(config, mode=None):
    if mode is None:
        mode = json.loads(Path(config["protocol"]).read_text()).get(
            "annotation_review_mode", "independent_two_reviewers"
        )
    if mode == "single_reviewer":
        if not config.get("single_reviewer_csv"):
            raise ValueError("Configure single_reviewer_csv")
        return [Path(config["single_reviewer_csv"])]
    return [Path(p) for p in [*config["reviewers"], config["adjudication"]]]
