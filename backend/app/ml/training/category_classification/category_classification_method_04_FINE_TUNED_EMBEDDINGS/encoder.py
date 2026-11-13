"""Trainable E5 backbone with the exact Method 02 caption recipe, no added head."""

import importlib.metadata
import json
import os
import time
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn.functional as F

from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.encoder import (
    download_model,
)
from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.runtime import (
    memory,
    synchronize,
)
from app.ml.training.category_classification.config import file_hash, local_path

from .config import REVISION, MetricConfig


def pooled(hidden: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
    """Float32 masked mean, stable unit normalisation; reject empty token rows."""
    weights = mask.unsqueeze(-1).float()
    denominator = weights.sum(1)
    if (denominator <= 0).any():
        raise ValueError("Empty attention mask")
    return F.normalize((hidden.float() * weights).sum(1) / denominator, p=2, dim=1, eps=1e-12)


def triplet_loss(vectors: torch.Tensor, margin: float) -> torch.Tensor:
    """Input order is all anchors, all positives, all negatives; one loss per triplet."""
    if len(vectors) % 3:
        raise ValueError("Triplet vectors must contain three equal blocks")
    a, p, n = F.normalize(vectors.float(), dim=1, eps=1e-12).chunk(3)
    return torch.relu((a * n).sum(1) - (a * p).sum(1) + margin)


class AdaptedEncoder:
    """AutoModel is the E5 Transformer module; masked mean replaces ST's pooling module."""

    def __init__(self, config: MetricConfig, source: Path | None = None):
        from transformers import AutoModel, AutoTokenizer

        self.config = config.encoder
        self.device = self.config.device
        started = time.perf_counter()
        snapshot = source or Path(download_model(self.config))
        self.snapshot = str(snapshot)
        original_hashes = {}
        if source is None:
            checks = {
                name: checksum
                for checksum, name in (
                    line.split("  ", 1)
                    for line in (local_path(config.method02_archive) / "CHECKSUMS.sha256")
                    .read_text()
                    .splitlines()
                )
            }
            for path in snapshot.iterdir():
                if not path.is_file() or path.suffix not in {".safetensors", ".json", ".model"}:
                    continue
                matches = {
                    value
                    for name, value in checks.items()
                    if name.endswith(f"/snapshots/{REVISION}/{path.name}")
                }
                actual = file_hash(path)
                if matches != {actual}:
                    raise ValueError(
                        "Starting E5 file differs from the preserved Method 02 snapshot"
                    )
                original_hashes[path.name] = actual
            pool = json.loads((snapshot / "1_Pooling/config.json").read_text())
            if not pool.get("pooling_mode_mean_tokens") or any(
                value
                for key, value in pool.items()
                if key.startswith("pooling_mode_") and key != "pooling_mode_mean_tokens"
            ):
                raise ValueError("Original E5 pooling recipe differs")
        self.model = (
            AutoModel.from_pretrained(
                snapshot,
                local_files_only=True,
                trust_remote_code=False,
                attn_implementation="eager",
            )
            .float()
            .to(self.device)
        )
        self.tokenizer = AutoTokenizer.from_pretrained(
            snapshot,
            local_files_only=True,
            trust_remote_code=False,
            use_fast=True,
        )
        if self.model.config.hidden_size != 768:
            raise ValueError("Expected 768-dimensional E5 backbone")
        if config.gradient_checkpointing:
            self.model.gradient_checkpointing_enable(
                gradient_checkpointing_kwargs={"use_reentrant": False}
            )
            if not self.model.is_gradient_checkpointing:
                raise ValueError("Gradient checkpointing was not enabled")
        self.loading_seconds = time.perf_counter() - started
        self.identity = {
            **self.config.model_dump(),
            "libraries": {
                name: importlib.metadata.version(name)
                for name in ["torch", "transformers", "tokenizers", "numpy"]
            },
            "cublas_workspace_config": os.environ.get("CUBLAS_WORKSPACE_CONFIG"),
            "starting_snapshot_files": original_hashes if source is None else None,
            "starting_revision": REVISION,
            "tokenizer_revision": REVISION,
            "actual_device": self.device,
            "implementation": "AutoModel masked-mean float32 l2; no projection/head",
            "adapted_files": {
                p.name: file_hash(p)
                for p in sorted(snapshot.iterdir())
                if p.is_file() and p.suffix in {".safetensors", ".json", ".model"}
            }
            if source
            else None,
        }

    def forward(self, inputs: list[str]) -> tuple[torch.Tensor, int]:
        batch = self.tokenizer(
            inputs, truncation=True, max_length=512, padding=True, return_tensors="pt"
        ).to(self.device)
        hidden = self.model(**batch).last_hidden_state
        return pooled(hidden, batch["attention_mask"]), int(batch["input_ids"].shape[1])

    def lengths(self, inputs: list[str]) -> list[int]:
        return list(map(len, self.tokenizer(inputs, truncation=False)["input_ids"]))

    def encode(self, inputs: list[str]) -> np.ndarray:
        self.model.eval()
        for parameter in self.model.parameters():
            parameter.requires_grad_(False)
        results = []
        with torch.inference_mode():
            for start in range(0, len(inputs), self.config.batch_size):
                values, _ = self.forward(inputs[start : start + self.config.batch_size])
                results.append(values.cpu().numpy())
        self.synchronize()
        return (
            np.concatenate(results).astype(np.float32)
            if results
            else np.empty((0, 768), np.float32)
        )

    def synchronize(self) -> None:
        synchronize(self.device)

    def memory(self) -> dict[str, Any]:
        return memory(self.device)
