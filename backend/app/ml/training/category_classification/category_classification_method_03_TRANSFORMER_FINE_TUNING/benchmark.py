"""Disposable Train-only full-parameter feasibility benchmark; never a baseline checkpoint."""

from __future__ import annotations

import gc
import math
import shutil
import time
from pathlib import Path
from typing import Any

import torch

from app.ml.training.category_classification.config import local_path, write_json
from app.ml.training.category_classification.data_contract import verified_captions

from .checkpoint import checked_manifest, save_checkpoint, training_identity
from .config import TransformerConfig
from .data import collate, token_audit
from .loss import accumulated_loss, denominator, train_class_weights
from .runtime import (
    build_model,
    environment,
    is_oom,
    memory,
    optimizer_and_scheduler,
    synchronize,
    tokenizer,
)
from .training import new_run


def smoke(config: TransformerConfig, device: str) -> Path:
    benchmark_started = time.perf_counter()
    directory = new_run(config, "smoke")
    record: dict[str, Any] = {
        "method_id": config.method_id,
        "purpose": "disposable_smoke_not_baseline",
        "status": "running",
        "device": device,
        "dtype": "float32",
        "training_split": "Train",
        "steps_completed": 0,
        "full_training": False,
        "test_access": False,
        "database_access": False,
        "memory_samples": {"initial": memory(device)},
    }
    try:
        data, _, audit = verified_captions(
            local_path(config.dataset_dir), config.expected_dataset_hash, config.expected_split_hash
        )
        labels = audit["category_vocabulary"]
        tok = tokenizer(config)
        metadata, info = token_audit(data, tok, config.max_length)
        info.update(model_id=config.model_id, revision=config.revision)
        metadata.to_parquet(directory / "token_metadata.parquet", index=False)
        write_json(directory / "token_audit.json", info)
        train = data[data.split.eq("Train")].reset_index(drop=True)
        train_metadata = metadata[metadata.split.eq("Train")].reset_index(drop=True)
        long_ids = train_metadata.loc[
            train_metadata.token_count.ge(config.max_length), "post_id"
        ].sort_values()
        if long_ids.empty:
            raise ValueError(
                "No actual Train example reaches configured maximum; explicitly design a Train-only padded benchmark"
            )
        chosen = [str(long_ids.iloc[0])]
        choices = (
            train[
                train.processed_caption.str.contains(r"[\u0900-\u097f]", regex=True)
            ].post_id.tolist()
            + train.post_id.tolist()
        )
        for value in choices:
            if len(chosen) >= config.benchmark_examples:
                break
            if value not in chosen:
                chosen.append(value)
            if len(chosen) >= config.benchmark_examples:
                break
        indices = [int(train.index[train.post_id.eq(value)][0]) for value in chosen]
        write_json(
            directory / "benchmark_records.json",
            {
                "post_ids": chosen,
                "split": "Train",
                "token_counts": train_metadata.set_index("post_id")
                .loc[chosen]
                .token_count.tolist(),
                "contains_max_length_example": True,
                "training_batch_is_partial_effective_batch": len(indices)
                < config.effective_batch_size,
            },
        )
        record["stage"] = "model_loading"
        started = time.perf_counter()
        model, model_info = build_model(config, labels, device)
        synchronize(device)
        record.update(model_loading_seconds=time.perf_counter() - started, model=model_info)
        record["environment"] = environment(device)
        record["memory_samples"]["loaded"] = memory(device)
        # Warmup is zero only in this disposable benchmark so its first AdamW step
        # changes weights. The future baseline still uses the configured 10% warmup.
        smoke_config = config.model_copy(update={"warmup_ratio": 0.0})
        optimizer, scheduler, _ = optimizer_and_scheduler(model, smoke_config, len(train))
        record["benchmark_optimizer_override"] = (
            "warmup_ratio=0 only to verify first-step updates; baseline remains 0.1"
        )
        weights = train_class_weights(data, labels, config.class_weight).to(device)
        encoder_parameter = model.roberta.encoder.layer[0].attention.self.query.weight
        head_parameter = model.classifier.out_proj.weight
        encoder_before = encoder_parameter.detach().cpu().clone()
        head_before = head_parameter.detach().cpu().clone()
        forward_seconds, backward_seconds, optimizer_seconds = 0.0, 0.0, 0.0
        record["stage"] = "forward_backward"
        model.train()
        for step in range(config.benchmark_steps):
            optimizer.zero_grad(set_to_none=True)
            targets_all = torch.tensor(
                [labels.index(value) for value in train.iloc[indices].category], device=device
            )
            normalizer = denominator(targets_all, weights)
            loss_total = 0.0
            for start in range(0, len(indices), config.microbatch_size):
                inputs, targets = collate(
                    train,
                    indices[start : start + config.microbatch_size],
                    tok,
                    labels,
                    config.max_length,
                    device,
                )
                if start == 0 and int(inputs["input_ids"].shape[1]) != config.max_length:
                    raise ValueError(
                        "Benchmark must contain an actual full-length padded/truncated example"
                    )
                synchronize(device)
                started = time.perf_counter()
                logits = model(**inputs).logits
                loss = accumulated_loss(logits, targets, weights, normalizer)
                synchronize(device)
                forward_seconds += time.perf_counter() - started
                if not torch.isfinite(loss):
                    raise FloatingPointError("Nonfinite real-model loss")
                started = time.perf_counter()
                loss.backward()
                synchronize(device)
                backward_seconds += time.perf_counter() - started
                loss_total += float(loss.detach().cpu())
                record["memory_samples"][f"backward_{step}_{start}"] = memory(device)
                record.update(
                    forward_seconds=forward_seconds,
                    backward_seconds=backward_seconds,
                    loss=loss_total,
                )
            record["encoder_gradient_nonzero"] = encoder_parameter.grad is not None and bool(
                encoder_parameter.grad.detach().abs().sum().cpu() > 0
            )
            record["head_gradient_nonzero"] = head_parameter.grad is not None and bool(
                head_parameter.grad.detach().abs().sum().cpu() > 0
            )
            record["stage"] = "optimizer_step"
            started = time.perf_counter()
            grad_norm = torch.nn.utils.clip_grad_norm_(
                model.parameters(), config.max_grad_norm, error_if_nonfinite=True, foreach=False
            )
            record["finite_gradients"] = bool(torch.isfinite(grad_norm))
            optimizer.step()
            scheduler.step()
            synchronize(device)
            optimizer_seconds += time.perf_counter() - started
            optimizer.zero_grad(set_to_none=True)
            record.update(
                steps_completed=step + 1,
                loss=loss_total,
                forward_seconds=forward_seconds,
                backward_seconds=backward_seconds,
                optimizer_step_seconds=optimizer_seconds,
            )
            record["memory_samples"][f"optimizer_{step}"] = memory(device)
        record["encoder_updated"] = bool((encoder_parameter.detach().cpu() != encoder_before).any())
        record["head_updated"] = bool((head_parameter.detach().cpu() != head_before).any())
        if not all(
            record[key]
            for key in [
                "encoder_gradient_nonzero",
                "head_gradient_nonzero",
                "finite_gradients",
                "encoder_updated",
                "head_updated",
            ]
        ):
            raise ValueError("Full-parameter update validation failed")
        model.eval()
        inputs, _ = collate(train, [indices[-1]], tok, labels, config.max_length, device)
        with torch.inference_mode():
            expected = model(**inputs).logits.detach().cpu()
        parameter_bytes = model_info["total_parameters"] * 4
        record["required_checkpoint_estimate_bytes"] = parameter_bytes * 3
        record["stage"] = "checkpoint_save"
        identity = training_identity(config, labels, record["environment"])
        identity["purpose"] = "disposable_smoke_not_valid_for_baseline_resume"
        full_checkpoint_fits = (
            shutil.disk_usage(directory).free >= parameter_bytes * 3 + 256 * 1024**2
        )
        if full_checkpoint_fits:
            checkpoint = save_checkpoint(
                directory / "checkpoints",
                model,
                tok,
                optimizer,
                scheduler,
                {"epoch": 0, "next_offset": len(indices), "global_step": config.benchmark_steps},
                identity,
                device,
                directory.name,
            )
            checked_manifest(checkpoint, identity)
            record["resumable_checkpoint_saved"] = True
        else:
            if shutil.disk_usage(directory).free < parameter_bytes + 256 * 1024**2:
                raise OSError(
                    "Insufficient disk even for a disposable model-only save/reload check"
                )
            checkpoint = directory / "disposable_model_only"
            model.save_pretrained(checkpoint, safe_serialization=True)
            tok.save_pretrained(checkpoint)
            record.update(
                resumable_checkpoint_saved=False,
                checkpoint_limitation="Insufficient disk for real AdamW state checkpoint; model/tokenizer save-reload only. Full resume is validated by tiny fixtures, not claimed validated on this real checkpoint.",
            )
            print(record["checkpoint_limitation"], flush=True)
        # Release AdamW moments and gradients before reloading a second model on
        # this 8GB machine. No state from this model is used to start the baseline.
        del optimizer, scheduler, encoder_parameter, head_parameter, model, logits, loss
        gc.collect()
        if device == "mps":
            torch.mps.empty_cache()
        elif device == "cuda":
            torch.cuda.empty_cache()
        from transformers import AutoModelForSequenceClassification

        restored = (
            AutoModelForSequenceClassification.from_pretrained(
                checkpoint,
                local_files_only=True,
                trust_remote_code=False,
                attn_implementation="eager",
            )
            .float()
            .to(device)
            .eval()
        )
        with torch.inference_mode():
            actual = restored(**inputs).logits.detach().cpu()
        torch.testing.assert_close(actual, expected, rtol=1e-4, atol=1e-5)
        record.update(
            checkpoint_save_reload_consistent=True,
            checkpoint=str(checkpoint.relative_to(directory)),
            status="complete" if full_checkpoint_fits else "partial_checkpoint_validation",
            stage="complete",
        )
        steps_per_epoch = math.ceil(len(train) / config.effective_batch_size)
        per_caption = (forward_seconds + backward_seconds) / (len(indices) * config.benchmark_steps)
        epoch_estimate = (
            per_caption * len(train)
            + (optimizer_seconds / config.benchmark_steps) * steps_per_epoch
        )
        record["estimates"] = {
            "optimizer_steps_per_epoch": steps_per_epoch,
            "maximum_optimizer_steps": steps_per_epoch * config.max_epochs,
            "training_only_epoch_seconds": epoch_estimate,
            "training_only_maximum_run_seconds": epoch_estimate * config.max_epochs,
            "evaluation_addition_note": "Each epoch also evaluates all Train and Development captions; checkpoint/report/disk/loading times excluded. Sample contains a 512-token extreme and Hindi where available; estimates are not promises.",
            "model_weights_bytes": parameter_bytes,
            "latest_resumable_checkpoint_estimate_bytes": 3 * parameter_bytes,
            "full_run_peak_disk_free_estimate_bytes": parameter_bytes
            * (config.max_epochs + 3 * (config.keep_latest_checkpoints + 1))
            + 512 * 1024**2,
        }
    except Exception as error:
        record.update(
            status="failed",
            failure=f"{type(error).__name__}: {error}",
            oom=is_oom(error),
        )
        try:
            record["memory_samples"]["failure"] = memory(device)
        except RuntimeError:
            record["failure_memory_unavailable"] = True
        raise
    finally:
        record["elapsed_seconds"] = time.perf_counter() - benchmark_started
        write_json(directory / "benchmark.json", record)
        write_json(directory / "manifest.json", record)
        print("Disposable benchmark results:", directory / "benchmark.json", flush=True)
    return directory
