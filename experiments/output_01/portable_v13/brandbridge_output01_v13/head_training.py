"""Explicit user-run head fitting, atomic checkpoints and verified incremental saves."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import random
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import joblib
import numpy as np
import torch

from .annotation_policy import LIMITATIONS, POLICY
from .embedding_cache import atomic_json, canonical, publish
from .head_baselines import baseline_probabilities, fit_baselines
from .head_data import load_training_data
from .head_hierarchy import constrain
from .head_metrics import evaluate, tune_thresholds
from .head_mlp import (
    MultiTaskMLP,
    masked_loss,
    mlp_logits,
    tensor_batch,
    training_weights,
)
from .reader import digest
from .schema import HEADS

DEFAULT = {
    "seed": 42,
    "selection_population": "all_eligible_reference",
    "annotation_policy": POLICY,
    "device": "cpu",
    "lr": {"C": 1.0, "max_iter": 2000, "tol": 1e-4},
    "mlp": {
        "learning_rate": 1e-3,
        "weight_decay": 1e-4,
        "batch_size": 256,
        "max_epochs": 40,
        "patience": 5,
    },
}


def signature(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def validate_config(config):
    if config["seed"] != 42 or config["selection_population"] not in (
        "all_eligible_reference",
        "public_observable_reference",
        "non_human_reference",
        "human_reviewed",
        "cleaner_proxy",
    ):
        raise ValueError("explicit seed42 and metric population required")
    if config.get("annotation_policy") != POLICY or config[
        "selection_population"
    ] not in ("all_eligible_reference", "public_observable_reference"):
        raise ValueError(
            "v1.1 policy and all-eligible primary validation population required"
        )
    from .ablation import validate_variant_config

    validate_variant_config(config)
    mlp = config["mlp"]
    lr = config["lr"]
    if not (
        1 <= mlp["max_epochs"] <= 40
        and 1 <= mlp["patience"] <= 5
        and 1 <= mlp["batch_size"] <= 4096
        and 1e-6 <= mlp["learning_rate"] <= 0.1
        and 0 <= mlp["weight_decay"] <= 1
    ):
        raise ValueError("MLP config exceeds declared experiment bounds")
    if not (
        0.001 <= lr["C"] <= 1000 and 1 <= lr["max_iter"] <= 10000 and lr["tol"] > 0
    ):
        raise ValueError("LR config exceeds declared bounds")
    if config["device"] not in ("cpu", "cuda") or (
        config["device"] == "cuda" and not torch.cuda.is_available()
    ):
        raise ValueError("choose available explicit cpu/cuda; no automatic fallback")


def serialized(path, value, kind):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".partial_" + uuid.uuid4().hex)
    with temporary.open("wb") as f:
        if kind == "torch":
            torch.save(value, f)
        else:
            joblib.dump(value, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temporary, path)


class RunStore:
    """Generation manifests commit a snapshot only AFTER every remote readback."""

    def __init__(self, local, remote, binding, *, resume=False):
        self.local = Path(local)
        self.remote = Path(remote)
        self.binding = binding
        self.local.mkdir(parents=True, exist_ok=True)
        if self.remote.exists() and any(self.remote.iterdir()) and not resume:
            raise ValueError("run exists: explicit resume is required")
        self.remote.mkdir(parents=True, exist_ok=True)
        pointer = self.remote / "latest.json"
        self.generation = 0
        if resume:
            if not pointer.exists():
                raise ValueError(
                    "resume requires a committed generation; incomplete files do not count"
                )
            index = json.loads(pointer.read_text())
            commit = self.remote / index["manifest"]
            if digest(commit) != index["sha256"]:
                raise ValueError("generation manifest checksum mismatch")
            meta = json.loads(commit.read_text())
            if meta["binding"] != binding:
                raise ValueError("resume config/data/code/environment mismatch")
            for name, info in meta["files"].items():
                src = (self.remote / name).resolve()
                if (
                    not src.is_relative_to(self.remote.resolve())
                    or digest(src) != info["sha256"]
                ):
                    raise ValueError("checkpoint artifact corruption")
                destination = self.local / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                publish(src, destination)
                publish(src, self.local / Path(name).name)
            self.files = {name: info for name, info in meta["files"].items()}
            self.generation = meta["generation"]
            self.status = meta["status"]
        else:
            self.files = {}
            self.status = {}

    def commit(self, files, status):
        previous = [
            int(p.name)
            for p in (self.remote / "generations").glob("*")
            if p.is_dir() and p.name.isdigit()
        ]
        self.generation = max([self.generation, *previous]) + 1
        infos = {}
        # Immutable generations protect the prior valid checkpoint if copy is interrupted.
        for name in dict.fromkeys(
            [
                *files,
                *[
                    n
                    for n in ("run_binding.json", "taxonomy.json")
                    if (self.local / n).is_file()
                ],
            ]
        ):
            destination = f"generations/{self.generation:06d}/" + name
            publish(self.local / name, self.local / destination)
            infos[destination] = publish(
                self.local / destination, self.remote / destination
            )
        meta = {
            "generation": self.generation,
            "binding": self.binding,
            "status": status,
            "files": infos,
        }
        rel = f"generations/{self.generation:06d}/manifest.json"
        atomic_json(self.local / rel, meta)
        publish(self.local / rel, self.remote / rel)
        atomic_json(
            self.local / "latest.json",
            {"manifest": rel, "sha256": digest(self.remote / rel)},
        )
        publish(self.local / "latest.json", self.remote / "latest.json")
        self.files = infos
        self.status = status
        return meta

    def restored(self, name):
        matches = [key for key in self.files if key.endswith("/" + name)]
        if len(matches) != 1:
            raise ValueError("committed checkpoint lacks requested artifact")
        return self.local / matches[0]


def build_binding(config, kind, references, labels):
    shared = Path(__file__).parent
    source_files = sorted(shared.glob("*.py"))
    sources = {p.name: digest(p) for p in source_files}
    return {
        "annotation_policy": POLICY,
        "runtime": {
            "python": sys.version,
            "platform": platform.platform(),
            "device": config["device"],
            "gpu": torch.cuda.get_device_name(0)
            if config["device"] == "cuda"
            else None,
            "cuda_runtime": torch.version.cuda,
        },
        "reference_limitations": LIMITATIONS,
        "config": config,
        "kind": kind,
        "references": references,
        "labels": labels,
        "code_sha256": sources,
        "source_provenance": config.get(
            "release_provenance",
            {
                "git_revision": "unavailable_for_unconfigured_direct_call",
                "git_dirty": "unknown",
            },
        ),
        "versions": {
            p: importlib.metadata.version(p)
            for p in (
                "numpy",
                "torch",
                "scikit-learn",
                "joblib",
                "scipy",
                "pyarrow",
                "regex",
                "PyYAML",
                "threadpoolctl",
            )
        },
    }


def available(status):
    return {h: status[h]["available"] for h in HEADS}


def validation_metrics(raw, data, status, *, logits, config):
    probs = constrain(
        raw, data["labels"], data["parents"], available(status), logits=logits
    )
    fixed = evaluate(
        probs,
        data,
        available(status),
        selection_population=config["selection_population"],
    )
    return probs, fixed


def finalize(
    local,
    raw,
    validation,
    status,
    config,
    *,
    logits,
    checkpoint_score,
    selected_epoch=None,
):
    probs, fixed = validation_metrics(
        raw, validation, status, logits=logits, config=config
    )
    thresholds, details = tune_thresholds(
        probs, validation, available(status), config["selection_population"]
    )
    from .ablation import suppression_metadata

    suppression = suppression_metadata(validation, config)
    if config.get("suppress_rare_tags", False):
        thresholds["_suppressed_subject_tag_ids"] = [
            r["tag_id"] for r in suppression if r["suppressed"]
        ]
    post = evaluate(
        probs, validation, available(status), thresholds, config["selection_population"]
    )
    oracle = constrain(
        raw,
        validation["labels"],
        validation["parents"],
        available(status),
        logits=logits,
        oracle_parent=validation["y"]["category"],
    )
    secondary = evaluate(
        oracle,
        validation,
        available(status),
        thresholds,
        config["selection_population"],
    )
    secondary["parent_policy"] = "oracle true-parent SECONDARY ONLY"
    selection = {
        "selected_epoch": selected_epoch,
        "suppression": suppression,
        "reporting_primary_population": "public_observable_reference",
        "checkpoint_selection_metric": config.get("checkpoint_selection", "fixed0.5"),
        "checkpoint_post_threshold_public_score": checkpoint_score
        if config.get("checkpoint_selection") == "post_threshold_public"
        else None,
        "checkpoint_fixed_0_5_score": None
        if config.get("checkpoint_selection") == "post_threshold_public"
        else checkpoint_score,
        "selected_checkpoint_fixed_0_5_recomputed": fixed["primary"]["combined_score"],
        "post_threshold_score": post["primary"]["combined_score"],
        "selection_population": config["selection_population"],
        "threshold_tuning": "Validation only, per-label grid0.05..0.95, highest tie, fallback0.5 below20 eligible positives, then styles cap2",
        "primary_parent_policy": "predicted",
        "metrics": post,
        "oracle_parent_secondary": secondary,
        "thresholds": thresholds,
        "threshold_details": details,
        "status": status,
        "accuracy_claim": "Provisional validation reference; not human gold unless selected population is evidenced human_reviewed",
        "test_evaluated": False,
        "annotation_policy": POLICY,
        "reference_limitations": LIMITATIONS,
    }
    from .comparison import save_validation_predictions, tag_scope_metrics

    selection["tag_scope_metrics"] = tag_scope_metrics(probs, validation, thresholds)
    selection["public_observable_metrics"] = evaluate(
        probs, validation, available(status), thresholds, "public_observable_reference"
    )
    selection["all_validation_metrics"] = evaluate(
        probs, validation, available(status), thresholds, "all_eligible_reference"
    )
    save_validation_predictions(local, probs, validation, thresholds)
    atomic_json(local / "selection.json", selection)
    atomic_json(local / "thresholds.json", thresholds)
    return selection


def run_lr(train, validation, config, store, *, resume=False):
    prior = joblib.load(store.restored("lr_checkpoint.joblib")) if resume else None
    progress_count = 0

    def progress(bundle):
        nonlocal progress_count
        progress_count += 1
        serialized(store.local / "lr_checkpoint.joblib", bundle, "joblib")
        store.commit(
            ["lr_checkpoint.joblib"],
            {
                "stage": "lr_fitting",
                "completed_estimator_slots": sum(
                    len(v) if isinstance(v, (list, dict)) else 1
                    for v in bundle["estimators"].values()
                ),
            },
        )

        print(
            json.dumps(
                {
                    "kind": "lr",
                    "checkpoint_generation": store.generation,
                    "completed_estimator_slots": sum(
                        len(v) if isinstance(v, (list, dict)) else 1
                        for v in bundle["estimators"].values()
                    ),
                }
            )
        )

    bundle = fit_baselines(train, config["lr"], progress=progress, existing=prior)
    raw = baseline_probabilities(bundle, validation["x"])
    _, fixed = validation_metrics(
        raw, validation, bundle["status"], logits=False, config=config
    )
    selection = finalize(
        store.local,
        raw,
        validation,
        bundle["status"],
        config,
        logits=False,
        checkpoint_score=fixed["primary"]["combined_score"],
    )
    bundle.update(thresholds=selection["thresholds"], parents=train["parents"])
    serialized(store.local / "lr_bundle.joblib", bundle, "joblib")
    atomic_json(store.local / "convergence_warnings.json", bundle["warnings"])
    store.commit(
        [
            "lr_checkpoint.joblib",
            "lr_bundle.joblib",
            "selection.json",
            "thresholds.json",
            "validation_predictions.parquet",
            "convergence_warnings.json",
        ],
        {
            "stage": "complete",
            "kind": "lr",
            "selection_complete": selection["post_threshold_score"] is not None,
        },
    )
    return selection


def rng_state():
    return {
        "python": random.getstate(),
        "numpy": np.random.get_state(),
        "torch": torch.get_rng_state(),
        "cuda": torch.cuda.get_rng_state_all() if torch.cuda.is_available() else [],
    }


def restore_rng(state):
    random.setstate(state["python"])
    np.random.set_state(state["numpy"])
    torch.set_rng_state(state["torch"])
    if state["cuda"]:
        torch.cuda.set_rng_state_all(state["cuda"])


def run_mlp(train, validation, config, store, *, resume=False, stop_after_epoch=None):
    seed = config["seed"]
    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False
    torch.set_float32_matmul_precision("highest")
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if config["device"] == "cuda":
        torch.cuda.manual_seed_all(seed)
    device = config["device"]
    model = MultiTaskMLP({h: len(train["labels"][h]) for h in HEADS}).to(device).float()
    if any(
        not name.startswith(("trunk.", "heads."))
        for name, _ in model.named_parameters()
    ):
        raise ValueError("only head/trunk parameters may be trained")
    optimizer = torch.optim.AdamW(
        model.parameters(),
        lr=config["mlp"]["learning_rate"],
        weight_decay=config["mlp"]["weight_decay"],
    )
    w, status = training_weights(train, config)
    weights = {h: torch.as_tensor(value, device=device) for h, value in w.items()}
    parent = torch.as_tensor(train["parents"]["subcategory"], device=device)
    epoch_start = 0
    best_score = None
    best_state = None
    best_epoch = None
    bad = 0
    history = []
    if resume:
        state = torch.load(
            store.restored("mlp_checkpoint.pt"), map_location="cpu", weights_only=False
        )
        model.load_state_dict(state["model"])
        optimizer.load_state_dict(state["optimizer"])
        restore_rng(state["rng"])
        epoch_start = state["epoch"] + 1
        best_score = state["best_score"]
        best_state = state["best_state"]
        best_epoch = state["best_epoch"]
        bad = state["bad_epochs"]
        history = state["history"]
    atomic_json(
        store.local / "train_support_weights.json",
        {
            "status": status,
            "weights": {h: v.tolist() for h, v in w.items()},
            "source": "TRAIN only",
            "loss_coefficients": {
                "category": 1,
                "subcategory": 1,
                "subject_tags": 0.5,
                "editorial_format": 0.5,
                "intent": config["intent_loss_weight"],
            },
        },
    )
    for epoch in range(epoch_start, config["mlp"]["max_epochs"]):
        if bad >= config["mlp"]["patience"]:
            break
        model.train()
        order = np.random.permutation(len(train["x"]))
        counts = {h: 0 for h in HEADS}
        sums = {h: 0.0 for h in HEADS}
        masses = {h: 0.0 for h in HEADS}
        skipped = 0
        stepped = 0
        for start in range(0, len(order), config["mlp"]["batch_size"]):
            indices = order[start : start + config["mlp"]["batch_size"]]
            batch = tensor_batch(train, indices, device)
            optimizer.zero_grad(set_to_none=True)
            logits = model(batch["x"])
            loss, n, terms = masked_loss(
                logits,
                batch,
                weights,
                parent,
                coefficients={
                    "category": 1,
                    "subcategory": 1,
                    "subject_tags": 0.5,
                    "editorial_format": 0.5,
                    "intent": config["intent_loss_weight"],
                },
            )
            if not sum(n.values()):
                skipped += 1
                continue
            loss.backward()
            optimizer.step()
            stepped += 1
            for h in HEADS:
                counts[h] += n[h]
                mass = (
                    float(
                        batch["cell_weights"][h]
                        .masked_select(batch["mask"][h] & batch["eligible"][h][:, None])
                        .sum()
                        .item()
                    )
                    if h in ("subject_tags", "editorial_format")
                    else n[h]
                )
                masses[h] += mass
                sums[h] += float(terms[h].detach().cpu()) * mass
        raw = mlp_logits(model, validation["x"], device)
        val_probs, metrics = validation_metrics(
            raw, validation, status, logits=True, config=config
        )
        if config.get("checkpoint_selection") == "post_threshold_public":
            epoch_thresholds, _ = tune_thresholds(
                val_probs, validation, available(status), "public_observable_reference"
            )
            metrics = evaluate(
                val_probs,
                validation,
                available(status),
                epoch_thresholds,
                "public_observable_reference",
            )
        score = metrics["primary"]["combined_score"]
        if score is not None and (best_score is None or score > best_score):
            best_score = score
            best_epoch = epoch
            best_state = {
                k: v.detach().cpu().clone() for k, v in model.state_dict().items()
            }
            bad = 0
        else:
            bad += 1
        from .intent_diagnostics import summarize_intent

        intent_diagnostic = summarize_intent(val_probs["intent"], validation)
        record = {
            "epoch": epoch,
            "intent_validation": intent_diagnostic,
            "selection_population": config["selection_population"],
            "checkpoint_score": score,
            "checkpoint_selection_metric": config.get(
                "checkpoint_selection", "fixed0.5"
            ),
            "post_threshold_public_head_scores": metrics["primary"]
            if config.get("checkpoint_selection") == "post_threshold_public"
            else None,
            "observed_counts": counts,
            "observed_weight_mass": masses,
            "head_mean_losses": {
                h: sums[h] / masses[h] if masses[h] else None for h in HEADS
            },
            "optimizer_steps": stepped,
            "skipped_unsupervised_batches": skipped,
        }
        history.append(record)
        state = {
            "model": {
                k: v.detach().cpu().clone() for k, v in model.state_dict().items()
            },
            "optimizer": optimizer.state_dict(),
            "epoch": epoch,
            "rng": rng_state(),
            "best_score": best_score,
            "best_epoch": best_epoch,
            "best_state": best_state,
            "bad_epochs": bad,
            "history": history,
        }
        serialized(store.local / "mlp_checkpoint.pt", state, "torch")
        atomic_json(store.local / "history.json", history)
        store.commit(
            ["mlp_checkpoint.pt", "history.json", "train_support_weights.json"],
            {"stage": "mlp_epochs", "epoch": epoch, "checkpoint_score": score},
        )
        print(json.dumps(record))
        if stop_after_epoch is not None and epoch >= stop_after_epoch:
            return {"state": "fixture_paused_after_epoch", "epoch": epoch}
        if score is None:
            break
    if best_state is None:
        atomic_json(
            store.local / "selection.json",
            {
                "selection_complete": False,
                "combined_score": None,
                "reason": "a primary validation head/population is unavailable; no fallback score or fake best checkpoint",
                "status": status,
                "test_evaluated": False,
            },
        )
        store.commit(
            [
                "mlp_checkpoint.pt",
                "history.json",
                "train_support_weights.json",
                "selection.json",
            ],
            {"stage": "selection_unavailable"},
        )
        return json.loads((store.local / "selection.json").read_text())
    model.load_state_dict(best_state)
    raw = mlp_logits(model, validation["x"], device)
    selection = finalize(
        store.local,
        raw,
        validation,
        status,
        config,
        logits=True,
        checkpoint_score=best_score,
        selected_epoch=best_epoch,
    )
    serialized(
        store.local / "mlp_bundle.pt",
        {
            "state_dict": best_state,
            "labels": train["labels"],
            "parents": {h: v.tolist() for h, v in train["parents"].items()},
            "status": status,
            "thresholds": selection["thresholds"],
            "suppression": selection["suppression"],
            "ablation_config": config.get("ablation_variant"),
            "architecture": "384→512/LayerNorm/GELU/Dropout0.2; five heads",
        },
        "torch",
    )
    store.commit(
        [
            "mlp_checkpoint.pt",
            "mlp_bundle.pt",
            "validation_predictions.parquet",
            "history.json",
            "train_support_weights.json",
            "selection.json",
            "thresholds.json",
        ],
        {"stage": "complete", "kind": "mlp", "selected_epoch": best_epoch},
    )
    return selection


def run_heads(
    kind,
    package,
    train_cache,
    validation_cache,
    local_root,
    save_root,
    config=None,
    *,
    execute=False,
    resume_run_id=None,
    new_run_id=None,
    fixture_smoke=False,
):
    if not execute:
        raise ValueError(
            "explicit full-run execution switch is required; local implementation defaults to no fitting"
        )
    if kind != "mlp":
        raise ValueError("predeclared v1.2 ablations are MLP-only")
    if resume_run_id and new_run_id:
        raise ValueError("choose new run ID or resume, not both")
    config = config or DEFAULT
    validate_config(config)
    train, validation, taxonomy, references = load_training_data(
        package, train_cache, validation_cache
    )
    from .ablation import prepare_variant_train

    train = prepare_variant_train(train, config)
    references["training_subset"] = train["training_subset_identity"]
    references["experiment_variant"] = config.get("ablation_variant")
    if fixture_smoke and (len(train["x"]) > 64 or len(validation["x"]) > 64):
        raise ValueError("fixture smoke refuses real/full dataset")
    if save_root is None or local_root is None:
        raise ValueError("explicit local staging and save roots required")
    for destination in (Path(local_root).resolve(), Path(save_root).resolve()):
        if any(
            destination.is_relative_to(Path(src).resolve())
            for src in (package, train_cache, validation_cache)
        ):
            raise ValueError("training outputs must not mutate sources/cache")
    run_id = (
        resume_run_id
        or new_run_id
        or kind
        + "_v12_"
        + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        + "_"
        + uuid.uuid4().hex[:8]
    )
    if Path(run_id).name != run_id:
        raise ValueError("run ID must be a basename")
    binding = build_binding(config, kind, references, train["labels"])
    store = RunStore(
        Path(local_root) / run_id,
        Path(save_root) / run_id,
        binding,
        resume=resume_run_id is not None,
    )
    atomic_json(store.local / "run_binding.json", binding)
    atomic_json(store.local / "taxonomy.json", taxonomy)
    if resume_run_id and store.status.get("stage") == "complete":
        selected = json.loads(store.restored("selection.json").read_text())
        return {
            "run_id": run_id,
            "save_directory": str(store.remote),
            "resumed_complete": True,
            "checkpoint_score": selected.get("checkpoint_fixed_0_5_score"),
            "post_threshold_score": selected.get("post_threshold_score"),
            "test_evaluated": False,
        }
    result = (
        run_lr(train, validation, config, store, resume=resume_run_id is not None)
        if kind == "lr"
        else run_mlp(train, validation, config, store, resume=resume_run_id is not None)
    )
    return {
        "run_id": run_id,
        "selection_population": config["selection_population"],
        "save_directory": str(store.remote),
        "local_directory": str(store.local),
        "checkpoint_score": result.get("checkpoint_fixed_0_5_score"),
        "post_threshold_score": result.get("post_threshold_score"),
        "selection_complete": result.get("post_threshold_score") is not None,
        "test_evaluated": False,
    }
