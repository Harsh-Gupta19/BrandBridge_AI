"""Resumable source-level jobs with short transactions around local inference."""

import gc
import hashlib
import json
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

import numpy as np
import sqlalchemy as sa

from app.ml.embedding_models.base import normalized_vectors
from app.ml.embedding_worker.chunking import make_chunks
from app.ml.embedding_worker.reporting import write_json, write_run_report
from app.ml.embedding_worker.sources import current_text, read_sources, text_hash
from app.models.text_embedding import (
    EmbeddingConfiguration,
    EmbeddingJob,
    EmbeddingRun,
    TextEmbedding,
)


def fingerprint(settings):
    return hashlib.sha256(
        json.dumps(settings, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


@contextmanager
def configuration_lock(engine, key):
    """Session advisory lock: commits during inference must not release the lock."""
    lock_id = int(key[:16], 16)
    if lock_id >= 2**63:
        lock_id -= 2**64
    with engine.connect() as connection:
        acquired = connection.scalar(sa.text("SELECT pg_try_advisory_lock(:key)"), {"key": lock_id})
        connection.commit()
        if not acquired:
            raise RuntimeError("Another worker is using this configuration; try again later")
        try:
            yield
        finally:
            connection.execute(sa.text("SELECT pg_advisory_unlock(:key)"), {"key": lock_id})
            connection.commit()


def get_configuration(session, encoder):
    settings = encoder.settings()
    digest = fingerprint(settings)
    configuration = session.scalar(
        sa.select(EmbeddingConfiguration).where(EmbeddingConfiguration.fingerprint == digest)
    )
    if configuration is None:
        configuration = EmbeddingConfiguration(
            fingerprint=digest,
            model_key=settings["model_key"],
            model_id=settings["model_id"],
            revision=settings["revision"],
            dimensions=settings["dimensions"],
            settings=settings,
        )
        session.add(configuration)
        session.flush()
    return configuration


def claim_job(session, configuration_id, run_id, source):
    job = session.scalar(
        sa.select(EmbeddingJob).where(
            EmbeddingJob.configuration_id == configuration_id,
            EmbeddingJob.source_key == source.key,
            EmbeddingJob.source_hash == source.digest,
        )
    )
    if job is not None and job.status == "READY":
        stored = session.scalar(
            sa.select(sa.func.count())
            .select_from(TextEmbedding)
            .where(TextEmbedding.job_id == job.id)
        )
        if stored == job.chunk_count and stored > 0:
            return job.id, False
    if job is None:
        job = EmbeddingJob(
            configuration_id=configuration_id,
            run_id=run_id,
            creator_id=source.creator_id,
            content_id=source.content_id,
            source_key=source.key,
            source_kind=source.kind,
            source_hash=source.digest,
            provenance=source.provenance,
            status="RUNNING",
            attempts=0,
            chunk_count=0,
        )
        session.add(job)
    job.status, job.error, job.run_id = "RUNNING", None, run_id
    job.attempts += 1
    session.flush()
    return job.id, True


def persist_source(session, job_id, configuration_id, dimensions, source, chunks, vectors):
    """All chunks commit together. Changed/deleted source text cannot become READY."""
    job = session.get(EmbeddingJob, job_id)
    live = current_text(session, source, lock=True)
    if live is None or text_hash(live) != source.digest:
        job.status, job.error = (
            "STALE",
            "Source changed during inference; rerun to embed current text",
        )
        return False
    vectors = normalized_vectors(vectors, len(chunks), dimensions)
    session.execute(sa.delete(TextEmbedding).where(TextEmbedding.job_id == job_id))
    for chunk, vector in zip(chunks, vectors, strict=True):
        if source.text[chunk["start_offset"] : chunk["end_offset"]] != chunk["chunk_text"]:
            raise ValueError("Chunk offsets do not match source text")
        session.add(
            TextEmbedding(
                job_id=job_id,
                configuration_id=configuration_id,
                dimensions=dimensions,
                embedding=vector,
                **chunk,
            )
        )
    job.status, job.chunk_count, job.error = "READY", len(chunks), None
    return True


def run_model(
    engine,
    session_factory,
    encoder,
    *,
    operator,
    report_root,
    batch_size=8,
    kinds=("caption", "bio"),
    include_synthetic=False,
    limit=None,
):
    if not operator.strip() or len(operator.strip()) > 160:
        raise ValueError("Operator name is required and must be at most 160 characters")
    run_id = uuid4()
    directory = report_root / str(run_id)
    counts = dict(selected=0, ready=0, skipped=0, failed=0, stale=0, chunks_written=0)
    quality = []
    runtime = dict(
        device=encoder.device,
        batch_size=batch_size,
        kinds=list(kinds),
        include_synthetic=include_synthetic,
        limit=limit,
    )
    key = fingerprint(encoder.settings())
    with configuration_lock(engine, key):
        with session_factory.begin() as session:
            config = get_configuration(session, encoder)
            config_id, settings = config.id, config.settings
            # Holding the lock proves no earlier process still owns this configuration.
            session.execute(
                sa.update(EmbeddingRun)
                .where(EmbeddingRun.configuration_id == config_id, EmbeddingRun.status == "RUNNING")
                .values(
                    status="INTERRUPTED",
                    finished_at=datetime.now(UTC),
                    error="Previous worker exited without finalizing; resumed by a later run",
                )
            )
            session.add(
                EmbeddingRun(
                    id=run_id,
                    configuration_id=config_id,
                    operator=operator.strip(),
                    status="RUNNING",
                    runtime=runtime,
                    counts=counts.copy(),
                )
            )
        summary = dict(
            run_id=str(run_id),
            configuration_id=str(config_id),
            operator=operator.strip(),
            configuration=settings,
            runtime=runtime,
            coverage={},
            counts=counts,
            status="RUNNING",
            error=None,
        )
        status, failure = "COMPLETED", None
        try:
            with session_factory() as session:
                sources, coverage = read_sources(
                    session, kinds=kinds, include_synthetic=include_synthetic, limit=limit
                )
            counts["selected"] = len(sources)
            summary["coverage"] = coverage
            write_run_report(directory, summary, quality)
            for index, source in enumerate(sources, 1):
                with session_factory.begin() as session:
                    job_id, needed = claim_job(session, config_id, run_id, source)
                if not needed:
                    counts["skipped"] += 1
                else:
                    try:
                        # No database transaction is open while the model runs.
                        chunks = make_chunks(
                            source.text,
                            encoder.tokenizer,
                            encoder.spec.document_prefix,
                            encoder.budget,
                        )
                        # Bound inference memory to one model batch, even for very long sources.
                        vectors = []
                        for offset in range(0, len(chunks), batch_size):
                            vectors.extend(
                                encoder.encode_exact(
                                    [
                                        c["embedded_text"]
                                        for c in chunks[offset : offset + batch_size]
                                    ],
                                    batch_size=batch_size,
                                )
                            )
                        with session_factory.begin() as session:
                            ready = persist_source(
                                session,
                                job_id,
                                config_id,
                                encoder.dimensions,
                                source,
                                chunks,
                                vectors,
                            )
                        counts["ready" if ready else "stale"] += 1
                        if ready:
                            counts["chunks_written"] += len(chunks)
                            norms = np.linalg.norm(np.asarray(vectors), axis=1)
                            quality.append(
                                dict(
                                    source_key=source.key,
                                    source_kind=source.kind,
                                    creator_id=str(source.creator_id),
                                    source_hash=source.digest,
                                    provenance=source.provenance,
                                    chunks=len(chunks),
                                    forced_splits=sum(c["forced_split"] for c in chunks),
                                    maximum_tokens=max(c["token_count"] for c in chunks),
                                    dimensions=encoder.dimensions,
                                    minimum_norm=float(norms.min()),
                                    maximum_norm=float(norms.max()),
                                )
                            )
                    except Exception as exc:
                        counts["failed"] += 1
                        with session_factory.begin() as session:
                            job = session.get(EmbeddingJob, job_id)
                            if job is not None:
                                job.status, job.error = "FAILED", str(exc)[:4000]
                        print(f"FAILED {source.key}: {exc}", flush=True)
                with session_factory.begin() as session:
                    session.get(EmbeddingRun, run_id).counts = counts.copy()
                # Persist compact progress every source; larger HTML/CSV every 25 sources.

                write_json(directory / "run.json", summary)
                if index % 25 == 0:
                    write_run_report(directory, summary, quality)
                with (directory / "events.jsonl").open("a", encoding="utf-8") as file:
                    file.write(
                        json.dumps(
                            dict(
                                time=datetime.now(UTC).isoformat(),
                                source=source.key,
                                counts=counts.copy(),
                            )
                        )
                        + "\n"
                    )
                print(f"{encoder.spec.key} {index}/{len(sources)} {counts}", flush=True)
            if counts["failed"] or counts["stale"]:
                status = "COMPLETED_WITH_ERRORS"
        except BaseException as exc:
            status, failure = (
                "INTERRUPTED" if isinstance(exc, KeyboardInterrupt) else "FAILED",
                str(exc),
            )
            raise
        finally:
            with session_factory.begin() as session:
                run = session.get(EmbeddingRun, run_id)
                run.status, run.error, run.counts = status, failure, counts.copy()
                run.finished_at = datetime.now(UTC)
            summary.update(status=status, error=failure)
            write_run_report(directory, summary, quality)
    print(f"Reports: {directory}", flush=True)
    return summary


def release_model(encoder):
    """Sequential model runs avoid holding all three models in memory."""
    del encoder.encoder
    gc.collect()
    # Import only after inference; torch is not a dependency of database preview/status.
    import torch

    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
        torch.mps.empty_cache()
