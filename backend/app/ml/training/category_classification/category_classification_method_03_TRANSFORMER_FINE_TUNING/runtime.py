"""Explicit numerical policy, pinned public model download and local hardware details."""

from __future__ import annotations

import importlib.metadata
import math
import os
import platform
import random
import resource
from pathlib import Path
from typing import Any

import numpy as np
import psutil
import torch

from app.ml.training.category_classification.config import local_path

from .config import TransformerConfig


def configure(config: TransformerConfig) -> str:
    if os.environ.get("PYTORCH_ENABLE_MPS_FALLBACK") == "1":
        raise ValueError("Disable implicit MPS fallback; explicitly configure a different device")
    if os.environ.get("PYTORCH_MPS_HIGH_WATERMARK_RATIO") == "0":
        raise ValueError("MPS allocator safeguard must remain enabled for feasibility testing")
    torch.set_num_threads(config.torch_threads)
    random.seed(config.seed)
    np.random.seed(config.seed)
    torch.manual_seed(config.seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(config.seed)
    torch.use_deterministic_algorithms(True, warn_only=config.deterministic_warn_only)
    options = {
        "cpu": True,
        "mps": torch.backends.mps.is_available(),
        "cuda": torch.cuda.is_available(),
    }
    device = config.device
    if device == "auto":
        device = "mps" if options["mps"] else "cuda" if options["cuda"] else "cpu"
    if not options[device]:
        raise ValueError(f"Requested device {device} is unavailable")
    return device


def synchronize(device: str) -> None:
    if device == "mps":
        torch.mps.synchronize()
    elif device == "cuda":
        torch.cuda.synchronize()


def is_oom(error: Exception) -> bool:
    """MPS asynchronous failures can say 'Insufficient Memory'."""
    return isinstance(error, torch.OutOfMemoryError) or any(
        text in str(error).lower() for text in ["out of memory", "insufficient memory"]
    )


def memory(device: str) -> dict[str, Any]:
    result = {
        "process_rss_bytes": psutil.Process().memory_info().rss,
        "ram": psutil.virtual_memory()._asdict(),
        "process_peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        * (1 if platform.system() == "Darwin" else 1024),
    }
    if device == "mps":
        result.update(
            mps_allocated_bytes=torch.mps.current_allocated_memory(),
            mps_driver_bytes=torch.mps.driver_allocated_memory(),
            mps_recommended_max_bytes=torch.mps.recommended_max_memory(),
            peak_note="MPS sampled current/driver allocation, not a hardware peak counter",
        )
    elif device == "cuda":
        result["cuda_peak_allocated_bytes"] = torch.cuda.max_memory_allocated()
    return result


def environment(device: str) -> dict[str, Any]:
    return {
        "actual_device": device,
        "dtype": "float32",
        "autocast": False,
        "scaler": None,
        "runtime_fallback": False,
        "deterministic_algorithms": True,
        "deterministic_warn_only": torch.is_deterministic_algorithms_warn_only_enabled(),
        "bitwise_reproducibility_guaranteed": False,
        "platform": platform.platform(),
        "cpu_count": psutil.cpu_count(),
        "memory": memory(device),
        "libraries": {
            name: importlib.metadata.version(name)
            for name in [
                "torch",
                "transformers",
                "tokenizers",
                "numpy",
                "scipy",
                "scikit-learn",
                "safetensors",
            ]
        },
    }


def snapshot(config: TransformerConfig, download: bool = False) -> Path:
    from huggingface_hub import snapshot_download

    return Path(
        snapshot_download(
            config.model_id,
            revision=config.revision,
            cache_dir=str(local_path(config.model_cache_dir)),
            local_files_only=not download,
            allow_patterns=[
                "config.json",
                "tokenizer.json",
                "tokenizer_config.json",
                "sentencepiece.bpe.model",
                "model.safetensors",
                "README.md",
            ],
            max_workers=2,
        )
    )


def tokenizer(config: TransformerConfig) -> Any:
    from transformers import AutoTokenizer

    return AutoTokenizer.from_pretrained(
        snapshot(config), local_files_only=True, trust_remote_code=False, use_fast=True
    )


def build_model(
    config: TransformerConfig, labels: list[str], device: str
) -> tuple[Any, dict[str, Any]]:
    from transformers import AutoModelForSequenceClassification

    torch.manual_seed(config.seed)
    model, loading = AutoModelForSequenceClassification.from_pretrained(
        snapshot(config),
        num_labels=len(labels),
        id2label=dict(enumerate(labels)),
        label2id={name: i for i, name in enumerate(labels)},
        problem_type="single_label_classification",
        output_loading_info=True,
        local_files_only=True,
        trust_remote_code=False,
        low_cpu_mem_usage=True,
        attn_implementation="eager",
    )
    expected = {
        "classifier.dense.weight",
        "classifier.dense.bias",
        "classifier.out_proj.weight",
        "classifier.out_proj.bias",
    }
    if (
        set(loading["missing_keys"]) != expected
        or loading["mismatched_keys"]
        or loading["error_msgs"]
    ):
        raise ValueError(f"Unexpected model loading state: {loading}")
    # This pinned public checkpoint also contains the base pooler. Sequence
    # classification builds XLMRobertaModel(add_pooling_layer=False), so neither
    # those two pooler tensors nor the masked-LM head belongs to this architecture.
    allowed_unused = {
        "lm_head.bias",
        "lm_head.dense.bias",
        "lm_head.dense.weight",
        "lm_head.layer_norm.bias",
        "lm_head.layer_norm.weight",
        "lm_head.decoder.weight",
        "lm_head.decoder.bias",
        "roberta.pooler.dense.bias",
        "roberta.pooler.dense.weight",
    }
    if not set(loading["unexpected_keys"]) <= allowed_unused:
        raise ValueError(
            f"Unexpected discarded pretrained parameters: {loading['unexpected_keys']}"
        )
    for parameter in model.parameters():
        parameter.requires_grad_(True)
    if config.gradient_checkpointing:
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.float().to(device)
    return model, {
        "loading_info": loading,
        "total_parameters": sum(p.numel() for p in model.parameters()),
        "trainable_parameters": sum(p.numel() for p in model.parameters() if p.requires_grad),
        "new_head_keys": sorted(expected),
        "gradient_checkpointing": config.gradient_checkpointing,
    }


def optimizer_and_scheduler(
    model: torch.nn.Module, config: TransformerConfig, train_posts: int
) -> tuple[torch.optim.Optimizer, Any, int]:
    from transformers import get_linear_schedule_with_warmup

    decay, no_decay = [], []
    for name, parameter in model.named_parameters():
        (no_decay if name.endswith("bias") or "LayerNorm.weight" in name else decay).append(
            parameter
        )
    optimizer = torch.optim.AdamW(
        [
            {"params": decay, "weight_decay": config.weight_decay},
            {"params": no_decay, "weight_decay": 0.0},
        ],
        lr=config.learning_rate,
        betas=(config.adam_beta1, config.adam_beta2),
        eps=config.adam_epsilon,
        foreach=False,
        fused=False,
    )
    total = math.ceil(train_posts / config.effective_batch_size) * config.max_epochs
    scheduler = get_linear_schedule_with_warmup(
        optimizer, math.ceil(total * config.warmup_ratio), total
    )
    return optimizer, scheduler, total
