"""Full-parameter Train-only optimisation, exact update-boundary resume and epoch selection."""

from __future__ import annotations

import html
import json
import math
import os
import shutil
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import torch

from app.ml.evaluation.category_classification import evaluate, write_report
from app.ml.training.category_classification.config import (
    digest,
    file_hash,
    local_path,
    private_directory,
    provenance,
    write_json,
)
from app.ml.training.category_classification.data_contract import verified_captions

from .checkpoint import (
    atomic_json,
    restore_checkpoint,
    retain_owned,
    save_checkpoint,
    training_identity,
)
from .config import METHOD, TransformerConfig
from .data import collate, epoch_order, token_audit, validate_frame
from .evaluation import (
    archive_references,
    archived_category_metrics,
    breakdowns,
    nutrition,
    predict_frame,
)
from .inference import predict_captions, save_bundle
from .loss import accumulated_loss, denominator, train_class_weights
from .runtime import environment, is_oom, optimizer_and_scheduler, synchronize


def new_run(config: TransformerConfig, action: str) -> Path:
    directory = local_path(config.output_root) / (
        datetime.now(UTC).strftime("%Y-%m-%d_%H%M%S")
        + "_"
        + METHOD
        + "_"
        + action
        + "_"
        + uuid.uuid4().hex[:8]
    )
    private_directory(directory)
    write_json(directory / "config.json", config.model_dump())
    return directory


def update_window(
    model,
    tokenizer,
    train: pd.DataFrame,
    indices: list[int],
    labels: list[str],
    weights: torch.Tensor,
    optimizer,
    scheduler,
    config: TransformerConfig,
    device: str,
) -> tuple[float, float]:
    """Accumulate one real effective batch; partial tails use their actual denominator."""
    if not train.split.eq("Train").all():
        raise ValueError("Parameter updates are restricted to Train records")
    model.train()
    optimizer.zero_grad(set_to_none=True)
    mapping = {name: index for index, name in enumerate(labels)}
    all_targets = torch.tensor(
        [mapping[value] for value in train.iloc[indices].category], device=device
    )
    normalizer = denominator(all_targets, weights)
    loss_total = 0.0
    for start in range(0, len(indices), config.microbatch_size):
        inputs, targets = collate(
            train,
            indices[start : start + config.microbatch_size],
            tokenizer,
            labels,
            config.max_length,
            device,
        )
        logits = model(**inputs).logits
        loss = accumulated_loss(logits, targets, weights, normalizer)
        if not torch.isfinite(loss):
            raise FloatingPointError("Nonfinite training loss")
        loss.backward()
        loss_total += float(loss.detach().cpu())
    norm = torch.nn.utils.clip_grad_norm_(
        model.parameters(), config.max_grad_norm, error_if_nonfinite=True
    )
    optimizer.step()
    scheduler.step()
    optimizer.zero_grad(set_to_none=True)
    return loss_total, float(norm.detach().cpu())


def is_improvement(score: float, best: float | None) -> bool:
    return math.isfinite(score) and (best is None or score > best)


def save_selected(directory: Path, model, tokenizer, epoch: int, score: float) -> Path:
    parent = directory / "selected"
    parent.mkdir(exist_ok=True)
    temporary = parent / (".pending_" + uuid.uuid4().hex)
    model.save_pretrained(temporary, safe_serialization=True)
    tokenizer.save_pretrained(temporary)
    atomic_json(
        temporary / "selection.json",
        {
            "epoch": epoch,
            "macro_f1": score,
            "files": {path.name: file_hash(path) for path in temporary.iterdir() if path.is_file()},
        },
    )
    destination = parent / f"epoch_{epoch:03d}_{uuid.uuid4().hex[:8]}"
    os.replace(temporary, destination)
    atomic_json(
        directory / "selected_checkpoint.json",
        {"path": str(destination.relative_to(directory)), "epoch": epoch, "macro_f1": score},
    )
    return destination


def resume_selection(checkpoint: Path, directory: Path, cursor: dict[str, Any]) -> None:
    if not cursor["best_checkpoint"]:
        return
    source_root = checkpoint.parent.parent
    source = (source_root / cursor["best_checkpoint"]).resolve()
    if not source.is_relative_to(source_root.resolve()):
        raise ValueError("Unsafe previous selected checkpoint")
    selection = json.loads((source / "selection.json").read_text())
    for filename, checksum in selection["files"].items():
        if Path(filename).name != filename or file_hash(source / filename) != checksum:
            raise ValueError("Previous best checkpoint integrity differs")
    target = directory / "selected" / ("resumed_" + source.name)
    target.parent.mkdir(exist_ok=True)
    shutil.copytree(source, target)
    cursor["best_checkpoint"] = str(target.relative_to(directory))


def run(
    config: TransformerConfig, model, tokenizer, device: str, checkpoint: Path | None = None
) -> Path:
    data, metadata, audit = verified_captions(
        local_path(config.dataset_dir), config.expected_dataset_hash, config.expected_split_hash
    )
    validate_frame(data)
    labels = audit["category_vocabulary"]
    references = archive_references(config, labels)
    directory = new_run(config, "resume" if checkpoint else "baseline")
    record = {
        "method_id": METHOD,
        "status": "running",
        "run_id": directory.name,
        "dataset_hash": metadata["dataset_hash"],
        "split_hash": metadata["split_hash"],
        "labels": labels,
        "environment": environment(device),
        "training_source": "Train only",
        "parent_checkpoint": str(checkpoint) if checkpoint else None,
        "test_access": False,
        **provenance(),
    }
    write_json(directory / "manifest.json", record)
    attempt_started = time.perf_counter()
    try:
        parameters = sum(parameter.numel() for parameter in model.parameters())
        record["total_parameters"] = parameters
        record["trainable_parameters"] = sum(
            parameter.numel() for parameter in model.parameters() if parameter.requires_grad
        )
        if record["trainable_parameters"] != parameters:
            raise ValueError("Method 03 requires full fine-tuning of every encoder/head parameter")
        required = (
            parameters * 4 * (config.max_epochs + 3 * (config.keep_latest_checkpoints + 1))
            + 512 * 1024**2
        )
        if shutil.disk_usage(directory).free < required:
            raise OSError(
                f"Insufficient disk for atomic resumable + selected checkpoints: need approximately {required} free bytes"
            )
        identity = training_identity(config, labels, record["environment"])
        record["training_identity"] = identity
        token_metadata, token_info = token_audit(data, tokenizer, config.max_length)
        token_info.update(model_id=config.model_id, revision=config.revision)
        write_json(directory / "token_audit.json", token_info)
        token_metadata.to_parquet(directory / "token_metadata.parquet", index=False)
        data = data.merge(
            token_metadata[["post_id", "token_count", "truncated"]],
            on="post_id",
            validate="one_to_one",
            sort=False,
        )
        train, dev = [
            data[data.split.eq(split)].reset_index(drop=True) for split in ["Train", "Development"]
        ]
        weights = train_class_weights(data, labels, config.class_weight).to(device)
        write_json(
            directory / "class_weights.json", dict(zip(labels, weights.cpu().tolist(), strict=True))
        )
        optimizer, scheduler, total_steps = optimizer_and_scheduler(model, config, len(train))
        cursor = {
            "epoch": 0,
            "next_offset": 0,
            "global_step": 0,
            "best_score": None,
            "best_checkpoint": None,
            "non_improving_epochs": 0,
            "history": [],
            "epoch_loss_sum": 0.0,
            "epoch_weight_sum": 0.0,
            "order_fingerprint": None,
        }
        if checkpoint:
            cursor = restore_checkpoint(checkpoint, model, optimizer, scheduler, identity, device)
            resume_selection(checkpoint, directory, cursor)
        started = time.perf_counter()
        while (
            cursor["epoch"] < config.max_epochs and cursor["non_improving_epochs"] < config.patience
        ):
            epoch = cursor["epoch"]
            order = epoch_order(len(train), config.seed, epoch)
            order_hash = digest(order)
            if cursor["order_fingerprint"] not in {None, order_hash} or cursor[
                "next_offset"
            ] not in [*range(0, len(train), config.effective_batch_size), len(train)]:
                raise ValueError("Checkpoint data-order/cursor differs from exact resume")
            cursor["order_fingerprint"] = order_hash
            for start in range(cursor["next_offset"], len(train), config.effective_batch_size):
                indices = order[start : start + config.effective_batch_size]
                loss, grad_norm = update_window(
                    model,
                    tokenizer,
                    train,
                    indices,
                    labels,
                    weights,
                    optimizer,
                    scheduler,
                    config,
                    device,
                )
                cursor.update(
                    next_offset=start + len(indices), global_step=cursor["global_step"] + 1
                )
                targets = torch.tensor(
                    [labels.index(value) for value in train.iloc[indices].category], device=device
                )
                batch_weight = float(denominator(targets, weights).cpu())
                cursor["epoch_loss_sum"] += loss * batch_weight
                cursor["epoch_weight_sum"] += batch_weight
                if cursor["global_step"] % config.checkpoint_every_steps == 0:
                    latest = save_checkpoint(
                        directory / "checkpoints",
                        model,
                        tokenizer,
                        optimizer,
                        scheduler,
                        cursor,
                        identity,
                        device,
                        directory.name,
                    )
                    retain_owned(
                        directory / "checkpoints",
                        config.keep_latest_checkpoints,
                        latest,
                        directory.name,
                    )
                    print(
                        f"Epoch {epoch + 1}, step {cursor['global_step']}/{total_steps}, loss={loss:.6f}, grad_norm={grad_norm:.4f}",
                        flush=True,
                    )
            train_pred, _, train_loss, _ = predict_frame(
                model,
                tokenizer,
                train,
                labels,
                config.max_length,
                config.evaluation_batch_size,
                device,
                weights,
            )
            dev_pred, _, dev_loss, _ = predict_frame(
                model,
                tokenizer,
                dev,
                labels,
                config.max_length,
                config.evaluation_batch_size,
                device,
                weights,
            )
            train_scores, _, _ = evaluate(train, train_pred, labels)
            scores, _, _ = evaluate(dev, dev_pred, labels)
            improvement = is_improvement(scores["macro_f1"], cursor["best_score"])
            if improvement:
                selected = save_selected(directory, model, tokenizer, epoch + 1, scores["macro_f1"])
                cursor.update(
                    best_score=scores["macro_f1"],
                    best_checkpoint=str(selected.relative_to(directory)),
                    non_improving_epochs=0,
                )
            else:
                cursor["non_improving_epochs"] += 1
            cursor["history"].append(
                {
                    "epoch": epoch + 1,
                    "train_loss": train_loss,
                    "train_macro_f1_diagnostic": train_scores["macro_f1"],
                    "train_accuracy_diagnostic": train_scores["accuracy"],
                    "development_loss": dev_loss,
                    "development_macro_f1": scores["macro_f1"],
                    "development_accuracy": scores["accuracy"],
                    "global_step": cursor["global_step"],
                    "selected": improvement,
                    "online_train_weighted_loss": cursor["epoch_loss_sum"]
                    / cursor["epoch_weight_sum"],
                }
            )
            pd.DataFrame(cursor["history"]).to_csv(directory / "training_history.csv", index=False)
            cursor.update(
                epoch=epoch + 1,
                next_offset=0,
                order_fingerprint=None,
                epoch_loss_sum=0.0,
                epoch_weight_sum=0.0,
            )
            latest = save_checkpoint(
                directory / "checkpoints",
                model,
                tokenizer,
                optimizer,
                scheduler,
                cursor,
                identity,
                device,
                directory.name,
            )
            retain_owned(
                directory / "checkpoints", config.keep_latest_checkpoints, latest, directory.name
            )
        synchronize(device)
        training_seconds = time.perf_counter() - started
        # Always reload the chosen epoch; the last in-memory model may be worse.
        from safetensors.torch import load_file

        selected = directory / cursor["best_checkpoint"]
        model.load_state_dict(load_file(selected / "model.safetensors", device="cpu"), strict=True)
        final_report(
            directory,
            config,
            model,
            tokenizer,
            data,
            train,
            dev,
            labels,
            weights,
            audit,
            device,
            selected,
            training_seconds,
            references,
        )
        record.update(
            status="complete",
            selected_checkpoint=str(selected.relative_to(directory)),
            selected_macro_f1=cursor["best_score"],
            optimizer_steps=cursor["global_step"],
            epochs_completed=cursor["epoch"],
            training_seconds=training_seconds,
        )
        record["artifacts"] = {
            path.name: file_hash(path)
            for path in directory.iterdir()
            if path.is_file() and path.name != "manifest.json"
        }
    except Exception as error:
        record.update(
            status="failed",
            failure=f"{type(error).__name__}: {error}",
            oom=is_oom(error),
        )
        raise
    finally:
        record["attempt_elapsed_seconds"] = time.perf_counter() - attempt_started
        write_json(directory / "manifest.json", record)
    print("Report:", directory / "report.html", flush=True)
    return directory


def final_report(
    directory: Path,
    config: TransformerConfig,
    model: torch.nn.Module,
    tokenizer: Any,
    data: pd.DataFrame,
    train: pd.DataFrame,
    dev: pd.DataFrame,
    labels: list[str],
    weights: torch.Tensor,
    audit: dict[str, Any],
    device: str,
    selected: Path,
    training_seconds: float,
    references: pd.DataFrame,
) -> None:
    predicted, probabilities, dev_loss, eval_seconds = predict_frame(
        model,
        tokenizer,
        dev,
        labels,
        config.max_length,
        config.evaluation_batch_size,
        device,
        weights,
    )
    scores, per_category, matrix = evaluate(dev, predicted, labels)
    predictions = (
        dev[
            [
                "post_id",
                "creator_id",
                "split",
                "data_provenance",
                "original_caption",
                "processed_caption",
                "token_count",
                "truncated",
                "category",
            ]
        ]
        .rename(columns={"category": "true_category"})
        .copy()
    )
    predictions["predicted_category"] = predicted
    predictions["correctness"] = predictions.true_category.eq(predictions.predicted_category)
    for index, label in enumerate(labels):
        predictions["probability__" + label] = probabilities[:, index]
    predictions.to_parquet(directory / "predictions.parquet", index=False)
    per_category.to_csv(directory / "per_category_metrics.csv", index=False)
    for field, name in [("data_provenance", "provenance"), ("truncated", "truncation")]:
        aggregate, categories = breakdowns(dev, predicted, labels, field)
        aggregate.to_csv(directory / f"{name}_metrics.csv", index=False)
        categories.to_csv(directory / f"{name}_per_category_metrics.csv", index=False)
    captions = (
        dev.sort_values(["truncated", "token_count", "post_id"], ascending=[False, False, True])
        .head(24)
        .original_caption.tolist()
    )
    manifest = {"labels": labels, "max_length": config.max_length}
    predict_captions(model, tokenizer, manifest, captions[:1], device, config.evaluation_batch_size)
    synchronize(device)
    started = time.perf_counter()
    predict_captions(model, tokenizer, manifest, captions, device, config.evaluation_batch_size)
    synchronize(device)
    raw_seconds = time.perf_counter() - started
    majority = (
        train.category.value_counts()
        .rename_axis("category")
        .reset_index(name="n")
        .sort_values(["n", "category"], ascending=[False, True])
        .iloc[0]
        .category
    )
    majority_metrics, _, _ = evaluate(dev, np.full(len(dev), majority), labels)
    metrics = {
        "selected": scores,
        "majority_baseline": majority_metrics,
        "development_loss": dev_loss,
        "nutrition": nutrition(dev, predicted, per_category),
        "runtime": {
            "training_seconds": training_seconds,
            "evaluation_with_loss_seconds": eval_seconds,
            "raw_caption_seconds": raw_seconds,
            "raw_caption_count": len(captions),
            "raw_batch_size": config.evaluation_batch_size,
            "device": device,
            "warmup": "one caption",
            "boundary": "loaded selected model; raw cleaning/tokenizer/model/softmax; excludes load, disk and report",
            "sample": "24 deterministic longest/truncated Development examples; deliberately extreme, not corpus-representative",
        },
        "comparison_caveat": "Method02 E5 versus Method03 XLM-R compares complete approaches, not an isolated freezing ablation",
    }
    write_json(directory / "metrics.json", metrics)
    write_json(directory / "data_audit.json", audit)
    limitations = [
        *audit["limitations"],
        "Synthetic-heavy data and unknown label provenance; record provenance is not label verification.",
        "Cross-split heuristic template overlap remains.",
        "Rare category supports and sequential Development selection limit results.",
        "No reviewed language-subgroup performance claim; softmax probabilities are uncalibrated.",
        "Fixed-23 and true-supported subset macro-F1 are named separately.",
        "Method02 uses E5; Method03 XLM-R is not a controlled frozen/trainable ablation.",
    ]
    write_report(
        directory,
        metrics,
        per_category,
        matrix,
        predictions,
        pd.DataFrame(),
        audit,
        config.model_dump(),
        limitations,
        30,
        model_type="full_xlm_roberta",
        score_type="probabilities",
    )
    additional = "<h2>Provenance metrics</h2>" + pd.read_csv(
        directory / "provenance_metrics.csv"
    ).to_html(index=False, escape=True)
    additional += "<h2>Truncated versus non-truncated</h2>" + pd.read_csv(
        directory / "truncation_metrics.csv"
    ).to_html(index=False, escape=True)
    if (directory / "training_history.csv").exists():
        additional += "<h2>Epoch history (Train metrics are diagnostic)</h2>" + pd.read_csv(
            directory / "training_history.csv"
        ).to_html(index=False, escape=True)
    additional += (
        "<p>"
        + html.escape(
            "Subset fixed-23 macro-F1 and true-supported-category macro-F1 have different denominators and are named separately. Represented categories and supports are explicit. Softmax probabilities are not calibrated."
        )
        + "</p>"
    )
    page = directory / "report.html"
    page.write_text(page.read_text().replace("</html>", additional + "</html>"))
    save_bundle(directory, selected, config, labels)
    row = {
        "approach": METHOD,
        **scores,
        "nutrition_f1": metrics["nutrition"]["f1"],
        **{
            "nutrition_" + key: metrics["nutrition"][key]
            for key in ["precision", "recall", "false_positives", "false_negatives"]
        },
        "errors": int((~predictions.correctness).sum()),
        "model_id": config.model_id,
        "model_revision": config.revision,
        "training_seconds": training_seconds,
        "raw_inference_seconds": raw_seconds,
        "raw_inference_captions": len(captions),
        "model_bytes": sum(p.stat().st_size for p in selected.glob("*.safetensors")),
        "raw_inference_scope": f"loaded XLM-R; {len(captions)} extreme-length captions; {device}; batch={config.evaluation_batch_size}",
    }
    provenance_rows = pd.read_csv(directory / "provenance_metrics.csv").set_index("group")
    for origin, prefix in [("PUBLIC_OBSERVABLE", "public_observable"), ("SYNTHETIC", "synthetic")]:
        row[prefix + "_accuracy"] = (
            float(provenance_rows.loc[origin, "accuracy"])
            if origin in provenance_rows.index
            else None
        )
        row[prefix + "_posts"] = (
            int(provenance_rows.loc[origin, "posts"]) if origin in provenance_rows.index else 0
        )
    earlier_categories = archived_category_metrics(config, labels)
    pd.concat(
        [earlier_categories, per_category.assign(approach=METHOD, model="full_xlm_roberta")],
        ignore_index=True,
    ).to_csv(directory / "per_category_comparison.csv", index=False)
    pd.concat([references, pd.DataFrame([row])], ignore_index=True).to_csv(
        directory / "method_comparison.csv", index=False
    )
    table = pd.read_csv(directory / "method_comparison.csv").to_html(index=False, escape=True)
    (directory / "comparison.html").write_text(
        '<!doctype html><meta charset="utf-8"><h1>Development comparison</h1><p>Dataset/split/taxonomy verified. Earlier methods not rerun. Devices, samples and timing boundaries differ; no equivalent-speed claim. E5 versus XLM-R compares complete approaches.</p>'
        + table
    )
    (directory / "summary.md").write_text(
        f"# {METHOD}\n\nSelected Development macro-F1: {scores['macro_f1']:.6f}; accuracy: {scores['accuracy']:.6f}.\n\n"
        + "\n".join("- " + text for text in limitations)
        + "\n"
    )
