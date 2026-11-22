"""Register the staged Output01/02/03 bundles in model_versions (status candidate; idempotent).

Every field comes from the pinned selection locks and the verified bundle files; no model is
loaded. Bundles are verified against their SHA-256 pins first. ``artifact_path`` records where the
bundle lives (a local folder now, an Azure Blob URL later) and never a credential: a URL with a
query string (e.g. a SAS token) is refused. Registration never changes an existing row: the same
model_version is reported as already registered. Activation is a separate, approved step.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import content_policy as policy
from app.core import taxonomy
from app.ml.inference import output01_ac_assets as o1_assets
from app.ml.inference import output02_03_assets as aux_assets
from app.models.model_version import ModelVersion
from app.repositories.content_intelligence_repo import CONTENT_TASKS
from app.schemas.output01_ac import SCHEMA_VERSION as OUTPUT01_SCHEMA

VALIDATION_STATUS = "not_human_reviewed"
STAMP = re.compile(r"(\d{8}T\d{6})(\d*)Z")


class RegistrationError(ValueError):
    pass


@dataclass
class Registration:
    output_type: str
    fields: dict[str, Any] = field(default_factory=dict)


def _artifact_path(bundle: Path, artifact_uri: str | None) -> str:
    value = artifact_uri or str(Path(bundle).resolve())
    if "?" in value or re.search(r"(sig|se|sv|sp)=", value, re.I):
        raise RegistrationError("artifact_path must not carry a query string or credential.")
    return value


def _stamp(text: str) -> datetime | None:
    found = STAMP.search(text)
    return datetime.strptime(found.group(1), "%Y%m%dT%H%M%S").replace(tzinfo=UTC) if found else None


def _trained_at(version_text: str, override: datetime | None) -> tuple[datetime, str]:
    """The given date, else the timestamp in the version string; never a guess from file times."""
    if override:
        return (override if override.tzinfo else override.replace(tzinfo=UTC)), "given"
    stamped = _stamp(version_text)
    if stamped:
        return stamped, "model_version_timestamp"
    raise RegistrationError(
        "No training date in the model version; pass it explicitly (e.g. --trained-at-01).")


def output01(bundle: Path, encoder: Path, *, artifact_uri: str | None = None,
             trained_at: datetime | None = None,
             trained_at_source: str | None = None) -> Registration:
    if trained_at is None:  # the Output01 release name carries no training date
        raise RegistrationError("Output01 needs its training date: pass --trained-at-01 YYYY-MM-DD.")
    lock = o1_assets.selection_lock()
    metadata = o1_assets.verify_assets(bundle, encoder, lock=lock)
    config = metadata["config"]
    when, source = _trained_at(lock["release"], trained_at)
    if trained_at_source:  # e.g. "git_first_commit_upper_bound:<commit>" when no exact date exists
        source = trained_at_source[:120]
    return Registration("OUTPUT01", {
        "model_version": metadata["model_version"], "algorithm": config["type"],
        "feature_version": metadata["preprocessing"]["version"], "trained_at": when,
        "taxonomy_version": taxonomy.version(), "output_schema_version": OUTPUT01_SCHEMA,
        "encoder_name": policy.ENCODER_NAME, "encoder_revision": policy.ENCODER_REVISION,
        "manifest_sha256": lock["bundle_manifest_sha256"],
        "artifact_path": _artifact_path(bundle, artifact_uri),
        "unavailable_label_ids": sorted(config["thresholds"]["_suppressed_subject_tag_ids"]),
        "metrics": {
            "validation_status": VALIDATION_STATUS, "trained_at_source": source,
            "model_taxonomy_version": config["taxonomy_version"],
            "release": lock["release"], "workflow": lock["workflow"],
            "bundle_id": lock["bundle_id"], "annotation_policy": lock["annotation_policy"],
            "head_epochs_zero_based": lock["head_epochs_zero_based"],
        },
    })


def auxiliary(output: str, bundle: Path, *, artifact_uri: str | None = None,
              trained_at: datetime | None = None) -> Registration:
    aux_assets.verify(output, bundle)
    lock = aux_assets.selection(output)
    version = aux_assets.version(output)
    when, source = _trained_at(lock["source_version"], trained_at)
    metrics: dict[str, Any] = {"validation_status": VALIDATION_STATUS, "trained_at_source": source,
                               "source_version": lock["source_version"],
                               "model_taxonomy_version": "v1.0"}
    if output == "02":
        data = json.loads((Path(bundle) / "bundle.json").read_text())
        unattainable = sorted(
            f"{cls}:{band}" for cls, bands in data["thresholds"].items()
            for band in ("high", "medium") if bands[band]["threshold"] > 1)
        metrics.update(classifier=data["model"] + "_" + data["variant"],
                       classifier_unattainable_bands=unattainable,
                       thresholds={cls: {b: bands[b]["threshold"] for b in ("high", "medium")}
                                   for cls, bands in data["thresholds"].items()})
        algorithm, feature = "rules+" + data["model"] + "_" + data["variant"], "output01_preprocess_v1"
        encoder = (policy.ENCODER_NAME, policy.ENCODER_REVISION)  # reads Output01's query vector
    else:
        config = json.loads((Path(bundle) / "config.json").read_text())
        metrics.update(method=config["method"], feature_version=config["feature_version"],
                       routing_version=config["routing_version"],
                       review_threshold=config["review_threshold"])
        algorithm, feature = "script_char_tfidf_lr", config["preprocessing_version"]
        encoder = (None, None)  # Output03 uses no text encoder
    return Registration("COMMERCIAL_INTENT" if output == "02" else "LANGUAGE", {
        "model_version": version, "algorithm": algorithm, "feature_version": feature,
        "trained_at": when, "taxonomy_version": taxonomy.version(),
        "output_schema_version": "output" + output + "_shadow_v1",
        "encoder_name": encoder[0], "encoder_revision": encoder[1],
        "manifest_sha256": lock["bundle_manifest_sha256"],
        "artifact_path": _artifact_path(bundle, artifact_uri),
        "unavailable_label_ids": [], "metrics": metrics,
    })


class ContentModelRegistry:
    def __init__(self, db: Session) -> None:
        self.db = db

    def register(self, registrations: list[Registration]) -> list[dict[str, Any]]:
        results = []
        for reg in registrations:
            task = CONTENT_TASKS[reg.output_type]
            existing = self.db.scalar(select(ModelVersion).where(
                ModelVersion.model_version == reg.fields["model_version"]))
            if existing is not None:
                if existing.task != task:
                    raise RegistrationError("model_version is registered for another task.")
                results.append({"output_type": reg.output_type, "id": str(existing.id),
                                "status": existing.status, "result": "already_registered"})
                continue
            row = ModelVersion(id=uuid4(), task=task, status="candidate", is_active=False,
                               **reg.fields)
            self.db.add(row)
            self.db.flush()
            results.append({"output_type": reg.output_type, "id": str(row.id),
                            "status": "candidate", "result": "registered"})
        self.db.commit()
        return results
