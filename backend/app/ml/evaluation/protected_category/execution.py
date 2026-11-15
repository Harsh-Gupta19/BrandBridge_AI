"""Formal gate around existing sequential batch execution; never default inference."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import model_validator

from app.ml.inference.colab_batch.inputs import BatchConfig
from app.ml.inference.colab_batch.preflight import code_identity, references
from app.ml.inference.colab_batch.session import BatchSession

from .common import exposure, file_hash, json_verified
from .protocol import validate_package


class FormalConfig(BatchConfig):
    purpose: Literal["held_out_selection", "untouched_confirmation"]

    @model_validator(mode="after")
    def exploratory_only(self):
        # Explicit separate class; the existing exploratory BatchConfig gate is unchanged.
        if not self.candidate_ids or not set(self.candidate_ids) <= set(self.readiness_runs):
            raise ValueError("Explicit readiness references required for every formal candidate")
        return self


def loader(config):
    path = Path(config.input_csv)
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    population = json.loads(raw)
    rows = []
    for i, r in enumerate(population):
        if not isinstance(r["caption"], str) or not r["caption"].strip():
            raise ValueError("Frozen inference captions must be nonblank strings")
        rows.append(
            {
                "row_id": f"{sha}:{i}",
                "row_position": i,
                "supplied_id": r["sample_id"],
                "caption": r["caption"],
                "caption_sha256": hashlib.sha256(r["caption"].encode()).hexdigest(),
                "metadata": {k: r[k] for k in ["creator_id", "group_id", "provenance"]},
                "input_status": "pending",
            }
        )
    return rows, {
        "source_path": str(path),
        "source_sha256": sha,
        "source_bytes": len(raw),
        "columns": ["sample_id", "caption"],
        "total_rows": len(rows),
        "selected_rows": len(rows),
        "blank_rows": 0,
        "row_ids": [r["row_id"] for r in rows],
        "purpose": config.purpose,
        "parsing": {"format": "frozen_json", "population": "all_sampled"},
    }


def configure(runtime: dict):
    package = Path(runtime["evaluation_package"])
    manifest, p, _, _ = validate_package(package, runtime["evaluation_manifest_sha256"])
    if manifest.get("code_bundle_sha256") and (
        not runtime.get("code_bundle")
        or file_hash(Path(runtime["code_bundle"])) != manifest["code_bundle_sha256"]
    ):
        raise ValueError("Code bundle differs from frozen evaluation identity")
    register = json.loads((package / "candidate_register.json").read_text())
    ids = [c["candidate_id"] for c in register["candidates"]]
    original = Path(runtime["register_path"])
    if file_hash(original) != manifest["original_register_sha256"]:
        raise ValueError("Runtime register differs from frozen original register")
    inf = p["inference"]
    config = FormalConfig(
        artifact_root=runtime["artifact_root"],
        output_root=runtime["output_root"],
        staging_root=runtime.get("staging_root", "/content/brandbridge_final_evaluation"),
        code_bundle=runtime.get("code_bundle"),
        input_csv=str(package / "inputs.json"),
        purpose=p["evaluation_role"],
        row_limit=None,
        candidate_ids=ids,
        device=inf["device"],
        batch_size=inf["batch_size"],
        persistence_chunk_size=inf["chunk_size"],
        readiness_runs=runtime["readiness_runs"],
        resume_run=runtime.get("resume_run"),
        retry_failed=runtime.get("retry_failed", False),
        register_path=str(original),
    )
    specs, refs = references(config)
    frozen = {c["candidate_id"]: c for c in register["candidates"]}
    if any(s["candidate"] != frozen[k] for k, s in specs.items()):
        raise ValueError("Ready candidate differs from frozen protocol candidate")
    return config, manifest, p, refs


def validate(runtime):
    config, manifest, p, refs = configure(runtime)
    from app.ml.inference.colab_readiness.runtime import check_resources, environment

    env = environment(Path(config.staging_root))
    specs, _ = references(config)
    for spec in specs.values():
        check_resources(spec, env, copying=True)
    return {
        "environment": env,
        "ready": True,
        "role": p["evaluation_role"],
        "protocol_sha256": manifest["protocol_sha256"],
        "samples": len(manifest["sample_ids"]),
        "primary_rows": len(manifest["primary_sample_ids"]),
        "candidates": config.candidate_ids,
        "readiness_refs": refs,
        "code": code_identity(config),
        "inference_executed": False,
        "primary_scenario": p["primary_scenario"],
    }


def predict(runtime, *, explicit_predict=False, executor=None):
    if explicit_predict is not True:
        raise ValueError(
            "PREDICT must be explicitly enabled after protocol/data review; default VALIDATE runs no inference"
        )
    config, m, p, _ = configure(runtime)
    contract = {
        "evaluation_manifest_sha256": runtime["evaluation_manifest_sha256"],
        "protocol_sha256": m["protocol_sha256"],
        "labels_sha256": m["labels_sha256"],
        "inference_settings": p["inference"],
    }
    session = BatchSession(config, input_loader=loader, execution_contract=contract)
    specs, _ = references(config)
    session.manifest["formal_artifacts"] = {
        key: {
            role: {"bytes": r["bytes"], "sha256": r["sha256"]}
            for role, r in spec["sources"].items()
        }
        for key, spec in specs.items()
    }
    session.save()
    exposure(
        session.drive,
        m["cohort_id"],
        "formal_prediction_started",
        predictions=True,
        details={"role": p["evaluation_role"], "recovery": bool(config.resume_run)},
    )
    session.run(executor=executor)
    records = session.consolidate()
    complete = all(r["execution_status"] == "success" for r in records)
    session.manifest["evaluation_status"] = (
        "predictions_complete" if complete else "incomplete_non_comparable"
    )
    session.save()
    json_verified(
        session.drive / "formal_readiness.json",
        {
            "complete": complete,
            "authoritative_report_allowed": complete,
            "evaluation_manifest_sha256": runtime["evaluation_manifest_sha256"],
            "prediction_run": str(session.drive),
            "partial_scores_shown": False,
        },
    )
    return {"prediction_run": str(session.drive), "complete": complete, "scores_shown": False}
