"""Pinned, inference-only E5 encoder. Heavy imports stay out of ordinary unit tests."""

from __future__ import annotations

import importlib.metadata
import os
import platform
from typing import Any

import numpy as np

from app.ml.training.category_classification.config import local_path
from app.ml.training.category_classification.text import clean_caption

from .config import EncoderConfig


def encoder_input(caption: str) -> str:
    """Idempotent prefixing after shared cleaning; never lowercase or inject labels.

    Existing leading 'query: ' markers are interpreted as pipeline prefixes. Original
    and shared-cleaned caption hashes remain preserved separately from this input.
    """
    text = clean_caption(caption)
    while text.startswith("query: "):
        text = text[7:]
    if text == "query:":
        text = ""
    return "query: " + text


def download_model(config: EncoderConfig) -> str:
    """One public pinned model, safetensors only; no remote code or alternate encoders."""
    from huggingface_hub import snapshot_download

    return snapshot_download(
        config.model_id,
        revision=config.revision,
        cache_dir=str(local_path(config.model_cache_dir)),
        local_files_only=config.local_files_only,
        allow_patterns=[
            "*.json",
            "tokenizer.*",
            "sentencepiece*",
            "special_tokens_map.json",
            "vocab.*",
            "README.md",
            "modules.json",
            "1_Pooling/config.json",
            "model.safetensors",
        ],
        max_workers=2,
    )


class E5Encoder:
    """Verified mean-pooling Sentence Transformer, frozen float32 and unit-normalised."""

    def __init__(self, config: EncoderConfig, *, local_snapshot: str | None = None):
        import torch
        from sentence_transformers import SentenceTransformer, models

        if os.environ.get("PYTORCH_ENABLE_MPS_FALLBACK") == "1":
            raise ValueError(
                "Disable implicit MPS fallback; choose CPU explicitly after a failed smoke"
            )
        torch.set_num_threads(config.torch_threads)
        torch.manual_seed(42)
        torch.use_deterministic_algorithms(True)
        available = {
            "cpu": True,
            "mps": torch.backends.mps.is_available(),
            "cuda": torch.cuda.is_available(),
        }
        actual = (
            ("mps" if available["mps"] else "cuda" if available["cuda"] else "cpu")
            if config.device == "auto"
            else config.device
        )
        if not available[actual]:
            raise ValueError(
                f"Requested device {actual} unavailable; choose an explicit supported device"
            )
        self.config = config
        self.device = actual
        # Colab readiness can bind a verified local snapshot without any Hub resolution.
        self.snapshot = local_snapshot if local_snapshot is not None else download_model(config)
        self.model = SentenceTransformer(
            self.snapshot, device=actual, trust_remote_code=False, local_files_only=True
        )
        self.model.max_seq_length = config.max_length
        self.model.float().eval()
        for parameter in self.model.parameters():
            parameter.requires_grad_(False)
        pools = [module for module in self.model if isinstance(module, models.Pooling)]
        if len(pools) != 1 or not pools[0].pooling_mode_mean_tokens:
            raise ValueError("E5 must use exactly one attention-mask-aware mean-pooling module")
        pool_config = pools[0].get_config_dict()
        if any(
            value
            for key, value in pool_config.items()
            if key.startswith("pooling_mode_") and key != "pooling_mode_mean_tokens"
        ):
            raise ValueError(
                "Unexpected extra pooling mode; do not silently change embedding recipe"
            )
        if self.model.get_sentence_embedding_dimension() != config.dimension:
            raise ValueError("Expected 768-dimensional E5 embeddings")
        self.identity = {
            **config.model_dump(),
            "actual_device": actual,
            "requested_device": config.device,
            "device_selection": "auto availability choice; no runtime fallback"
            if config.device == "auto"
            else "explicit",
            "tokenizer_revision": config.revision,
            "pooling_config": pool_config,
            "encoder_lowercase": False,
            "eval_mode": True,
            "all_parameters_frozen": True,
            "torch_deterministic_algorithms": True,
            "libraries": {
                name: importlib.metadata.version(name)
                for name in [
                    "torch",
                    "transformers",
                    "sentence-transformers",
                    "tokenizers",
                    "numpy",
                ]
            },
            "hardware": {"platform": platform.platform(), "machine": platform.machine()},
        }

    def lengths(self, inputs: list[str]) -> list[int]:
        if not inputs:
            return []
        encoded = self.model.tokenizer(
            inputs, truncation=False, padding=False, add_special_tokens=True, return_length=True
        )
        return list(map(int, encoded["length"]))

    def encode(self, inputs: list[str]) -> np.ndarray:
        import torch

        if not inputs:
            return np.empty((0, 768), dtype=np.float32)
        # Explicit empty prompt prevents Sentence Transformers adding another prefix.
        with torch.inference_mode():
            result = self.model.encode(
                inputs,
                batch_size=self.config.batch_size,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
                prompt="",
                precision="float32",
            )
        self.synchronize()
        return np.asarray(result, dtype=np.float32)

    def synchronize(self) -> None:
        import torch

        if self.device == "mps":
            torch.mps.synchronize()
        elif self.device == "cuda":
            torch.cuda.synchronize()

    def memory(self) -> dict[str, Any]:
        import psutil
        import torch

        result = {"process_rss_bytes": psutil.Process().memory_info().rss}
        if self.device == "mps":
            result["mps_allocated_bytes"] = torch.mps.current_allocated_memory()
            result["mps_driver_allocated_bytes"] = torch.mps.driver_allocated_memory()
        elif self.device == "cuda":
            result["cuda_peak_allocated_bytes"] = torch.cuda.max_memory_allocated()
        return result
