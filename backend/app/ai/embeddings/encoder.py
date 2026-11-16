"""Text encoder behind creator_representations: sentence-transformers, loaded once.

``get_encoder()`` returns a cached ``SentenceTransformerEncoder`` for the model named in
``EMBEDDING_MODEL_NAME`` (default ``intfloat/multilingual-e5-small``: 100 languages including
Hindi, Bengali, Tamil, Telugu, Kannada, Malayalam, Marathi, Punjabi and Gujarati, 384
dimensions). Vectors are normalised to unit length so cosine distance and inner product agree
in pgvector.

E5 models expect an instruction prefix: ``"passage: "`` on the texts that are stored (creator
profiles and captions) and ``"query: "`` on the text that searches them (a campaign brief).
Callers say which with ``kind``; the encoder adds the prefix only for models that need it.

sentence-transformers is an optional dependency (``requirements-ml.txt``): importing this
module is free, the model loads on the first ``get_encoder()`` call. Code that only needs
"something that encodes" takes a ``TextEncoder`` so tests can pass a fake.

Layer rule (Build Manual §3.1): never owns a transaction, never touches the database.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Sequence
from functools import lru_cache
from typing import Literal, Protocol

from app.core.config import settings

logger = logging.getLogger(__name__)

EMBEDDING_DIMENSIONS = 384

TextKind = Literal["passage", "query"]

# Model families that want an instruction prefix, keyed by a marker in the model name.
# (bge-small-en and bge-m3 take none for passages; bge-m3 is symmetric for queries too.)
_PREFIXES: dict[str, dict[TextKind, str]] = {
    "e5": {"passage": "passage: ", "query": "query: "},
}


def prefix_for(model_name: str, kind: TextKind) -> str:
    """The instruction prefix this model wants for ``kind``, or '' when it wants none."""
    family = model_name.rsplit("/", 1)[-1].lower()
    for marker, prefixes in _PREFIXES.items():
        if marker in family.split("-"):
            return prefixes[kind]
    return ""


class TextEncoder(Protocol):
    """What the representation service needs from an encoder."""

    @property
    def name(self) -> str: ...

    @property
    def dimensions(self) -> int: ...

    def encode(
        self, texts: Sequence[str], *, kind: TextKind = "passage", batch_size: int = 64
    ) -> list[list[float]]: ...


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
        try:
            self._model = SentenceTransformer(model_name)
        except Exception as exc:  # pragma: no cover - network / platform specific
            raise EncoderUnavailableError(f"Could not load {model_name}: {exc}") from exc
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

    @property
    def revision(self) -> str:
        """The Hugging Face commit the weights came from, when the model records it."""
        try:
            value = getattr(self._model[0].auto_model.config, "_commit_hash", None)
        except Exception:  # pragma: no cover - depends on the model class
            value = None
        return str(value)[:64] if value else "unpinned"

    @property
    def max_tokens(self) -> int:
        """How much of a text the model reads; the rest is cut off silently."""
        return int(self._model.max_seq_length or 0)

    def encode(
        self, texts: Sequence[str], *, kind: TextKind = "passage", batch_size: int = 64
    ) -> list[list[float]]:
        if not texts:
            return []
        prefix = prefix_for(self._name, kind)
        vectors = self._model.encode(
            [prefix + text for text in texts],
            batch_size=batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return [[float(x) for x in row] for row in vectors]


def encoder_revision(encoder: object) -> str:
    """``encoder.revision`` when the encoder has one, else 'unpinned' (fakes, old adapters)."""
    value = getattr(encoder, "revision", None)
    return str(value)[:64] if value else "unpinned"


def source_hash(text: str) -> str:
    """SHA-256 of the exact text that was embedded (representation provenance)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@lru_cache(maxsize=1)
def get_encoder() -> TextEncoder:
    """The process-wide encoder. Loading takes seconds, so never call this per request."""
    return SentenceTransformerEncoder(settings.embedding_model_name)
