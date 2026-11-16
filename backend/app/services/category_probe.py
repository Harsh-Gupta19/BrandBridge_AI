"""Which categories does a text belong to? The service behind POST /ml/category-probe.

A dev tool for checking the embeddings on the job they will do: a new creator's bio or post is
embedded like a creator (same cleaning, passage prefix) and compared with the category
centroids and the nearest creators of the current vectors (``app.ml.inference``). No trained
model, nothing written.

The ``CategoryIndex`` over all current vectors is built once per process and rebuilt when the
set of current rows changes (``RepresentationRepository.current_fingerprint``). The encoder is
loaded lazily and injected, so the API never imports PyTorch unless the probe is used, and
tests pass a fake.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.embeddings.encoder import EncoderUnavailableError, TextEncoder, get_encoder
from app.ml.inference.category_similarity import CategoryIndex, parse_vector
from app.repositories.representation_repo import RepresentationRepository
from app.services.representation import clean_text

logger = logging.getLogger(__name__)

_INDEX_CACHE: dict[str, CategoryIndex] = {}


class CategoryProbeError(Exception):
    """Plain-language message for the user."""


class CategoryProbeInputError(CategoryProbeError):
    """The text has nothing to analyse."""


class CategoryProbeUnavailable(CategoryProbeError):
    """No vectors yet, or the encoder cannot be loaded on this server."""


@dataclass(frozen=True)
class Neighbour:
    creator_id: UUID
    display_name: str
    categories: list[str]
    similarity: float


@dataclass(frozen=True)
class CategoryProbeResult:
    embedded_text: str
    index_size: int
    by_centroid: list[tuple[str, float]]
    by_vote: list[tuple[str, float]]
    neighbours: list[Neighbour]


class CategoryProbeService:
    """Read-only: owns no transaction."""

    def __init__(
        self, db: Session, encoder_factory: Callable[[], TextEncoder] = get_encoder
    ) -> None:
        self._representations = RepresentationRepository(db)
        self._encoder_factory = encoder_factory

    def index(self) -> CategoryIndex:
        fingerprint = self._representations.current_fingerprint()
        cached = _INDEX_CACHE.get(fingerprint)
        if cached is not None:
            return cached
        rows = self._representations.list_current_with_profiles()
        if not rows:
            raise CategoryProbeUnavailable(
                "No creator representations yet. Run scripts/build_representations.py first."
            )
        index = CategoryIndex.from_rows(
            (creator_id, name, categories, _as_floats(vector))
            for creator_id, name, categories, vector in rows
        )
        _INDEX_CACHE.clear()  # one live index per process
        _INDEX_CACHE[fingerprint] = index
        logger.info(
            "category index built: %d creators, %d categories", index.size, len(index.categories)
        )
        return index

    def probe(self, text: str, *, neighbours: int = 15, top: int = 5) -> CategoryProbeResult:
        cleaned = clean_text(text)
        if len(cleaned) < 3:
            raise CategoryProbeInputError("There's nothing to analyse in that text.")
        index = self.index()
        try:
            encoder = self._encoder_factory()
        except EncoderUnavailableError as exc:
            logger.warning("category probe: encoder unavailable: %s", exc)
            raise CategoryProbeUnavailable(
                "The embedding model isn't available on this server."
            ) from exc
        [vector] = encoder.encode([cleaned], kind="passage")
        prediction = index.predict(vector, k=neighbours)
        return CategoryProbeResult(
            embedded_text=cleaned,
            index_size=index.size,
            by_centroid=prediction.centroid[:top],
            by_vote=prediction.knn[:top],
            neighbours=[
                Neighbour(index.ids[row], index.names[row], list(index.labels[row]), round(sim, 4))
                for row, sim in prediction.neighbours
            ],
        )


def _as_floats(vector: object) -> list[float]:
    if isinstance(vector, str):
        return parse_vector(vector)
    return [float(x) for x in vector]  # type: ignore[union-attr]
