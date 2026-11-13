"""Atomic owned checkpoints and strict exact-resume identities at update boundaries."""

from __future__ import annotations

import importlib.metadata
import json
import os
import random
import shutil
import sys
import uuid
from pathlib import Path
from typing import Any

import numpy as np
import torch

from app.ml.training.category_classification.config import digest, file_hash

from .config import TransformerConfig


def atomic_json(path: Path, data: Any) -> None:
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    with temporary.open("x") as stream:
        json.dump(data, stream, indent=2, allow_nan=False, default=str)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def training_identity(
    config: TransformerConfig, labels: list[str], environment: dict[str, Any]
) -> dict[str, Any]:
    # Paths can move; fitting, data order, numerical environment and source cannot.
    settings = config.model_dump(
        exclude={
            "output_root",
            "model_cache_dir",
            "method01_archive",
            "method02_archive",
            "benchmark_steps",
            "benchmark_examples",
            "search_learning_rates",
            "search_class_weights",
            "max_candidates",
        }
    )
    sources = {p.name: file_hash(p) for p in Path(__file__).parent.glob("*.py")}
    return {
        "settings": settings,
        "labels": labels,
        "device": environment["actual_device"],
        "deterministic_warn_only": environment.get("deterministic_warn_only", False),
        "dtype": config.dtype,
        "libraries": environment["libraries"],
        "python": sys.version,
        "sources": sources,
        "numpy": importlib.metadata.version("numpy"),
        "resume_policy": "exact only at completed optimizer steps; deterministic per-epoch permutation; no dataloader workers",
    }


def rng_state(device: str) -> dict[str, Any]:
    result = {
        "python": random.getstate(),
        "numpy": np.random.get_state(),
        "torch": torch.get_rng_state(),
    }
    if device == "mps":
        result["mps"] = torch.mps.get_rng_state()
    elif device == "cuda":
        result["cuda"] = torch.cuda.get_rng_state_all()
    return result


def restore_rng(state: dict[str, Any], device: str) -> None:
    random.setstate(state["python"])
    np.random.set_state(state["numpy"])
    torch.set_rng_state(state["torch"])
    if device == "mps":
        torch.mps.set_rng_state(state["mps"])
    elif device == "cuda":
        torch.cuda.set_rng_state_all(state["cuda"])


def save_checkpoint(
    parent: Path,
    model,
    tokenizer,
    optimizer,
    scheduler,
    cursor: dict[str, Any],
    identity: dict[str, Any],
    device: str,
    owner: str,
) -> Path:
    parent.mkdir(parents=True, exist_ok=True)
    temporary = parent / (".pending_" + uuid.uuid4().hex)
    temporary.mkdir(mode=0o700)
    model.save_pretrained(temporary, safe_serialization=True)
    tokenizer.save_pretrained(temporary)
    torch.save(
        {
            "optimizer": optimizer.state_dict(),
            "scheduler": scheduler.state_dict(),
            "scaler": None,
            "rng": rng_state(device),
            "cursor": cursor,
        },
        temporary / "training_state.pt",
    )
    record = {
        "owner": owner,
        "identity": identity,
        "identity_sha256": digest(identity),
        "cursor": cursor,
        "boundary": "completed optimizer step; no pending gradients",
        "files": {p.name: file_hash(p) for p in temporary.iterdir() if p.is_file()},
    }
    atomic_json(temporary / "checkpoint_manifest.json", record)
    destination = parent / f"step_{cursor['global_step']:08d}_{uuid.uuid4().hex[:8]}"
    os.replace(temporary, destination)
    atomic_json(
        parent.parent / "latest_checkpoint.json",
        {"path": str(destination.relative_to(parent.parent)), "identity_sha256": digest(identity)},
    )
    return destination


def checked_manifest(path: Path, identity: dict[str, Any] | None = None) -> dict[str, Any]:
    manifest = json.loads((path / "checkpoint_manifest.json").read_text())
    if digest(manifest["identity"]) != manifest["identity_sha256"] or (
        identity is not None and manifest["identity"] != identity
    ):
        raise ValueError("Checkpoint is incompatible with exact resume; do not warm-start silently")
    for name, checksum in manifest["files"].items():
        if Path(name).name != name or file_hash(path / name) != checksum:
            raise ValueError("Checkpoint checksum/path mismatch")
    return manifest


def restore_checkpoint(
    path: Path, model, optimizer, scheduler, identity: dict[str, Any], device: str
) -> dict[str, Any]:
    from safetensors.torch import load_file

    checked_manifest(path, identity)
    model.load_state_dict(load_file(path / "model.safetensors", device="cpu"), strict=True)
    # Trusted locally written full checkpoints only: RNG state contains Python/NumPy objects.
    state = torch.load(path / "training_state.pt", map_location="cpu", weights_only=False)
    optimizer.load_state_dict(state["optimizer"])
    scheduler.load_state_dict(state["scheduler"])
    restore_rng(state["rng"], device)
    if state["scaler"] is not None:
        raise ValueError("Unexpected mixed-precision state in float32 checkpoint")
    return state["cursor"]


def retain_owned(parent: Path, keep: int, selected: Path, owner: str) -> None:
    """Delete only old latest checkpoints owned by this run after new save succeeds."""
    candidates = []
    for path in parent.glob("step_*"):
        manifest = json.loads((path / "checkpoint_manifest.json").read_text())
        if manifest["owner"] != owner or not path.resolve().is_relative_to(parent.resolve()):
            raise ValueError("Refuse retention across run ownership")
        candidates.append(path)
    ordered = sorted(candidates, key=lambda p: p.stat().st_mtime_ns, reverse=True)
    for path in ordered[keep:]:
        if path != selected:
            shutil.rmtree(path)
