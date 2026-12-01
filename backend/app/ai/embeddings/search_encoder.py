"""Lazy E5 encoder. Vectors exist in memory during computation, never in local files.

One encoder for the whole system: search (documents and queries), RAG and content intelligence all
use app.core.content_policy.ENCODER_NAME at ENCODER_REVISION. A folder holding any other revision
is refused, so a vector can never be stored or compared under another revision.
"""

import json
import os
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Protocol

import numpy as np

from app.core import content_policy as policy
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


def snapshot_revision(model_path: Path) -> str:
    """The revision a local snapshot folder holds: its encoder_reference.json when it has one (the
    staged Output01 encoder folder), else the folder name (a Hugging Face snapshot folder)."""
    reference = Path(model_path) / "encoder_reference.json"
    if reference.is_file():
        try:
            return str(json.loads(reference.read_text(encoding="utf-8")).get("encoder_revision"))
        except ValueError as exc:
            raise EncoderUnavailable("encoder_reference.json is unreadable.") from exc
    return Path(model_path).name


def pinned_snapshot_available(model_path: Path) -> bool:
    """True when the folder is a downloaded snapshot of the pinned revision (used by tests and
    scripts to skip or stop early; the encoder itself refuses anything else)."""
    model_path = Path(model_path)
    try:
        return ((model_path / "config.json").is_file()
                and snapshot_revision(model_path) == policy.ENCODER_REVISION)
    except EncoderUnavailable:
        return False


class E5SearchEncoder:
    name = policy.ENCODER_NAME
    recipe = "e5-search-400token-normalized-mean-v1"

    def __init__(self, model_path: Path, threads: int | None = None):
        # Require a downloaded, pinned snapshot; requests never download a model.
        model_path = Path(model_path)
        if not (model_path / "config.json").is_file():
            raise EncoderUnavailable("Download the search model before starting search.")
        self.revision = snapshot_revision(model_path)
        if self.revision != policy.ENCODER_REVISION:
            raise EncoderUnavailable("The search model folder holds a different revision.")
        self.model_path = model_path
        self._lock = threading.RLock()
        self.model = None
        self._tokenizer = None
        self.threads = threads  # None: the EMBED_THREADS setting (auto by default)
        # Topic 8 E2: an LRU of query vectors; 0 (the default) keeps none.
        self.query_cache_size = 0
        self._queries: OrderedDict[str, np.ndarray] = OrderedDict()
        self.query_hits = self.query_misses = 0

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

    def passages(self, texts: list[str], batch_size: int = 32) -> np.ndarray:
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
                inputs, batch_size=batch_size, normalize_embeddings=True, convert_to_numpy=True,
                show_progress_bar=False,
            ).astype(np.float32)
        if vectors.shape != (len(texts), 384) or not np.isfinite(vectors).all():
            raise EncoderUnavailable("The search encoder returned invalid vectors.")
        return vectors

    @staticmethod
    def _pieces(model, text: str, role: str) -> list[str]:
        """A text's 400-token windows, each with the role prefix (one window if empty)."""
        tokens = model.tokenizer.encode(text, add_special_tokens=False, verbose=False)
        return [
            f"{role}: " + model.tokenizer.decode(tokens[i:i + 400])
            for i in range(0, len(tokens), 400)
        ] or [f"{role}: "]

    @staticmethod
    def _mean(vectors: np.ndarray) -> np.ndarray:
        mean = vectors.mean(axis=0)
        norm = np.linalg.norm(mean)
        if mean.shape != (384,) or not np.isfinite(mean).all() or norm == 0:
            raise EncoderUnavailable("The search encoder returned an invalid vector.")
        return (mean / norm).astype(np.float32)

    def _encode(self, text: str, role: str) -> np.ndarray:
        model = self._load_model()
        vectors = model.encode(
            self._pieces(model, text, role), batch_size=32, normalize_embeddings=True,
            convert_to_numpy=True, show_progress_bar=False,
        )
        return self._mean(vectors)

    def documents_batched(self, documents: list[SearchDocument], *, batch_size: int = 64,
                          stats: dict | None = None) -> np.ndarray:
        """Like ``documents`` (T5_SEARCH_BATCH): all documents' pieces are flattened, sorted by
        token length (longest first) and encoded ``batch_size`` at a time, so each batch pads to
        a similar length; each document's vector is then the mean of its own pieces in their
        original order. ``stats`` (optional) accumulates pieces, batches, encode calls, real and
        padded tokens and the batch slots offered."""
        if not documents:
            return np.empty((0, 384), dtype=np.float32)
        with self._lock:
            model = self._load_model()
            pieces, owner = [], []
            for i, doc in enumerate(documents):
                for piece in self._pieces(model, doc.text, "passage"):
                    pieces.append(piece)
                    owner.append(i)
            lengths = [len(ids) for ids in model.tokenizer(
                pieces, add_special_tokens=True, truncation=True,
                max_length=model.max_seq_length)["input_ids"]]
            order = sorted(range(len(pieces)), key=lambda k: (-lengths[k], k))
            out = np.empty((len(pieces), 384), dtype=np.float32)
            size = max(1, int(batch_size))
            for start in range(0, len(order), size):
                batch = order[start:start + size]
                out[batch] = model.encode(
                    [pieces[k] for k in batch], batch_size=len(batch),
                    normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False,
                )
                if stats is not None:
                    longest = max(lengths[k] for k in batch)
                    stats["batches"] = stats.get("batches", 0) + 1
                    stats["slots"] = stats.get("slots", 0) + size
                    stats["real_tokens"] = (stats.get("real_tokens", 0)
                                            + sum(lengths[k] for k in batch))
                    stats["padded_tokens"] = stats.get("padded_tokens", 0) + longest * len(batch)
            if stats is not None:
                stats["pieces"] = stats.get("pieces", 0) + len(pieces)
                stats["documents"] = stats.get("documents", 0) + len(documents)
            by_doc: list[list[int]] = [[] for _ in documents]
            for k, i in enumerate(owner):
                by_doc[i].append(k)  # the document's pieces in their original order
            return np.stack([self._mean(out[ks]) for ks in by_doc])

    def documents(self, documents: list[SearchDocument]) -> np.ndarray:
        with self._lock:
            return (
                np.stack([self._encode(doc.text, "passage") for doc in documents])
                if documents else np.empty((0, 384), dtype=np.float32)
            )

    def query(self, text: str) -> np.ndarray:
        with self._lock:
            if not self.query_cache_size:
                return self._encode(text, "query")
            cached = self._queries.get(text)
            if cached is not None:
                self._queries.move_to_end(text)
                self.query_hits += 1
                return cached
            vector = self._encode(text, "query")
            vector.setflags(write=False)  # shared between callers: never modified in place
            self._queries[text] = vector
            if len(self._queries) > self.query_cache_size:
                self._queries.popitem(last=False)
            self.query_misses += 1
            return vector


_shared: dict[str, E5SearchEncoder] = {}
_shared_lock = threading.Lock()


def shared_encoder(model_path: Path, query_cache_size: int = 0) -> E5SearchEncoder:
    """Topic 8 E2 (PERF_SHARED_ENCODER): one encoder, so one copy of the weights, per process
    and model folder, shared by search, search refresh and RAG. The weights still load lazily,
    on the first encode."""
    key = str(Path(model_path).resolve())
    with _shared_lock:
        encoder = _shared.get(key)
        if encoder is None:
            encoder = E5SearchEncoder(Path(model_path))
            encoder.query_cache_size = query_cache_size
            _shared[key] = encoder
        return encoder


def process_encoder(model_path: Path) -> E5SearchEncoder:
    """The encoder a caller should use: the shared one with PERF_SHARED_ENCODER on, else a new
    instance (each caller then keeps its own, as before)."""
    from app.core.config import settings

    if settings.perf_shared_encoder:
        return shared_encoder(model_path, settings.perf_query_cache_size)
    return E5SearchEncoder(model_path)
