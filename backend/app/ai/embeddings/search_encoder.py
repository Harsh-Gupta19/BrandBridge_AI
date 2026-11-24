"""Lazy E5 encoder. Vectors exist in memory during computation, never in local files."""

import os
import threading
from pathlib import Path
from typing import Protocol

import numpy as np

from app.schemas.search import SearchDocument


class SearchEncoder(Protocol):
    name: str
    revision: str
    recipe: str

    def documents(self, documents: list[SearchDocument]) -> np.ndarray: ...

    def query(self, text: str) -> np.ndarray: ...


class EncoderUnavailable(Exception):
    pass


# One E5 window is 512 tokens including special tokens; RAG chunks stay well inside it.
PASSAGE_MAX_TOKENS = 380


def embed_threads(configured: int | None) -> int:
    """Torch CPU threads: the EMBED_THREADS setting, or os.cpu_count() - 1 (at least 1)."""
    if configured is not None:
        return max(1, int(configured))
    return max(1, (os.cpu_count() or 2) - 1)


class E5SearchEncoder:
    name = "intfloat/multilingual-e5-small"
    recipe = "e5-search-400token-normalized-mean-v1"

    def __init__(self, model_path: Path, threads: int | None = None):
        # Require a downloaded, pinned snapshot; requests never download a model.
        if not (model_path / "config.json").is_file():
            raise EncoderUnavailable("Download the search model before starting search.")
        self.revision = model_path.name
        self.model_path = model_path
        self._lock = threading.RLock()
        self.model = None
        self._tokenizer = None
        self.threads = threads  # None: the EMBED_THREADS setting (auto by default)

    def _load_model(self):
        """Load weights only when encoding; stored-vector recommendations need metadata only."""
        if self.model is not None:
            return self.model
        try:
            import torch
            from sentence_transformers import SentenceTransformer

            from app.core.config import settings

            torch.set_num_threads(embed_threads(
                self.threads if self.threads is not None else settings.embed_threads))
            model = SentenceTransformer(str(self.model_path), local_files_only=True)
            model.max_seq_length = 512
        except Exception as exc:
            raise EncoderUnavailable("The search encoder could not be loaded.") from exc
        self.model = model
        return model

    def _load_tokenizer(self):
        """The model's tokenizer; loads only the tokenizer files when the weights aren't
        needed (chunking counts tokens without encoding)."""
        if self.model is not None:
            return self.model.tokenizer
        if self._tokenizer is None:
            try:
                from transformers import AutoTokenizer

                self._tokenizer = AutoTokenizer.from_pretrained(
                    str(self.model_path), local_files_only=True
                )
            except Exception as exc:
                raise EncoderUnavailable("The search tokenizer could not be loaded.") from exc
        return self._tokenizer

    def count_tokens(self, text: str) -> int:
        """Tokens in ``text`` without special tokens (the RAG chunker's measure)."""
        with self._lock:
            tokenizer = self._load_tokenizer()
            return len(tokenizer.encode(text, add_special_tokens=False, verbose=False))

    def passages(self, texts: list[str]) -> np.ndarray:
        """RAG chunks -> (n, 384) float32, normalised. Each text gets "passage: " and must
        fit one window (<= PASSAGE_MAX_TOKENS with the prefix): no averaging here."""
        if not texts:
            return np.empty((0, 384), dtype=np.float32)
        inputs = [f"passage: {text}" for text in texts]
        with self._lock:
            too_long = [i for i, text in enumerate(inputs)
                        if self.count_tokens(text) > PASSAGE_MAX_TOKENS]
            if too_long:
                raise ValueError(f"{len(too_long)} passage(s) over {PASSAGE_MAX_TOKENS} tokens")
            model = self._load_model()
            vectors = model.encode(
                inputs, batch_size=32, normalize_embeddings=True, convert_to_numpy=True,
                show_progress_bar=False,
            ).astype(np.float32)
        if vectors.shape != (len(texts), 384) or not np.isfinite(vectors).all():
            raise EncoderUnavailable("The search encoder returned invalid vectors.")
        return vectors

    def _encode(self, text: str, role: str) -> np.ndarray:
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
        with self._lock:
            return (
                np.stack([self._encode(doc.text, "passage") for doc in documents])
                if documents else np.empty((0, 384), dtype=np.float32)
            )

    def query(self, text: str) -> np.ndarray:
        with self._lock:
            return self._encode(text, "query")
