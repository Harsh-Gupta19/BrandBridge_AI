"""Explicit pinned download and frozen E5 backend; heavy imports are lazy."""

from __future__ import annotations

import hashlib
import importlib.metadata
import platform
import re
import shutil
from pathlib import Path

import numpy as np

from .reader import digest

MODEL_ID = "intfloat/multilingual-e5-small"
REVISION = "fd1525a9fd15316a2d503bf26ab031a61d056e98"
WEIGHTS_SHA256 = "1a55775f53449dac10a2bcbc312469fac40b96d53198c407081a831f81c98477"
MODEL_FILES = (
    "config.json",
    "model.safetensors",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
)


class EmbeddingOOM(RuntimeError):
    """Recoverable batch allocation failure, never a precision/configuration switch."""


def preflight(device, local_root, minimum_disk_gib=4):
    import psutil
    import torch

    if device not in ("cuda", "cpu"):
        raise ValueError("choose cuda or explicitly choose cpu")
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError(
            'No GPU: select a GPU runtime, or explicitly set DEVICE="cpu" and rerun preflight. No fallback occurred.'
        )
    root = Path(local_root)
    root.mkdir(parents=True, exist_ok=True)
    disk = shutil.disk_usage(root)
    if disk.free < minimum_disk_gib * 1024**3:
        raise RuntimeError(
            "Insufficient local staging/cache disk; free space or select a fresh runtime"
        )
    return {
        "device": device,
        "gpu": torch.cuda.get_device_name(0) if device == "cuda" else None,
        "gpu_ram_bytes": torch.cuda.get_device_properties(0).total_memory
        if device == "cuda"
        else None,
        "cpu_count": psutil.cpu_count(),
        "ram_bytes": psutil.virtual_memory().total,
        "ram_available_bytes": psutil.virtual_memory().available,
        "disk_free_bytes": disk.free,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "versions": {
            p: importlib.metadata.version(p)
            for p in (
                "torch",
                "transformers",
                "numpy",
                "pyarrow",
                "huggingface-hub",
                "tokenizers",
                "safetensors",
            )
        },
    }


def download_pinned(local_root, *, allow_download=False, revision=REVISION):
    if not allow_download:
        raise ValueError("explicit ALLOW_MODEL_DOWNLOAD=True is required")
    if revision != REVISION or not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("encoder/tokenizer must use the recorded immutable revision")
    from huggingface_hub import HfApi, snapshot_download

    info = HfApi(token=False).model_info(
        MODEL_ID, revision=revision, files_metadata=True
    )
    if info.sha != revision:
        raise ValueError("Hub resolved a different commit")
    remote = {f.rfilename: f for f in info.siblings}
    if not set(MODEL_FILES) <= set(remote):
        raise ValueError("pinned repository lacks required fast-tokenizer/weight files")
    expected_size = sum(remote[name].size for name in MODEL_FILES)
    root = Path(
        snapshot_download(
            MODEL_ID,
            revision=revision,
            cache_dir=str(Path(local_root)),
            allow_patterns=list(MODEL_FILES),
            max_workers=2,
            token=False,
        )
    )
    files = {}
    for name in MODEL_FILES:
        path = root / name
        actual = digest(path)
        entry = remote[name]
        if path.stat().st_size != entry.size:
            raise ValueError("download size mismatch")
        if name == "model.safetensors":
            if actual != WEIGHTS_SHA256:
                raise ValueError("pinned safetensors SHA256 mismatch")
        elif getattr(entry, "lfs", None):
            lfs = entry.lfs
            expected = lfs["sha256"] if isinstance(lfs, dict) else lfs.sha256
            if actual != expected:
                raise ValueError("pinned LFS SHA256 mismatch: " + name)
        elif entry.blob_id:
            content = path.read_bytes()
            oid = hashlib.sha1(
                b"blob " + str(len(content)).encode() + b"\0" + content
            ).hexdigest()
            if oid != entry.blob_id:
                raise ValueError("pinned git-blob hash mismatch: " + name)
        files[name] = {"sha256": actual, "bytes": path.stat().st_size}
    return root, {
        "model_id": MODEL_ID,
        "encoder_revision": revision,
        "tokenizer_revision": revision,
        "expected_download_bytes": expected_size,
        "artifact_bytes": sum(v["bytes"] for v in files.values()),
        "files": files,
        "weights_verified_against_recorded_sha256": True,
    }


def mean_pool(hidden, mask):
    """Exclude padding BEFORE summation, then float32 attention-mask mean + L2."""
    import torch

    hidden = hidden.float().masked_fill(~mask[..., None].bool(), 0.0)
    pooled = hidden.sum(dim=1) / mask.sum(dim=1)[..., None].clamp_min(1)
    return torch.nn.functional.normalize(pooled, p=2, dim=1)


class FrozenE5:
    def __init__(self, root, device, metadata, max_length=128):
        import torch
        from transformers import AutoModel, AutoTokenizer

        if device not in ("cpu", "cuda") or (
            device == "cuda" and not torch.cuda.is_available()
        ):
            raise RuntimeError("requested explicit device unavailable")
        self.device = device
        self.metadata = metadata
        self.max_length = max_length
        torch.manual_seed(42)
        torch.backends.cuda.matmul.allow_tf32 = False
        torch.backends.cudnn.allow_tf32 = False
        torch.set_float32_matmul_precision("highest")
        self.tokenizer = AutoTokenizer.from_pretrained(
            str(root), local_files_only=True, trust_remote_code=False, use_fast=True
        )
        self.model = (
            AutoModel.from_pretrained(
                str(root),
                local_files_only=True,
                trust_remote_code=False,
                use_safetensors=True,
                torch_dtype=torch.float32,
                attn_implementation="eager",
            )
            .to(device)
            .float()
            .eval()
        )
        for p in self.model.parameters():
            p.requires_grad_(False)
        if self.model.config.hidden_size != 384:
            raise ValueError("wrong model dimension")

    def lengths(self, texts):
        return self.tokenizer(
            texts,
            add_special_tokens=True,
            truncation=False,
            padding=False,
            return_length=True,
        )["length"]

    def encode(self, texts):
        import torch

        # Inputs already contain the versioned literal query prefix. Do not modify them.
        batch = self.tokenizer(
            texts,
            max_length=self.max_length,
            padding=True,
            truncation=True,
            return_tensors="pt",
        )
        try:
            batch = {k: v.to(self.device) for k, v in batch.items()}
            with (
                torch.inference_mode(),
                torch.autocast(device_type=self.device, enabled=False),
            ):
                output = self.model(**batch).last_hidden_state
                vectors = mean_pool(output, batch["attention_mask"])
            return vectors.cpu().numpy().astype(np.float32, copy=False)
        except torch.OutOfMemoryError as exc:
            if self.device == "cuda":
                torch.cuda.empty_cache()
            raise EmbeddingOOM(
                "Device allocation failed; completed chunks remain valid"
            ) from exc
