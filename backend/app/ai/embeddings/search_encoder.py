"""Lazy E5 encoder. Vectors exist in memory during computation, never in local files."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from app.schemas.search import SearchDocument

if TYPE_CHECKING:
    import numpy as np

class SearchEncoder(Protocol):
    name: str
    revision: str
    recipe: str

    def documents(self, documents: list[SearchDocument]) -> np.ndarray: ...

    def query(self, text: str) -> np.ndarray: ...


class EncoderUnavailable(Exception):
    pass


class E5SearchEncoder:
    name = "intfloat/multilingual-e5-small"
    recipe = "e5-search-400token-normalized-mean-v1"

    def __init__(self, model_path: Path):
        # Require a downloaded, pinned snapshot; requests never download a model.
        if not (model_path / "config.json").is_file():
            raise EncoderUnavailable("Download the search model before starting search.")
        self.revision = model_path.name
        self.model_path = model_path
        self._lock = threading.RLock()
        self.model = None

    def _load_model(self):
        """Load weights only when encoding; stored-vector recommendations need metadata only."""
        if self.model is not None:
            return self.model
        try:
            from sentence_transformers import SentenceTransformer

            model = SentenceTransformer(str(self.model_path), local_files_only=True)
            model.max_seq_length = 512
        except Exception as exc:
            raise EncoderUnavailable("The search encoder could not be loaded.") from exc
        self.model = model
        return model

    def _encode(self, text: str, role: str) -> np.ndarray:
        import numpy as np

        model = self._load_model()
        tokens = model.tokenizer.encode(text, add_special_tokens=False, verbose=False)
        chunks = [
            f"{role}: " + model.tokenizer.decode(tokens[i:i + 400])
            for i in range(0, len(tokens), 400)
        ] or [f"{role}: "]
        vectors = model.encode(
            chunks, batch_size=32, normalize_embeddings=True, convert_to_numpy=True,
            show_progress_bar=False,
        )
        mean = vectors.mean(axis=0)
        norm = np.linalg.norm(mean)
        if mean.shape != (384,) or not np.isfinite(mean).all() or norm == 0:
            raise EncoderUnavailable("The search encoder returned an invalid vector.")
        return (mean / norm).astype(np.float32)

    def documents(self, documents: list[SearchDocument]) -> np.ndarray:
        import numpy as np

        with self._lock:
            return (
                np.stack([self._encode(doc.text, "passage") for doc in documents])
                if documents else np.empty((0, 384), dtype=np.float32)
            )

    def query(self, text: str) -> np.ndarray:
        with self._lock:
            return self._encode(text, "query")
