"""Validation-only predeclared A/B/C/D/S, public baseline and combined-candidate workflow."""

import argparse
import copy
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import torch

from .ablation import CHANGES, suppression_metadata, variant_config
from .annotation_policy import LIMITATIONS, POLICY
from .comparison import (
    probabilities_from_run,
    save_validation_predictions,
    tag_scope_metrics,
)
from .embedding_cache import atomic_json
from .head_data import load_training_data
from .head_metrics import evaluate
from .head_training import DEFAULT, RunStore, build_binding, run_heads, serialized
from .reader import digest
from .schema import HEADS
from .val_bootstrap import bootstrap, interval
from .val_io import committed_run, csv_file, seal, verified
from .val_metrics import compute_metrics

VARIANTS = ("I", "A", "B", "C", "D", "S")
PLAN = {
    "version": "output01_ablation_plan_v12_1",
    "annotation_policy": POLICY,
    "taxonomy_version": "v1.0",
    "model_family": "MLP",
    "features": "existing pinned 128-token frozen E5 caches",
    "variants": CHANGES,
    "reporting_primary": "public_observable_reference",
    "selection_A_D_S": "all_eligible_reference; unchanged fixed0.5 checkpoint score and post-fit threshold mean5-head score",
    "C_execution": "deployment-only transformation of frozen v1.1 MLP; original checkpoint and numeric thresholds retained; suppression does not remove evaluation cells",
    "D_formula": "sqrt(N/(K_present*n_class)), normalized so mean eligible TRAIN row weight is1; unsupported class weight0",
    "synthetic_ablation": "exclude only SYNTHETIC TRAIN rows; retain unknown provenance and disclose counts; validation unchanged",
    "combined_rule": "Each factor whose all-validation combined score strictly exceeds frozen v1.1 MLP is included; A and B may both qualify. No tolerance/seed/parameter search. Combined uses public-selection protocol and is retrained/evaluated as one model. If no factors qualify, retain public baseline without redundant training.",
    "public_baseline": "baseline factors unchanged; only checkpoint/threshold/selection population becomes public-observable",
    "candidate_choice": "public baseline versus combined public combined score; tie goes to simpler public baseline; historical roles unchanged",
    "suppression_reenable": "recompute support with a new frozen validation/model version; never mutate existing bundle from live counts",
    "deferred": [
        "intent abstention E",
        "256-token embeddings",
        "internal Test evaluation",
        "external unseen confirmation",
    ],
    "test_accessed": False,
}


def subset(data, keep):
    out = dict(data)
    out["rows"] = [r for r, k in zip(data["rows"], keep, strict=True) if k]
    out["x"] = data["x"][keep]
    for field in ("y", "mask", "eligible", "human", "cleaner", "weak", "cell_weights"):
        out[field] = {h: v[keep] for h, v in data[field].items()}
    return out


def describe_report(data, p, contract, role, root):
    root.mkdir(parents=True, exist_ok=False)
    public = np.array(
        [r["record_provenance"] == "PUBLIC_OBSERVABLE" for r in data["rows"]]
    )
    view = subset(data, public)
    pp = {h: v[public] for h, v in p.items()}
    metrics = compute_metrics(data, p, contract)
    public_metrics = compute_metrics(
        data, p, contract, population="public_observable_reference"
    )
    direct = compute_metrics(view, pp, contract)
    assert direct["selection_score"] == public_metrics["selection_score"]
    ci, rep = bootstrap(view, pp, contract, resamples=1000, seed=42)
    atomic_json(root / "metrics_all_validation.json", metrics)
    atomic_json(root / "metrics_public_observable.json", public_metrics)
    atomic_json(root / "bootstrap_public_observable.json", ci)
    np.savez_compressed(root / "bootstrap_public_replicates.npz", **rep)
    atomic_json(
        root / "tag_scopes_public.json",
        tag_scope_metrics(pp, view, contract["thresholds"]),
    )
    save_validation_predictions(root, p, data, contract["thresholds"])
    synthetic = np.array([r["record_provenance"] == "SYNTHETIC" for r in data["rows"]])
    atomic_json(
        root / "metrics_synthetic.json",
        compute_metrics(data, p, contract, row_filter=synthetic),
    )
    for h in HEADS:
        rows = public_metrics["heads"][h]["per_label"]
        if rows:
            csv_file(root / (h + "_public_labels.csv"), rows, list(rows[0]))
    seal(
        root,
        {
            "role": role,
            "policy": POLICY,
            "reporting_primary": "public_observable_reference",
            "test_accessed": False,
        },
    )
    return {
        "role": role,
        "public_score": public_metrics["selection_score"],
        "all_validation_score": metrics["selection_score"],
        "public_heads": {
            h: public_metrics["heads"][h]["metrics"]["primary"] for h in HEADS
        },
        "all_heads": {h: metrics["heads"][h]["metrics"]["primary"] for h in HEADS},
        "public_n_eval": {h: public_metrics["heads"][h]["n_eval"] for h in HEADS},
        "report_directory": str(root),
    }


def suppress_run(
    package, train_cache, val_cache, baseline, config, local_root, save_root, run_id
):
    train, val, tax, refs = load_training_data(package, train_cache, val_cache)
    p, contract, _, files, _binding = probabilities_from_run(
        baseline, val, "cpu", require_v11=True
    )
    sm = suppression_metadata(val, config)
    thresholds = copy.deepcopy(contract["thresholds"])
    thresholds["_suppressed_subject_tag_ids"] = [
        r["tag_id"] for r in sm if r["suppressed"]
    ]
    old = json.loads(files["selection.json"].read_text())
    metrics = evaluate(
        p, val, contract["available"], thresholds, "all_eligible_reference"
    )
    selection = {
        **old,
        "annotation_policy": POLICY,
        "ablation_variant": "C",
        "thresholds": thresholds,
        "suppression": sm,
        "source_baseline": str(baseline),
        "training_executed": False,
        "numeric_thresholds_retuned": False,
        "metrics": metrics,
        "post_threshold_score": metrics["primary"]["combined_score"],
        "public_observable_metrics": evaluate(
            p, val, contract["available"], thresholds, "public_observable_reference"
        ),
    }
    runpath = Path(save_root) / run_id
    if (runpath / "latest.json").is_file():
        meta, _arts = committed_run(runpath)
        if meta["binding"]["config"] != config:
            raise ValueError("C resume config mismatch")
        return runpath
    if runpath.exists() and any(runpath.iterdir()):
        raise ValueError("incomplete C run retained; choose explicit new ID")
    refs["source_baseline_pointer_sha256"] = digest(Path(baseline) / "latest.json")
    store = RunStore(
        Path(local_root) / run_id,
        runpath,
        build_binding(config, "mlp", refs, train["labels"]),
    )
    atomic_json(store.local / "run_binding.json", store.binding)
    atomic_json(store.local / "taxonomy.json", tax)
    atomic_json(store.local / "thresholds.json", thresholds)
    atomic_json(store.local / "selection.json", selection)
    bundle = torch.load(files["mlp_bundle.pt"], map_location="cpu", weights_only=False)
    bundle["thresholds"] = thresholds
    bundle["suppression"] = sm
    serialized(store.local / "mlp_bundle.pt", bundle, "torch")
    save_validation_predictions(store.local, p, val, thresholds)
    store.commit(
        [
            "selection.json",
            "thresholds.json",
            "mlp_bundle.pt",
            "validation_predictions.parquet",
        ],
        {
            "stage": "complete",
            "kind": "mlp",
            "selection_complete": True,
            "training_executed": False,
        },
    )
    return runpath


def save_state(path, state):
    atomic_json(path, state)


def execute(
    package,
    train_cache,
    val_cache,
    baseline,
    historical,
    local_root,
    save_root,
    *,
    device="cuda",
    execute_fitting=False,
    epoch_diagnostics=None,
    config=None,
):
    if not execute_fitting:
        raise ValueError(
            "explicit execution switch required; no automatic real training"
        )
    if epoch_diagnostics is None:
        raise ValueError("recover epoch diagnostics before fitting")
    verified(epoch_diagnostics)
    diagnostic = json.loads((Path(epoch_diagnostics) / "summary.json").read_text())
    if any(c["status"] != "complete" for c in diagnostic["coverage"].values()):
        raise ValueError(
            "per-epoch recovery incomplete; inspect missing epochs before training"
        )
    if diagnostic["runs"] != {
        "historical": digest(Path(historical) / "latest.json"),
        "v11": digest(Path(baseline) / "latest.json"),
    }:
        raise ValueError("epoch diagnostic model identity mismatch")
    package = Path(package)
    if diagnostic["package_manifest_sha256"] != digest(package / "manifest.json"):
        raise ValueError("epoch diagnostic dataset differs")
    save_root = Path(save_root).resolve()
    local_root = Path(local_root).resolve()
    for source in (package, train_cache, val_cache, baseline, historical):
        s = Path(source).resolve()
        if (
            save_root.is_relative_to(s)
            or s.is_relative_to(save_root)
            or local_root.is_relative_to(s)
            or s.is_relative_to(local_root)
        ):
            raise ValueError("workflow output overlaps a source")
    save_root.mkdir(parents=True, exist_ok=True)
    local_root.mkdir(parents=True, exist_ok=True)
    binding = {
        "plan": PLAN,
        "package_manifest_sha256": digest(package / "manifest.json"),
        "baseline_pointer_sha256": digest(Path(baseline) / "latest.json"),
        "historical_pointer_sha256": digest(Path(historical) / "latest.json"),
        "device": device,
        "code": {p.name: digest(p) for p in Path(__file__).parent.glob("*.py")},
    }
    path = save_root / "workflow_state.json"
    state = (
        json.loads(path.read_text())
        if path.is_file()
        else {"binding": binding, "planned_run_ids": {}, "runs": {}, "reports": {}}
    )
    if state["binding"] != binding:
        raise ValueError("workflow resume plan/data/code/device mismatch")
    atomic_json(save_root / "experiment_plan.json", PLAN)
    save_state(path, state)
    # Audit baseline hyperparameters before scheduling variants. Never fit them.
    _, arts = committed_run(baseline)
    basebinding = json.loads(arts["run_binding.json"].read_text())
    if basebinding.get("annotation_policy") != POLICY:
        raise ValueError("baseline must be completed v1.1 MLP")
    baseconfig = copy.deepcopy(config or DEFAULT)
    baseconfig["device"] = device
    if (
        basebinding["config"]["mlp"] != baseconfig["mlp"]
        or basebinding["config"]["seed"] != 42
    ):
        raise ValueError(
            "baseline optimization configuration differs from declared plan"
        )

    def report(role, run):
        if role in state["reports"]:
            verified(Path(state["reports"][role]["report_directory"]))
            return state["reports"][role]
        _, val, _, _ = load_training_data(package, train_cache, val_cache)
        p, c, _, _, _ = probabilities_from_run(
            run, val, "cpu", require_v11=role != "historical_benchmark"
        )
        result = describe_report(
            val,
            p,
            c,
            role,
            save_root
            / "reports"
            / (role + "_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")),
        )
        state["reports"][role] = result
        save_state(path, state)
        return result

    report("v11_baseline", baseline)
    report("historical_benchmark", historical)

    def fit(role, config):
        if role not in state["planned_run_ids"]:
            state["planned_run_ids"][role] = (
                "mlp_v12_" + role + "_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
            )
            save_state(path, state)
        rid = state["planned_run_ids"][role]
        run = save_root / "runs" / rid
        if role in state["runs"]:
            committed_run(run)
            return run
        if role == "C":
            suppress_run(
                package,
                train_cache,
                val_cache,
                baseline,
                config,
                local_root / "runs",
                save_root / "runs",
                rid,
            )
        else:
            resume = (run / "latest.json").is_file()
            run_heads(
                "mlp",
                package,
                train_cache,
                val_cache,
                local_root / "runs",
                save_root / "runs",
                config,
                execute=True,
                resume_run_id=rid if resume else None,
                new_run_id=None if resume else rid,
            )
        state["runs"][role] = str(run)
        save_state(path, state)
        return run

    for role in VARIANTS:
        cfg = variant_config(baseconfig, role)
        run = fit(role, cfg)
        report(role, run)
        print(
            json.dumps({"stage": role, "complete": True, "test_accessed": False}),
            flush=True,
        )
    public_cfg = variant_config(baseconfig, "PUBLIC_SELECTION")
    public_run = fit("PUBLIC_SELECTION", public_cfg)
    report("PUBLIC_SELECTION", public_run)
    baseline_score = state["reports"]["v11_baseline"]["all_validation_score"]
    if baseline_score is None:
        raise ValueError("baseline primary score unavailable")
    winning = []
    combined = variant_config(baseconfig, "PUBLIC_SELECTION")
    combined["ablation_variant"] = "COMBINED"
    for role in VARIANTS:
        score = state["reports"][role]["all_validation_score"]
        if score is not None and score > baseline_score:
            winning.append(role)
            combined.update(CHANGES[role])
    combined["selection_population"] = "public_observable_reference"
    atomic_json(
        save_root / "combined_plan.json",
        {
            "selection_basis": "strictly better all-validation combined score, as predeclared",
            "winning_factors": winning,
            "config": combined,
            "interactions_unproven_until_joint_run": True,
        },
    )
    if winning:
        combo_run = fit("COMBINED", combined)
        report("COMBINED", combo_run)
    contenders = ["PUBLIC_SELECTION"] + (["COMBINED"] if winning else [])
    if any(state["reports"][r]["public_score"] is None for r in contenders):
        raise ValueError("new public primary output unavailable")
    winner = max(
        contenders,
        key=lambda r: (state["reports"][r]["public_score"], r == "PUBLIC_SELECTION"),
    )
    chosen = Path(
        state.get(
            "selected_bundle",
            str(
                save_root
                / (
                    "selected_v12_bundle_"
                    + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
                )
            ),
        )
    )
    if not chosen.exists():
        chosen.mkdir()
        _, files = committed_run(state["runs"][winner])
        for name in (
            "mlp_bundle.pt",
            "thresholds.json",
            "selection.json",
            "run_binding.json",
            "taxonomy.json",
        ):
            shutil.copyfile(files[name], chosen / name)
        atomic_json(
            chosen / "selection_identity.json",
            {
                "candidate": winner,
                "public_score": state["reports"][winner]["public_score"],
                "predeclared_contenders": contenders,
                "historical_selection_unchanged": True,
                "annotation_policy": POLICY,
                "model_experiment_version": "v1.2",
                "test_evaluated": False,
            },
        )
        seal(
            chosen,
            {"annotation_policy": POLICY, "candidate": winner, "validation_only": True},
        )
    else:
        verified(chosen)
    state["selected_bundle"] = str(chosen)
    save_state(path, state)
    rows = [
        {
            "role": r,
            **{
                k: v
                for k, v in info.items()
                if k in ("public_score", "all_validation_score")
            },
        }
        for r, info in state["reports"].items()
    ]
    csv_file(
        save_root / "leaderboard.csv",
        rows,
        ["role", "public_score", "all_validation_score"],
    )
    # Paired public-component intervals share identical data/groups and draws.
    deltas = {}
    baseline_report = Path(state["reports"]["v11_baseline"]["report_directory"])
    baseci = json.loads(
        (baseline_report / "bootstrap_public_observable.json").read_text()
    )
    basevalues = np.load(
        baseline_report / "bootstrap_public_replicates.npz", allow_pickle=False
    )
    for role in state["reports"]:
        if role in ("v11_baseline", "historical_benchmark"):
            continue
        report_dir = Path(state["reports"][role]["report_directory"])
        ci = json.loads((report_dir / "bootstrap_public_observable.json").read_text())
        values = np.load(
            report_dir / "bootstrap_public_replicates.npz", allow_pickle=False
        )
        if ci["design"] != baseci["design"]:
            raise ValueError("paired bootstrap design differs")
        deltas[role] = {}
        for h in (*HEADS, "selection_score"):
            item = interval(values[h] - basevalues[h], baseci["coverage"].get(h))
            item["caveats"] = sorted(
                set(
                    item["caveats"]
                    + ci["intervals"][h]["caveats"]
                    + baseci["intervals"][h]["caveats"]
                )
            )
            deltas[role][h] = item
    atomic_json(save_root / "paired_public_intervals.json", deltas)
    atomic_json(
        save_root / "workflow_result.json",
        {
            "selected_bundle": str(chosen),
            "winner": winner,
            "reports": state["reports"],
            "winning_factors": winning,
            "annotation_policy": POLICY,
            "limitations": LIMITATIONS,
            "test_accessed": False,
            "full_workflow_complete": True,
        },
    )
    state["complete"] = True
    save_state(path, state)
    return {
        "workflow": str(save_root),
        "selected_bundle": str(chosen),
        "winner": winner,
        "test_accessed": False,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in (
        "package",
        "train-cache",
        "validation-cache",
        "baseline",
        "historical",
        "local-root",
        "save-root",
    ):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    p.add_argument("--execute-full-run", action="store_true")
    p.add_argument("--epoch-diagnostics", type=Path, required=True)
    p.add_argument("--config", type=Path, required=True)
    a = p.parse_args()
    print(
        json.dumps(
            execute(
                a.package,
                a.train_cache,
                a.validation_cache,
                a.baseline,
                a.historical,
                a.local_root,
                a.save_root,
                device=a.device,
                execute_fitting=a.execute_full_run,
                epoch_diagnostics=a.epoch_diagnostics,
                config=json.loads(a.config.read_text()),
            )
        )
    )


if __name__ == "__main__":
    main()
