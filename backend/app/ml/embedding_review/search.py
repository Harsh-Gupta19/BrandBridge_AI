"""Exact cosine retrieval per configuration. No cross-model score fusion."""

import hashlib
import json
from datetime import UTC, datetime

import numpy as np
import sqlalchemy as sa

from app.ml.embedding_models.base import DEFAULT_INSTRUCTION, normalized_vectors
from app.ml.embedding_worker.sources import read_sources
from app.models import CreatorProfile, SocialAccount
from app.models.text_embedding import EmbeddingConfiguration, EmbeddingJob, TextEmbedding


def rank_hits(records, query_vector, *, top_k, unit="source"):
    """Best chunk per source or creator; this is evidence retrieval, not suitability."""
    best = {}
    for record in records:
        vector = np.asarray(record["embedding"], dtype=np.float32)
        if vector.shape != query_vector.shape or not np.isfinite(vector).all():
            raise ValueError("Stored vector has incompatible dimensions or nonfinite values")
        norm = float(np.linalg.norm(vector))
        if not np.isclose(norm, 1, atol=1e-4):
            raise ValueError("Stored vector is not unit normalized; regenerate this source")
        score = float(np.clip(np.dot(query_vector, vector), -1, 1))
        hit = {k: v for k, v in record.items() if k != "embedding"}
        hit["cosine_similarity"] = score
        key = hit["source_key"] if unit == "source" else hit["creator_id"]
        if key not in best or score > best[key]["cosine_similarity"]:
            best[key] = hit
    return sorted(best.values(), key=lambda h: (-h["cosine_similarity"], h["source_key"]))[:top_k]


def retrieve(
    session_factory,
    config_id,
    query,
    *,
    instruction=DEFAULT_INSTRUCTION,
    top_k=10,
    device="cpu",
    offline=False,
    unit="source",
    loader=None,
):
    # Materialize one consistent read snapshot, then close before loading/inference.
    retrieved_at = datetime.now(UTC).isoformat()
    with session_factory() as session:
        if session.get_bind().dialect.name == "postgresql":
            session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        config = session.get(EmbeddingConfiguration, config_id)
        if config is None:
            raise ValueError(f"Unknown configuration: {config_id}")
        settings = dict(config.settings)
        sources, _ = read_sources(session, include_synthetic=True)
        current = {s.key: s for s in sources}
        profiles = dict(
            session.execute(sa.select(CreatorProfile.id, CreatorProfile.display_name)).all()
        )
        handles = {}
        for creator_id, platform, handle in session.execute(
            sa.select(SocialAccount.creator_id, SocialAccount.platform, SocialAccount.handle)
        ):
            if handle:
                handles.setdefault(creator_id, []).append(f"{platform}:{handle}")
        rows = session.execute(
            sa.select(TextEmbedding, EmbeddingJob)
            .join(EmbeddingJob, TextEmbedding.job_id == EmbeddingJob.id)
            .where(
                TextEmbedding.configuration_id == config_id,
                EmbeddingJob.configuration_id == config_id,
                EmbeddingJob.status == "READY",
            )
        ).all()
        records, represented = [], set()
        for chunk, job in rows:
            live = current.get(job.source_key)
            if live is None or live.digest != job.source_hash:
                continue
            represented.add(job.source_key)
            records.append(
                dict(
                    source_key=job.source_key,
                    source_hash=job.source_hash,
                    creator_id=str(job.creator_id),
                    display_name=profiles.get(job.creator_id),
                    handles=handles.get(job.creator_id, []),
                    source_kind=job.source_kind,
                    provenance=live.provenance,
                    chunk_index=chunk.chunk_index,
                    chunk_text=chunk.chunk_text,
                    embedded_text=chunk.embedded_text,
                    start_offset=chunk.start_offset,
                    end_offset=chunk.end_offset,
                    embedding=chunk.embedding,
                )
            )
    if loader is None:
        from app.ml.embedding_models.registry import load_model

        loader = load_model
    encoder = loader(
        settings["model_key"],
        revision=settings["revision"],
        dimensions=settings["dimensions"],
        chunk_tokens=settings["chunk_tokens"],
        device=device,
        offline=offline,
    )
    try:
        active = encoder.settings()
        # Device and batch size may differ. Vector-forming settings must match.
        if {k: v for k, v in active.items() if k != "packages"} != {
            k: v for k, v in settings.items() if k != "packages"
        }:
            raise ValueError("Loaded encoder settings differ from stored configuration")
        exact_query = encoder.query_input(query, instruction)
        query_vector = normalized_vectors(
            encoder.encode_exact([exact_query], batch_size=1), 1, settings["dimensions"]
        )[0]
        hits = rank_hits(records, query_vector, top_k=top_k, unit=unit)
        identity = dict(
            configuration_id=str(config_id), query=query, instruction=instruction, unit=unit
        )
        query_id = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        for rank, hit in enumerate(hits, 1):
            hit["rank"] = rank
            hit["result_id"] = hashlib.sha256(
                f"{query_id}:{hit['source_key']}:{hit['source_hash']}".encode()
            ).hexdigest()
        return dict(
            **identity,
            retrieved_at=retrieved_at,
            query_id=query_id,
            exact_query=exact_query,
            configuration=settings,
            requested_k=top_k,
            current_embedded_sources=len(represented),
            current_nonempty_sources=len(current),
            candidate_chunks=len(records),
            package_warning=active["packages"] != settings["packages"],
            hits=hits,
        )
    finally:
        # fake encoders used by tests do not hold ML resources.
        if hasattr(encoder, "encoder"):
            from app.ml.embedding_worker.worker import release_model

            release_model(encoder)
