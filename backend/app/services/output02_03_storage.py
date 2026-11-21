"""Candidate-only atomic auxiliary storage; never writes marketplace/source labels."""

import json
from pathlib import Path
from uuid import UUID, uuid4

from app.core.output01_inputs import source_input_hash
from app.core.output01_shadow_config import guard_database
from app.ml.inference.output02_03_assets import selection, verify, version
from app.models.output01_storage import hash_bytes
from app.repositories.output02_03_repo import AuxiliaryRepository
from app.schemas.output01_storage import ModelRegistration
from app.schemas.output02_03 import CommercialPrediction, LanguagePrediction
from app.services.output01_storage import Output01StorageService


def registration(output, bundle):
    verify(output, bundle)
    lock = selection(output)
    if output == "02":
        metadata = json.loads((Path(bundle) / "bundle.json").read_text())
        preprocessing = metadata["config"]["inputs"].get(
            "preprocessing_version", "output01_preprocess_v1"
        )
        encoder = "intfloat/multilingual-e5-small"
        revision = metadata["config"]["embedding"]["revision"]
    else:
        metadata = json.loads((Path(bundle) / "config.json").read_text())
        preprocessing = metadata["preprocessing_version"]
        encoder = "character_tfidf_script_lr"
        revision = "not_applicable"
    return ModelRegistration(
        model_version=version(output),
        task=lock["task"],
        taxonomy_version="v1.0",
        preprocessing_version=preprocessing,
        output_schema_version="output" + output + "_shadow_v1",
        encoder_id=encoder,
        encoder_revision=revision,
        manifest_sha256=lock["bundle_manifest_sha256"],
        storage_uri=Path(bundle).resolve().as_uri(),
        unavailable_label_ids=[],
        metrics={
            "validation_status": "not_human_reviewed" if output == "02" else "frozen_v1",
            "source_model_version": lock["source_version"],
            "activation_authorized": False,
            "selection_reference": "predominantly AI-derived"
            if output == "02"
            else "frozen taxonomy-conformant reference",
            "test_evaluated": False,
        },
    )


class AuxiliaryStorageService:
    def __init__(self, db):
        guard_database(
            db.get_bind().engine.url.render_as_string(hide_password=False), allow_test=True
        )
        self.db = db
        self.repo = AuxiliaryRepository(db)

    def register(self, output, bundle):
        return Output01StorageService(self.db).register_model(registration(output, bundle))

    def persist(self, output, rows, hashes, dependencies=None):
        schema = CommercialPrediction if output == "02" else LanguagePrediction
        rows = [schema.model_validate(r) for r in rows]
        dependencies = dependencies or {}
        try:
            items = self.repo.locked_items([UUID(r.content_item_id) for r in rows])
            values = []
            seen = set()
            for row in rows:
                identity = UUID(row.content_item_id)
                if identity in seen:
                    raise ValueError("Duplicate batch item")
                seen.add(identity)
                item = items.get(identity)
                if (
                    item is None
                    or source_input_hash(item.caption, item.metrics_json) != hashes[identity]
                ):
                    raise ValueError("Input changed during inference; rerun/resume required")
                model = self.repo.model(row.model_version)
                if (
                    model is None
                    or model.status != "candidate"
                    or model.task != selection(output)["task"]
                ):
                    raise ValueError("Registered candidate of the correct task required")
                if (row.taxonomy_version, row.preprocessing_version, row.output_schema_version) != (
                    model.taxonomy_version,
                    model.preprocessing_version,
                    model.output_schema_version,
                ):
                    raise ValueError("Registered runtime schema/version mismatch")
                value = {
                    "id": uuid4(),
                    "content_item_id": identity,
                    "model_version_id": model.id,
                    "input_sha256": hash_bytes(hashes[identity]),
                    "input_index": row.input_index,
                    "status": row.status,
                    "error_code": row.error_code,
                    "needs_review": row.needs_review,
                    "score": row.score,
                }
                if output == "02":
                    p = dependencies.get(identity)
                    if p is not None and (
                        p.content_item_id != identity or p.input_hash != hashes[identity]
                    ):
                        raise ValueError("Prediction dependency revision mismatch")
                    value.update(
                        commercial_intent_id=row.commercial_intent,
                        confidence_band=row.confidence_band,
                        decided_by=row.decided_by,
                        rule_name=row.rule_name,
                        sponsored_candidate=row.organic_or_sponsored_candidate,
                        dependency_prediction_id=p.id if p else None,
                        # Approved: Output02 keeps only its four class probabilities.
                        evidence={"probabilities": row.probabilities} if row.probabilities else {},
                    )
                else:
                    value.update(
                        language_group_id=row.language_group,
                        script=row.script,
                        iso_codes=list(row.iso_languages),
                        label_source=row.label_source,
                        rule_name=row.rule_name,
                        evidence=row.evidence,
                    )
                values.append(value)
            inserted = self.repo.insert_many(output, values)
            self.db.commit()
            return {"inserted": len(inserted), "skipped": len(values) - len(inserted)}
        except Exception:
            self.db.rollback()
            raise

    def append_human(self, request):
        from app.schemas.output02_03_review import AuxiliaryHumanLabel

        request = AuxiliaryHumanLabel.model_validate(request)
        output = "02" if request.head == "commercial_intent" else "03"
        try:
            prediction = self.repo.prediction(output, request.prediction_id)
            if (
                prediction is None
                or prediction.content_item_id != request.content_item_id
                or prediction.input_hash != request.input_hash
            ):
                raise ValueError("Human review revision mismatch")
            latest = self.repo.latest_human(
                request.content_item_id, request.head, request.input_hash
            )
            if request.supersedes_id != (latest.id if latest else None):
                raise ValueError("Supersedes must link latest reviewed revision")
            value = request.model_dump()
            value.update(prediction_table="output" + output)
            label = self.repo.append_human(value)
            self.db.commit()
            from app.services.content_pipeline import after_human_review

            after_human_review(self.db, request.content_item_id)
            return label
        except Exception:
            self.db.rollback()
            raise

    def effective(self, output, item, version, input_hash, head):
        # A stale human label never overrides another caption/hashtag revision.
        human = self.repo.latest_human(item, head, input_hash)
        if human:
            return {"value": human.label_value, "source": "human"}
        prediction = self.repo.current(output, item, version, input_hash)
        return {
            "value": getattr(prediction, head) if prediction is not None else None,
            "source": "model" if prediction is not None else "unknown",
        }
