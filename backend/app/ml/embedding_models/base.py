"""Shared local encoder contract and validation, with lazy ML imports."""

from __future__ import annotations

import importlib.metadata
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

DEFAULT_INSTRUCTION = (
    "Retrieve creator captions and biographies relevant to the campaign requirements."
)


@dataclass(frozen=True)
class ModelSpec:
    key: str
    model_id: str
    native_dimensions: int
    max_tokens: int
    document_prefix: str = ""
    query_prefix: str = ""
    supports_reduction: bool = False


def normalized_vectors(values, count: int, dimensions: int):
    """Reject wrong shapes/nonfinite/zero vectors; normalize after any reduction."""
    array = np.asarray(values, dtype=np.float32)
    if array.shape != (count, dimensions) or not np.isfinite(array).all():
        raise ValueError(
            f"Expected {count} finite vectors of dimension {dimensions}; got {array.shape}"
        )
    norms = np.linalg.norm(array.astype(np.float64), axis=1)
    if np.any(norms <= 0):
        raise ValueError("Zero vectors cannot represent a text")
    return (array / norms[:, None]).astype(np.float32)


class TextEncoder:
    """One immutable model revision/configuration; documents and queries differ."""

    spec: ModelSpec

    def __init__(
        self, *, revision="main", dimensions=None, device="cpu", offline=False, chunk_tokens=480
    ):
        self.dimensions = self.spec.native_dimensions if dimensions is None else dimensions
        if self.spec.supports_reduction:
            if not 32 <= self.dimensions <= self.spec.native_dimensions:
                raise ValueError("Qwen output dimensions must be between 32 and 1024")
        elif self.dimensions != self.spec.native_dimensions:
            raise ValueError(
                f"{self.spec.key} requires its native {self.spec.native_dimensions} dimensions"
            )
        if chunk_tokens < 16:
            raise ValueError("Chunk budget must be at least 16 tokens")
        from huggingface_hub import snapshot_download
        from sentence_transformers import SentenceTransformer

        snapshot = Path(
            snapshot_download(
                repo_id=self.spec.model_id,
                revision=revision,
                local_files_only=offline,
                allow_patterns=[
                    "*.json",
                    "tokenizer*",
                    "special_tokens_map.json",
                    "vocab.txt",
                    "sentencepiece*",
                    "*.model",
                    "*.safetensors",
                ],
                ignore_patterns=["onnx/*", "openvino/*"],
            )
        )
        if not re.fullmatch(r"[0-9a-f]{40}", snapshot.name):
            raise ValueError("Could not resolve an immutable model revision")
        self.revision = snapshot.name
        self.encoder = SentenceTransformer(
            str(snapshot), device=device, local_files_only=True, trust_remote_code=False
        )
        native = self.encoder.get_sentence_embedding_dimension()
        if native != self.spec.native_dimensions:
            raise ValueError(f"Unexpected native dimension {native} for {self.spec.model_id}")
        if self.dimensions != native:
            self.encoder.truncate_dim = self.dimensions
        if self.spec.key == "qwen":
            self.encoder.tokenizer.padding_side = "left"
        self.tokenizer = self.encoder.tokenizer
        self.model_limit = min(int(self.encoder.max_seq_length), self.spec.max_tokens)
        self.budget = min(chunk_tokens, self.model_limit)
        self.tokenizer.model_max_length = 10**9
        self.device = str(self.encoder.device)

    def document_input(self, text: str) -> str:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Empty source text must not be embedded")
        return self.spec.document_prefix + text

    def query_input(self, query: str, instruction: str = DEFAULT_INSTRUCTION) -> str:
        if not query.strip():
            raise ValueError("Query must be nonempty")
        return self.spec.query_prefix + query.strip()

    def encode_exact(self, texts, batch_size=8):
        """Encode recorded inputs only; refuse silent tokenizer truncation."""
        for text in texts:
            if (
                len(self.tokenizer.encode(text, add_special_tokens=True, truncation=False))
                > self.model_limit
            ):
                raise ValueError("Input exceeds model token limit")
        result = self.encoder.encode(
            texts,
            batch_size=batch_size,
            normalize_embeddings=False,
            convert_to_numpy=True,
            show_progress_bar=False,
            prompt="",
        )
        return normalized_vectors(result, len(texts), self.dimensions)

    def settings(self):
        """Settings that identify a compatible vector space and processing pipeline."""
        packages = {}
        for name in ["numpy", "torch", "transformers", "sentence-transformers", "huggingface-hub"]:
            packages[name] = importlib.metadata.version(name)
        return {
            "model_key": self.spec.key,
            "model_id": self.spec.model_id,
            "revision": self.revision,
            "dimensions": self.dimensions,
            "native_dimensions": self.spec.native_dimensions,
            "normalized": True,
            "dtype": str(next(self.encoder.parameters()).dtype),
            "document_prefix": self.spec.document_prefix,
            "query_prefix": self.spec.query_prefix,
            "query_format": "Instruct: {instruction}\nQuery:{query}"
            if self.spec.key == "qwen"
            else "prefix",
            "chunk_tokens": self.budget,
            "model_limit": self.model_limit,
            "chunk_overlap": 0,
            "processing_version": "original-substrings-v1",
            "reduction": "first-dimensions-renormalized"
            if self.dimensions != self.spec.native_dimensions
            else "none",
            "packages": packages,
        }
