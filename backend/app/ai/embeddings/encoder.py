"""Text encoder behind creator_representations: sentence-transformers, loaded once.

``get_encoder()`` returns a cached ``SentenceTransformerEncoder`` for the model named in
``EMBEDDING_MODEL_NAME`` (default ``BAAI/bge-small-en-v1.5``, 384 dimensions). Vectors are
normalised to unit length so cosine distance and inner product agree in pgvector.

sentence-transformers is an optional dependency (``requirements-ml.txt``): importing this
module is free, the model loads on the first ``get_encoder()`` call. Code that only needs
"something that encodes" takes a ``TextEncoder`` so tests can pass a fake.

Layer rule (Build Manual §3.1): never owns a transaction, never touches the database.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from functools import lru_cache
from typing import Protocol

from app.core.config import settings

logger = logging.getLogger(__name__)

EMBEDDING_DIMENSIONS = 384


class TextEncoder(Protocol):
    """What the representation service needs from an encoder."""

    @property
    def name(self) -> str: ...

    @property
    def dimensions(self) -> int: ...

    def encode(self, texts: Sequence[str], *, batch_size: int = 64) -> list[list[float]]: ...


class EncoderUnavailableError(RuntimeError):
    """sentence-transformers (or its model) could not be loaded."""


class SentenceTransformerEncoder:
    def __init__(self, model_name: str) -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise EncoderUnavailableError(
                "sentence-transformers is not installed. Run "
                "`pip install -r backend/requirements-ml.txt`."
            ) from exc
        logger.info("Loading sentence-transformers model %s", model_name)
        self._model = SentenceTransformer(model_name)
        self._name = model_name
        self._dimensions = int(self._model.get_sentence_embedding_dimension() or 0)
        if self._dimensions != EMBEDDING_DIMENSIONS:
            raise EncoderUnavailableError(
                f"{model_name} produces {self._dimensions}-dimensional vectors; "
                f"creator_representations stores {EMBEDDING_DIMENSIONS}."
            )

    @property
    def name(self) -> str:
        return self._name

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def encode(self, texts: Sequence[str], *, batch_size: int = 64) -> list[list[float]]:
        if not texts:
            return []
        vectors = self._model.encode(
            list(texts),
            batch_size=batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return [[float(x) for x in row] for row in vectors]


@lru_cache(maxsize=1)
def get_encoder() -> TextEncoder:
    """The process-wide encoder. Loading takes seconds, so never call this per request."""
    return SentenceTransformerEncoder(settings.embedding_model_name)
