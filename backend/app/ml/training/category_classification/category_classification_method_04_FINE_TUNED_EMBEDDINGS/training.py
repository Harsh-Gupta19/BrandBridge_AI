"""Train-only metric updates, checked exact resume, and disposable CUDA benchmark."""

import gc
import math
import os
import shutil
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import torch
from filelock import FileLock
from transformers import get_linear_schedule_with_warmup

from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.encoder import (
    encoder_input,
)
from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.checkpoint import (
    atomic_json,
    checked_manifest,
    restore_checkpoint,
    save_checkpoint,
)
from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.runtime import (
    configure,
    environment,
    synchronize,
)
from app.ml.training.category_classification.config import digest, file_hash, provenance

from .config import METHOD, MetricConfig
from .encoder import AdaptedEncoder, triplet_loss


def identity(config: MetricConfig, audit: dict[str, Any], device: str) -> dict[str, Any]:
    settings = config.model_dump(
        exclude={
            "output_root",
            "cache_root",
            "dataset_dir",
            "method01_archive",
            "method02_archive",
        }
    )
    settings["encoder"].pop("model_cache_dir")
    return {
        "method_id": METHOD,
        "settings": settings,
        "triplet_identity": audit["manifest_identity"],
        "environment": {k: v for k, v in environment(device).items() if k != "memory"},
        "sources": {p.name: file_hash(p) for p in Path(__file__).parent.glob("*.py")},
        "shared_sources": {
            str(p.relative_to(Path(__file__).parents[1])): file_hash(p)
            for p in Path(__file__).parents[1].rglob("*.py")
        },
        "resume": "same source/packages/device/settings/triplets; optimizer boundaries only",
    }


def update_window(
    encoder: Any,
    texts: dict[str, str],
    window: pd.DataFrame,
    optimizer: Any,
    scheduler: Any,
    config: MetricConfig,
) -> dict[str, Any]:
    """Sum triplet losses / actual window size, including partial final windows.

    Three sequences per triplet are concatenated in one forward pass per microbatch.
    Accumulation does not increase any pool of in-batch negatives.
    """
    encoder.model.train()
    optimizer.zero_grad(set_to_none=True)
    total, lengths = 0.0, []
    for start in range(0, len(window), config.microbatch):
        batch = window.iloc[start : start + config.microbatch]
        inputs = [
            encoder_input(texts[post_id])
            for key in ["anchor_id", "positive_id", "negative_id"]
            for post_id in batch[key]
        ]
        vectors, padded_length = encoder.forward(inputs)
        losses = triplet_loss(vectors, config.margin)
        if not torch.isfinite(losses).all():
            raise ValueError("Nonfinite triplet loss; stopping without optimizer update")
        (losses.sum() / len(window)).backward()
        total += float(losses.detach().sum())
        lengths.append(padded_length)
    parameters = [p for p in encoder.model.parameters() if p.requires_grad]
    if not any(p.grad is not None for p in parameters):
        raise ValueError("No encoder gradients")
    norm = torch.nn.utils.clip_grad_norm_(parameters, config.gradient_clip, error_if_nonfinite=True)
    optimizer.step()
    scheduler.step()
    if any(not torch.isfinite(p).all() for p in parameters):
        raise ValueError("Nonfinite encoder parameter after update")
    optimizer.zero_grad(set_to_none=True)
    return {
        "loss": total / len(window),
        "gradient_norm": float(norm),
        "triplets": len(window),
        "texts": 3 * len(window),
        "padding_lengths": lengths,
    }


def metric_train(
    config: MetricConfig,
    train: pd.DataFrame,
    triplets: pd.DataFrame,
    audit: dict[str, Any],
    directory: Path,
    *,
    smoke: bool = False,
    checkpoint: Path | None = None,
) -> Path:
    """Only CLI's explicitly gated CUDA path calls this function with a real encoder."""
    if not train.split.eq("Train").all() or not train.creator_role.eq("pool").all():
        raise ValueError("Metric learning requires Train-only pool captions")
    if not set(triplets[["anchor_id", "positive_id", "negative_id"]].to_numpy().ravel()) <= set(
        train.post_id
    ):
        raise ValueError("Triplet refers to a non-Train post")
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    device = configure(
        type(
            "Runtime",
            (),
            {
                "seed": config.seed,
                "torch_threads": config.encoder.torch_threads,
                "deterministic_warn_only": False,
                "device": "cuda",
            },
        )()
    )
    if device != "cuda":
        raise ValueError("CUDA required; do not run full encoder training on this Mac")
    lock = FileLock(str(directory / "training.lock"), timeout=1)
    with lock:
        return _train_locked(config, train, triplets, audit, directory, smoke, checkpoint, device)


def _train_locked(config, train, triplets, audit, directory, smoke, checkpoint, device):
    run_identity = identity(config, audit, device)
    width = config.microbatch * config.accumulation
    if smoke:
        # Take longest natural anchor first; only valid Train triplets, no fabricated texts.
        sizes = train.set_index("post_id").processed_caption.str.len()
        ranked = triplets.assign(length=triplets.anchor_id.map(sizes)).sort_values(
            "length", ascending=False
        )
        triplets = (
            ranked.head(config.smoke_updates * width).drop(columns="length").reset_index(drop=True)
        )
        run_identity["smoke_manifest"] = digest(triplets.to_dict("records"))
    steps = math.ceil(len(triplets) / width)
    if not steps:
        raise ValueError("No valid triplets")
    encoder = AdaptedEncoder(config)
    for parameter in encoder.model.parameters():
        parameter.requires_grad_(True)
    parameters = list(encoder.model.parameters())
    optimizer = torch.optim.AdamW(
        parameters, lr=config.learning_rate, weight_decay=config.weight_decay
    )
    scheduler = get_linear_schedule_with_warmup(
        optimizer,
        num_warmup_steps=math.ceil(steps * config.warmup_ratio),
        num_training_steps=steps,
    )
    cursor = {"global_step": 0, "next_triplet": 0, "epoch": 0, "history": []}
    if checkpoint:
        if checked_manifest(checkpoint, run_identity)["owner"] != directory.name:
            raise ValueError("Resume checkpoint belongs to another run")
        cursor = restore_checkpoint(
            checkpoint, encoder.model, optimizer, scheduler, run_identity, device
        )
    texts = train.set_index("post_id").processed_caption.to_dict()
    manifest_path = directory / "manifest.json"
    record = {
        "method_id": METHOD,
        "status": "running",
        "smoke": smoke,
        "dataset_hash": config.expected_dataset_hash,
        "split_hash": config.expected_split_hash,
        "identity": run_identity,
        "environment": environment(device),
        **provenance(),
        "trainable_parameters": sum(p.numel() for p in parameters if p.requires_grad),
        "total_parameters": sum(p.numel() for p in parameters),
        "encoder": encoder.identity,
        "cuda_device_name": torch.cuda.get_device_name(),
        "cuda_total_memory_bytes": torch.cuda.get_device_properties(0).total_memory,
        "encoder_loading_seconds": encoder.loading_seconds,
        "sampling_seconds": audit.get("sampling_seconds"),
        "test_access": False,
    }
    atomic_json(manifest_path, record)
    before = [p.detach().flatten()[:64].cpu().clone() for p in parameters] if smoke else []
    torch.cuda.reset_peak_memory_stats()
    started = time.perf_counter()
    latest = checkpoint
    try:
        for start in range(cursor["next_triplet"], len(triplets), width):
            synchronize(device)
            step_started = time.perf_counter()
            result = update_window(
                encoder, texts, triplets.iloc[start : start + width], optimizer, scheduler, config
            )
            synchronize(device)
            result.update(
                seconds=time.perf_counter() - step_started, optimizer_step=cursor["global_step"] + 1
            )
            cursor["history"].append(result)
            cursor.update(
                global_step=cursor["global_step"] + 1,
                next_triplet=min(start + width, len(triplets)),
            )
            history_temp = directory / "training_history.csv.pending"
            pd.DataFrame(cursor["history"]).to_csv(history_temp, index=False)
            os.replace(history_temp, directory / "training_history.csv")
            if (
                smoke
                or cursor["global_step"] % config.checkpoint_steps == 0
                or cursor["next_triplet"] == len(triplets)
            ):
                latest = save_checkpoint(
                    directory / "checkpoints",
                    encoder.model,
                    encoder.tokenizer,
                    optimizer,
                    scheduler,
                    cursor,
                    run_identity,
                    device,
                    directory.name,
                )
                # Retain only this run's previous resumable checkpoint after a successful save.
                from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.checkpoint import (
                    retain_owned,
                )

                retain_owned(directory / "checkpoints", 1, latest, directory.name)
            print(
                f"Metric step {cursor['global_step']}/{steps}; triplets {cursor['next_triplet']}/{len(triplets)}",
                flush=True,
            )
        record.update(
            status="complete",
            training_seconds=sum(r["seconds"] for r in cursor["history"]),
            attempt_wall_seconds=time.perf_counter() - started,
            memory=encoder.memory(),
            final_encoder=str(latest),
        )
        if smoke:
            changed = any(
                not torch.equal(old, p.detach().flatten()[:64].cpu())
                for old, p in zip(before, parameters, strict=True)
            )
            if not changed:
                raise ValueError("Smoke did not change sampled encoder parameters")
            if not any(r["gradient_norm"] > 0 for r in cursor["history"]):
                raise ValueError("Smoke has no nonzero encoder gradients")
            checked_manifest(latest, run_identity)
            del optimizer, scheduler, encoder, parameters
            gc.collect()
            torch.cuda.empty_cache()
            reloaded = AdaptedEncoder(config, latest)
            optimizer = torch.optim.AdamW(
                reloaded.model.parameters(),
                lr=config.learning_rate,
                weight_decay=config.weight_decay,
            )
            scheduler = get_linear_schedule_with_warmup(
                optimizer, math.ceil(steps * config.warmup_ratio), steps
            )
            restored = restore_checkpoint(
                latest, reloaded.model, optimizer, scheduler, run_identity, device
            )
            if restored != cursor:
                raise ValueError("Smoke resume cursor mismatch")
            sample_ids = triplets.anchor_id.head(3).tolist()
            synchronize(device)
            encoding_started = time.perf_counter()
            vectors = reloaded.encode([encoder_input(texts[p]) for p in sample_ids])
            if not np.isfinite(vectors).all():
                raise ValueError("Nonfinite reloaded embeddings")
            elapsed = time.perf_counter() - encoding_started
            seconds_per_triplet = sum(r["seconds"] for r in cursor["history"]) / len(triplets)
            record.update(
                maximum_padded_length=max(max(r["padding_lengths"]) for r in cursor["history"]),
                long_512_input_exercised=any(
                    512 in r["padding_lengths"] for r in cursor["history"]
                ),
                nonzero_encoder_gradients=True,
                encoder_parameters_changed=True,
                checkpoint_reload_verified=True,
                benchmark_triplets=len(triplets),
                benchmark_steps=cursor["history"],
                estimated_metric_seconds=audit["valid_triplets"] * seconds_per_triplet,
                estimated_encoding_seconds=33694 * elapsed / len(sample_ids),
                estimate_limitations="long-anchor sample, cold optimizer and only three encoding captions; excludes download/loading/checkpoint I/O/classifier/report; not a promise",
                encoding_sample_seconds=elapsed,
            )
            del reloaded, optimizer, scheduler
            gc.collect()
            torch.cuda.empty_cache()
            # Disposable, owned smoke checkpoint only; never used for real training/cache.
            shutil.rmtree(directory / "checkpoints")
            (directory / "latest_checkpoint.json").unlink()
            record["final_encoder"] = None
            record["smoke_weights_discarded"] = True
        else:
            atomic_json(
                directory / "final_encoder.json",
                {
                    "checkpoint": os.path.relpath(latest, directory),
                    "manifest_sha256": file_hash(latest / "checkpoint_manifest.json"),
                    "selection": "completed final one-epoch encoder; no Development selection",
                },
            )
        atomic_json(manifest_path, record)
    except Exception as error:
        record.update(status="failed", error=f"{type(error).__name__}: {error}")
        atomic_json(manifest_path, record)
        raise
    return directory
