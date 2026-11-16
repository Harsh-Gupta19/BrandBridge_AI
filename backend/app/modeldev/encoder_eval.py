"""Encode a dataset with any sentence-transformers model exactly as the representation does,
and score it in memory (shared by the encoder comparison and the fine-tune).

Creators: profile passage + caption chunks as passages, combined ``PROFILE_WEIGHT`` / rest and
normalised. Campaigns: the stored camp-r1 text as a query. Nothing is written to the vector
tables: models with other dimensions cannot share them, and this is a comparison.
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np

from app.ai.embeddings.encoder import prefix_for
from app.ml.evaluation.harness import Evaluation, evaluate_rankings
from app.modeldev.harness import Dataset, rank_by_cosine
from app.services.representation import CHUNK_SEPARATOR, PROFILE_SEPARATOR, PROFILE_WEIGHT

logger = logging.getLogger(__name__)


def split_source(text: str) -> tuple[str, list[str]]:
    """The stored source_text back into (profile passage, caption chunks)."""
    profile, _, rest = text.partition(PROFILE_SEPARATOR)
    chunks = [c for c in rest.split(CHUNK_SEPARATOR) if c.strip()] if rest else []
    return profile.strip(), chunks


def combine(profile: np.ndarray | None, chunks: np.ndarray | None) -> np.ndarray:
    if profile is None and chunks is None:
        raise ValueError("nothing to combine")
    if chunks is None:
        v = profile
    elif profile is None:
        v = chunks.mean(axis=0)
    else:
        v = PROFILE_WEIGHT * profile + (1 - PROFILE_WEIGHT) * chunks.mean(axis=0)
    norm = np.linalg.norm(v)
    return v / norm if norm else v


def encode_creators(model: Any, model_name: str, data: Dataset, batch_size: int) -> np.ndarray:
    passages: list[str] = []
    spans: list[tuple[int | None, range]] = []
    for creator in data.creators:
        profile, chunks = split_source(creator.source_text)
        profile_index = None
        if profile:
            profile_index = len(passages)
            passages.append(profile)
        first = len(passages)
        passages.extend(chunks)
        spans.append((profile_index, range(first, len(passages))))
    prefix = prefix_for(model_name, "passage")
    logger.info("%s: encoding %d passages for %d creators", model_name, len(passages), len(spans))
    vectors = model.encode(
        [prefix + p for p in passages],
        batch_size=batch_size,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    out = []
    for profile_index, chunk_range in spans:
        p = vectors[profile_index] if profile_index is not None else None
        c = vectors[list(chunk_range)] if len(chunk_range) else None
        out.append(combine(p, c))
    return np.stack(out).astype(np.float32)


def encode_campaigns(model: Any, model_name: str, data: Dataset, batch_size: int) -> dict:
    prefix = prefix_for(model_name, "query")
    items = [c for c in data.campaigns if c.source_text]
    vectors = model.encode(
        [prefix + c.source_text for c in items],
        batch_size=batch_size,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    return {c.need.campaign_id: v.astype(np.float32) for c, v in zip(items, vectors, strict=True)}


def evaluate_model(
    model: Any, model_name: str, data: Dataset, *, k: int = 5, top_n: int = 75, batch_size: int = 32
) -> tuple[Evaluation, int]:
    """Score a model on a dataset in memory: (evaluation, vector dimensions)."""
    matrix = encode_creators(model, model_name, data, batch_size)
    queries = encode_campaigns(model, model_name, data, batch_size)
    ids = [c.facts.creator_id for c in data.creators]
    rankings = {cid: rank_by_cosine(q, matrix, ids, top_n) for cid, q in queries.items()}
    return evaluate_rankings(rankings, data.grades, k=k, top_n=top_n), int(matrix.shape[1])
