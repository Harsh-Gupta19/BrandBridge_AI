"""Method 03 actions behind the established CLI; full execution is always explicit."""

from __future__ import annotations

import gc
import itertools
import json
import math
import shutil
import time
from argparse import Namespace
from pathlib import Path
from typing import Any

import pandas as pd

from app.ml.training.category_classification.config import file_hash, local_path, write_json
from app.ml.training.category_classification.data_contract import verified_captions

from .benchmark import smoke
from .checkpoint import training_identity
from .config import METHOD, TransformerConfig, load_config
from .data import token_audit
from .evaluation import archive_references
from .inference import load_bundle, predict_captions
from .runtime import build_model, configure, environment, is_oom, snapshot, tokenizer
from .training import final_report, new_run, run


def candidates(config: TransformerConfig) -> list[dict[str, Any]]:
    result = [
        {"learning_rate": rate, "class_weight": weight}
        for rate, weight in itertools.product(
            config.search_learning_rates, config.search_class_weights
        )
    ]
    if (
        not result
        or len(result) > config.max_candidates
        or len({(r["learning_rate"], r["class_weight"]) for r in result}) != len(result)
        or any(r["learning_rate"] <= 0 for r in result)
    ):
        raise ValueError("Declare one to four unique positive-learning-rate candidates")
    return result


def plan(
    config: TransformerConfig, data: pd.DataFrame, device: str, benchmark: Path | None = None
) -> dict[str, Any]:
    posts = int(data.split.eq("Train").sum())
    steps = math.ceil(posts / config.effective_batch_size) * config.max_epochs
    estimate = None
    if benchmark:
        measured = json.loads(benchmark.read_text())
        if measured.get("device") != device:
            raise ValueError("Benchmark device differs from the proposed run")
        if measured.get("status") == "failed":
            estimate = {
                "status": "failed_feasibility",
                "baseline_runtime_seconds": None,
                "failure": measured.get("failure"),
                "stage": measured.get("stage"),
                "forward_seconds": measured.get("forward_seconds"),
                "backward_seconds": measured.get("backward_seconds"),
                "optimizer_steps_completed": measured.get("steps_completed", 0),
                "note": "Partial cold-step measurements do not establish a viable full baseline runtime. Rebenchmark on suitable resources.",
            }
        elif measured.get("status") in {"complete", "partial_checkpoint_validation"}:
            estimate = measured["estimates"]
        else:
            raise ValueError("Benchmark has no completed measurement or diagnosed failure")
    parameters_estimate = 278_000_000
    return {
        "method_id": METHOD,
        "action": "dry_run_only",
        "full_training_launched": False,
        "candidates": candidates(config),
        "candidate_count": len(candidates(config)),
        "max_epochs_per_candidate": config.max_epochs,
        "maximum_optimizer_steps_per_candidate": steps,
        "maximum_optimizer_steps_search": steps * len(candidates(config)),
        "device": device,
        "microbatch_size": config.microbatch_size,
        "accumulation_steps": config.effective_batch_size // config.microbatch_size,
        "effective_batch_size": config.effective_batch_size,
        "max_length": config.max_length,
        "gradient_checkpointing": config.gradient_checkpointing,
        "primary_metric": "Development fixed-23 macro-F1",
        "tie_breaker": "earlier epoch, then earlier declared candidate",
        "baseline_reuse": "only a completed baseline with identical training identity, environment/source and data",
        "disk_free_bytes": shutil.disk_usage(local_path(config.output_root)).free,
        "approximate_peak_free_disk_per_run_bytes": parameters_estimate
        * 4
        * (config.max_epochs + 3 * (config.keep_latest_checkpoints + 1))
        + 512 * 1024**2,
        "approximate_peak_free_disk_search_bytes": parameters_estimate
        * 4
        * (
            (config.max_epochs + 3 * (config.keep_latest_checkpoints + 1))
            + (len(candidates(config)) - 1)
            * (config.max_epochs + 3 * config.keep_latest_checkpoints)
        )
        + 512 * 1024**2,
        "disk_estimate_note": "approximately 278M parameters; pretrained download additional if absent; selected improving epochs <=3 plus retained/latest atomic checkpoint overlap; search retains every run",
        "runtime_estimate": estimate
        or "Unmeasured: run a completed disposable smoke first; no timing promise",
        "partial_tail_policy": "actual remaining captions; common sum-of-class-weights denominator; one final optimizer step",
    }


def reusable_baseline(config: TransformerConfig, labels: list[str], device: str) -> Path | None:
    identity = training_identity(config, labels, environment(device))
    for path in sorted(
        local_path(config.output_root).glob(f"*_{METHOD}_baseline_*/manifest.json"), reverse=True
    ):
        record = json.loads(path.read_text())
        if record.get("status") == "complete" and record.get("training_identity") == identity:
            for name, checksum in record["artifacts"].items():
                if file_hash(path.parent / name) != checksum:
                    raise ValueError("Completed baseline evidence changed")
            bundle = json.loads((path.parent / "inference_bundle_manifest.json").read_text())
            for name, checksum in bundle["files"].items():
                selected_file = (path.parent / bundle["checkpoint"] / name).resolve()
                if (
                    not selected_file.is_relative_to(path.parent.resolve())
                    or file_hash(selected_file) != checksum
                ):
                    raise ValueError("Completed baseline selected weights/tokenizer changed")
            return path.parent
    return None


def require_training_disk(config: TransformerConfig) -> None:
    required = (
        278_000_000 * 4 * (config.max_epochs + 3 * (config.keep_latest_checkpoints + 1))
        + 512 * 1024**2
    )
    target = local_path(config.output_root)
    while not target.exists():
        target = target.parent
    if shutil.disk_usage(target).free < required:
        raise OSError(
            f"Full training needs approximately {required} free bytes for atomic checkpoint retention. Free storage before starting; preserved Method01/02 artifacts must not be deleted automatically."
        )


def dispatch(args: Namespace) -> int:
    config = load_config(args.config)
    if args.device:
        config.device = args.device
    if args.action in {"baseline", "train", "resume"} and not args.allow_full_training:
        raise ValueError(
            "Full training is not automatic. Review plan/smoke, then explicitly pass --allow-full-training"
        )
    if args.action == "download":
        directory = new_run(config, "download")
        started = time.perf_counter()
        path = snapshot(config, download=True)
        write_json(
            directory / "manifest.json",
            {
                "status": "complete",
                "model_id": config.model_id,
                "revision": config.revision,
                "snapshot": str(path),
                "download_resolution_seconds": time.perf_counter() - started,
                "caption_upload": False,
            },
        )
        print(directory / "manifest.json")
        return 0
    device = configure(config)
    if args.action == "predict":
        if args.bundle is None:
            raise ValueError("predict needs --bundle inference_bundle_manifest.json")
        captions = list(args.caption)
        if args.caption_file:
            values = json.loads(args.caption_file.read_text())
            if not isinstance(values, list):
                raise ValueError("Caption file must be a JSON list")
            captions.extend(values)
        model, tok, manifest, actual = load_bundle(args.bundle, args.device or config.device)
        print(
            json.dumps(
                predict_captions(
                    model, tok, manifest, captions, actual, config.evaluation_batch_size
                ),
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    data, metadata, audit = verified_captions(
        local_path(config.dataset_dir), config.expected_dataset_hash, config.expected_split_hash
    )
    references = archive_references(config, audit["category_vocabulary"])
    if args.action in {"inspect", "plan"} or (
        args.action == "tune" and not args.allow_full_training
    ):
        print(
            json.dumps(
                {
                    "dataset_hash": metadata["dataset_hash"],
                    "split_hash": metadata["split_hash"],
                    "hash_scope": "raw Parquet bytes",
                    "counts": audit["splits"],
                    "environment": environment(device),
                    "plan": plan(config, data, device, args.benchmark),
                    "previous_methods": references[
                        ["approach", "candidate", "macro_f1", "accuracy"]
                    ].to_dict("records"),
                },
                indent=2,
            )
        )
        return 0
    if args.action in {"report", "compare"}:
        if not args.run_dir:
            raise ValueError("Provide --run-dir for existing completed reports")
        manifest = json.loads((args.run_dir / "manifest.json").read_text())
        if manifest.get("method_id") != METHOD or manifest.get("status") != "complete":
            raise ValueError("Expected a completed Method 03 run")
        print(args.run_dir / ("report.html" if args.action == "report" else "comparison.html"))
        return 0
    if args.action in {"audit", "token-audit"}:
        directory = new_run(config, "token_audit")
        tok = tokenizer(config)
        frame, info = token_audit(data, tok, config.max_length)
        info.update(model_id=config.model_id, revision=config.revision)
        frame.to_parquet(directory / "token_metadata.parquet", index=False)
        write_json(directory / "token_audit.json", info)
        write_json(
            directory / "manifest.json",
            {
                "status": "complete",
                "method_id": METHOD,
                "dataset_hash": metadata["dataset_hash"],
                "split_hash": metadata["split_hash"],
            },
        )
        print(directory / "token_audit.json")
        return 0
    if args.action == "smoke":
        smoke(config, device)
        return 0
    if args.action == "evaluate":
        if not args.bundle:
            raise ValueError("evaluate needs a trusted --bundle; it does not resume training")
        model, tok, bundle, actual = load_bundle(args.bundle, device)
        for key, value in [
            ("dataset_hash", metadata["dataset_hash"]),
            ("split_hash", metadata["split_hash"]),
            ("max_length", config.max_length),
        ]:
            if bundle[key] != value:
                raise ValueError("Evaluation bundle/data/config mismatch")
        directory = new_run(config, "evaluation")
        token_metadata, info = token_audit(data, tok, config.max_length)
        token_metadata.to_parquet(directory / "token_metadata.parquet", index=False)
        write_json(directory / "token_audit.json", info)
        data = data.merge(
            token_metadata[["post_id", "token_count", "truncated"]],
            on="post_id",
            validate="one_to_one",
        )
        selected = directory / "selected" / "existing"
        selected.parent.mkdir()
        shutil.copytree(args.bundle.parent / bundle["checkpoint"], selected)
        from .loss import train_class_weights

        labels = bundle["labels"]
        train, dev = [
            data[data.split.eq(split)].reset_index(drop=True) for split in ["Train", "Development"]
        ]
        final_report(
            directory,
            config,
            model,
            tok,
            data,
            train,
            dev,
            labels,
            train_class_weights(data, labels, config.class_weight),
            audit,
            actual,
            selected,
            0.0,
            references,
        )
        write_json(
            directory / "manifest.json",
            {
                "method_id": METHOD,
                "status": "complete",
                "evaluation_only": True,
                "source_bundle": str(args.bundle),
                "environment": environment(actual),
            },
        )
        print(directory / "report.html")
        return 0
    if args.action in {"baseline", "train", "resume"}:
        require_training_disk(config)
        if args.action == "resume" and args.checkpoint is None:
            raise ValueError(
                "Exact resume needs --checkpoint; inference bundles do not restore optimiser state"
            )
        model, info = build_model(config, audit["category_vocabulary"], device)
        print(json.dumps(info, indent=2), flush=True)
        run(
            config,
            model,
            tokenizer(config),
            device,
            args.checkpoint if args.action == "resume" else None,
        )
        return 0
    if args.action == "tune":
        require_training_disk(config)
        directory = new_run(config, "search")
        attempts = []
        for index, settings in enumerate(candidates(config)):
            attempt_started = time.perf_counter()
            candidate = config.model_copy(update=settings)
            attempt = {"candidate_id": index, **settings, "status": "running"}
            attempts.append(attempt)
            write_json(directory / "attempts.json", attempts)
            try:
                reused = reusable_baseline(candidate, audit["category_vocabulary"], device)
                if reused:
                    result = reused
                    attempt["reused_baseline"] = str(reused)
                else:
                    configure(candidate)
                    model, _ = build_model(candidate, audit["category_vocabulary"], device)
                    result = run(candidate, model, tokenizer(candidate), device)
                    del model
                    gc.collect()
                metrics = json.loads((result / "metrics.json").read_text())
                attempt.update(
                    status="complete", run_dir=str(result), macro_f1=metrics["selected"]["macro_f1"]
                )
            except Exception as error:
                attempt.update(
                    status="failed",
                    failure=f"{type(error).__name__}: {error}",
                    oom=is_oom(error),
                )
            finally:
                attempt["elapsed_seconds"] = time.perf_counter() - attempt_started
            if attempt.get("oom"):
                for remaining, remaining_settings in enumerate(
                    candidates(config)[index + 1 :], start=index + 1
                ):
                    attempts.append(
                        {
                            "candidate_id": remaining,
                            **remaining_settings,
                            "status": "not_run",
                            "reason": "Search stopped after OOM; revalidate resources before another candidate",
                            "elapsed_seconds": 0.0,
                        }
                    )
            pd.DataFrame(attempts).to_csv(directory / "tuning_results.csv", index=False)
            write_json(directory / "attempts.json", attempts)
            if attempt.get("oom"):
                break
        completed = [row for row in attempts if row["status"] == "complete"]
        winner = max(completed, key=lambda row: row["macro_f1"]) if completed else None
        write_json(
            directory / "manifest.json",
            {
                "method_id": METHOD,
                "status": "complete"
                if len(completed) == len(attempts)
                else "partial"
                if completed
                else "failed",
                "winner": winner,
                "candidate_count": len(attempts),
                "completed_candidates": len(completed),
                "selection": "complete candidates only, fixed-23 macro-F1; first declared tie",
            },
        )
        print(directory / "tuning_results.csv")
        return 0
    raise ValueError("Method 03 cannot prepare new datasets, use E5 caches or regenerate splits")
