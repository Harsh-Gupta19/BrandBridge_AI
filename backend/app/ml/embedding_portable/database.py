"""Local-only export and transactional import into existing embedding tables."""

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import sqlalchemy as sa

from app.ml.embedding_portable.bundle import (
    FORMAT,
    load_bundle,
    seal,
    source_record,
    validate_result,
    validate_settings,
    write_json,
)
from app.ml.embedding_portable.inference import read_records
from app.ml.embedding_worker.sources import Source, read_sources
from app.ml.embedding_worker.worker import (
    claim_job,
    configuration_lock,
    fingerprint,
    get_configuration,
    persist_source,
)
from app.models import CreatorContentItem, CreatorProfile
from app.models.text_embedding import EmbeddingRun


def export_sources(
    session_factory, output, *, kinds=("caption", "bio"), include_synthetic=False, limit=None
):
    with session_factory() as session:
        sources, coverage = read_sources(
            session, kinds=kinds, include_synthetic=include_synthetic, limit=limit
        )
    rows = [source_record(source) for source in sources]
    bundle = dict(
        format=FORMAT,
        created_at=datetime.now(UTC).isoformat(),
        sources=rows,
        bundle_hash=seal(rows),
        coverage=coverage,
    )
    write_json(output, bundle)
    print(f"Exported {len(rows)} sources to {output}")
    return bundle


class RecordedEncoder:
    def __init__(self, settings):
        self.recorded = settings

    def settings(self):
        return self.recorded


def import_results(engine, session_factory, bundle_path, directory, *, operator, commit=False):
    if not operator.strip() or len(operator.strip()) > 160:
        raise ValueError("Operator must contain 1 to 160 characters")
    bundle = load_bundle(bundle_path)
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("format") != FORMAT or manifest.get("status") != "COMPLETED":
        raise ValueError("Inference is incomplete")
    if manifest["bundle_hash"] != bundle["bundle_hash"]:
        raise ValueError("Results belong to another export")
    settings = manifest["configuration"]
    validate_settings(settings)
    if seal(settings) != manifest["configuration_hash"]:
        raise ValueError("Configuration hash mismatch")
    records = read_records(directory / "results.jsonl")
    keys = {row["key"] for row in bundle["sources"]}
    if set(records) != keys or len(records) != manifest["sources"]:
        raise ValueError("Missing or unexpected result sources")
    if seal(list(records.values())) != manifest["results_hash"]:
        raise ValueError("Results hash mismatch")
    validated = {
        row["key"]: validate_result(row, records[row["key"]], settings) for row in bundle["sources"]
    }
    if sum(len(chunks) for chunks, _ in validated.values()) != manifest["chunks"]:
        raise ValueError("Chunk count mismatch")
    counts = dict(selected=len(keys), ready=0, skipped=0, failed=0, stale=0, chunks_written=0)
    # Entire import is atomic. Both dry runs and commits validate under source row locks.
    with configuration_lock(engine, fingerprint(settings)):
        with session_factory() as session:
            try:
                config = get_configuration(session, RecordedEncoder(settings))
                run_id = uuid4()
                run = EmbeddingRun(
                    id=run_id,
                    configuration_id=config.id,
                    operator=operator.strip(),
                    status="RUNNING",
                    runtime=dict(
                        portable=True,
                        remote_device=manifest["device"],
                        bundle_hash=bundle["bundle_hash"],
                    ),
                    counts=counts.copy(),
                )
                session.add(run)
                session.flush()
                for row in bundle["sources"]:
                    source = Source(
                        row["key"],
                        row["kind"],
                        UUID(row["creator_id"]),
                        UUID(row["content_id"]) if row["content_id"] else None,
                        row["text"],
                        row["provenance"],
                    )
                    model = CreatorContentItem if source.kind == "caption" else CreatorProfile
                    live = session.scalar(
                        sa.select(model)
                        .where(model.id == (source.content_id or source.creator_id))
                        .with_for_update()
                    )
                    if live is None:
                        raise ValueError(f"Source was deleted: {source.key}")
                    text = live.caption if source.kind == "caption" else live.bio
                    owner = live.creator_id if source.kind == "caption" else live.id
                    if (
                        text != source.text
                        or owner != source.creator_id
                        or str(live.data_provenance) != source.provenance
                    ):
                        raise ValueError(
                            f"Source text, owner or provenance changed: {source.key}; export again"
                        )
                    job_id, needed = claim_job(session, config.id, run_id, source)
                    if not needed:
                        counts["skipped"] += 1
                        continue
                    chunks, vectors = validated[source.key]
                    if not persist_source(
                        session, job_id, config.id, settings["dimensions"], source, chunks, vectors
                    ):
                        raise ValueError(f"Source changed: {source.key}")
                    counts["ready"] += 1
                    counts["chunks_written"] += len(chunks)
                run.status, run.counts = "COMPLETED", counts.copy()
                run.finished_at = datetime.now(UTC)
                session.flush()
                report = dict(
                    committed=commit,
                    configuration_id=str(config.id),
                    run_id=str(run_id),
                    counts=counts,
                )
                if commit:
                    session.commit()
                else:
                    session.rollback()
            except BaseException:
                session.rollback()
                raise
    print(json.dumps(report, indent=2))
    return report
