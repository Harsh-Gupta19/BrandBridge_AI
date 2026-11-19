"""Hybrid, aligned public baseline and isolated A/C: no Test or encoder fitting."""

import argparse
import copy
import hashlib
import html
import json
from pathlib import Path

import numpy as np

from .ablation import variant_config
from .embedding_cache import atomic_json
from .head_training import DEFAULT, run_heads
from .per_head import select
from .reader import digest
from .schema import HEADS
from .val_bootstrap import interval
from .val_io import committed_run, csv_file, seal, verified

PLAN = {
    "version": "hybrid_public_aligned_AC_v1",
    "annotation_policy": "complete_within_detailed_finalized_v1.1",
    "hybrid": "historical v1.1 epoch10 all heads except intent epoch6; original numeric thresholds",
    "aligned": "fresh baseline and A share public-observable post-threshold mean5-head early stopping; retain every epoch; per-head public post-threshold selection, category first, earliest ties",
    "A": "cross-cutting negative loss weight0.3->1.0; everything else same as fresh aligned baseline",
    "C": "aligned baseline weights and numeric thresholds unchanged; suppress tags with fewer than20 public validation positives; missed positives still false negatives",
    "combination": "measure A+C only if A and C each strictly improve public tag micro-F1 and do not lower public mean5-head score versus aligned baseline",
    "winner": "highest public mean5-head score among HYBRID/PUBLIC/C/A/optional AC; ties favor that order; aligned-only winner also recorded; historical selections untouched",
    "selection_caveat": "validation reused for thresholds, epochs, experiments and hybrid decision; intervals conditional, not selection-adjusted",
    "test": "closed; historical internal Test already examined; external unseen untouched",
    "deferred": [
        "B/D/I/S",
        "single-task MLPs",
        "intent abstention",
        "256-token encoder experiment",
    ],
}


def aligned_config(base=None, *, cross_negative_weight=0.3, device="cuda"):
    c = variant_config(copy.deepcopy(base or DEFAULT), "COMBINED")
    c.update(
        selection_population="public_observable_reference",
        checkpoint_selection="post_threshold_public",
        cross_negative_weight=cross_negative_weight,
        device=device,
    )
    return c


def public_scores(result):
    return json.loads((Path(result["output"]) / "comparison.json").read_text())[
        "per_head_checkpoint"
    ]["public"]


def qualifies(candidate, baseline):
    return (
        candidate["heads"]["subject_tags"]["metrics"]["primary"]
        > baseline["heads"]["subject_tags"]["metrics"]["primary"]
        and candidate["selection_score"] >= baseline["selection_score"]
    )


def execute(
    package,
    train_cache,
    validation_cache,
    baseline,
    local_root,
    save_root,
    *,
    device="cuda",
    execute_training=False,
    fixture_smoke=False,
    base_config=None,
):
    if not execute_training:
        raise ValueError(
            "explicit training execution required for aligned baseline and A"
        )
    package, train_cache, validation_cache, baseline, local_root, save_root = (
        Path(p).resolve()
        for p in (
            package,
            train_cache,
            validation_cache,
            baseline,
            local_root,
            save_root,
        )
    )
    for out in (local_root, save_root):
        if any(
            out.is_relative_to(s) or s.is_relative_to(out)
            for s in (package, train_cache, validation_cache, baseline)
        ):
            raise ValueError("outputs overlap sources")
    config = aligned_config(base_config, device=device)
    _, source_files = committed_run(baseline)
    source_cfg = json.loads(source_files["run_binding.json"].read_text())["config"]
    if source_cfg["mlp"] != config["mlp"] or source_cfg["seed"] != config["seed"]:
        raise ValueError(
            "baseline optimization settings differ; no implicit hyperparameter experiment"
        )

    identity = {
        "plan": PLAN,
        "source_pointer_sha256": digest(baseline / "latest.json"),
        "dataset_manifest_sha256": digest(package / "manifest.json"),
        "cache_manifests": {
            str(p): digest(p / "complete.json") for p in (train_cache, validation_cache)
        },
        "config": config,
        "code": {p.name: digest(p) for p in Path(__file__).parent.glob("*.py")},
    }
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:20]
    out = save_root / ("aligned_" + key)
    if (out / "manifest.json").is_file():
        verified(out)
        return json.loads((out / "workflow_result.json").read_text())
    out.mkdir(parents=True, exist_ok=True)
    statefile = out / "state.json"
    state = (
        json.loads(statefile.read_text())
        if statefile.is_file()
        else {"identity": identity, "results": {}}
    )
    if state["identity"] != identity:
        raise ValueError("workflow resume mismatch")
    atomic_json(statefile, state)
    atomic_json(out / "plan.json", PLAN)

    def selection(role, source, mode):
        if role in state["results"]:
            verified(Path(state["results"][role]["output"]))
            return state["results"][role]
        result = select(
            package,
            validation_cache,
            source,
            local_root / key / role,
            out / "selections" / role,
            mode=mode,
        )
        state["results"][role] = result
        atomic_json(statefile, state)
        print(
            json.dumps({"stage": role, "complete": True, "test_accessed": False}),
            flush=True,
        )
        return result

    selection("HYBRID", baseline, "HYBRID")
    for role, weight in [("PUBLIC", 0.3), ("A", 1.0)]:
        rid = "aligned_" + role
        run = out / "runs" / rid
        cfg = aligned_config(base_config, cross_negative_weight=weight, device=device)
        run_heads(
            "mlp",
            package,
            train_cache,
            validation_cache,
            local_root / key / "training",
            out / "runs",
            cfg,
            execute=True,
            resume_run_id=rid if (run / "latest.json").is_file() else None,
            new_run_id=None if (run / "latest.json").is_file() else rid,
            fixture_smoke=fixture_smoke,
        )
        selection(role, run, role)
    selection("C", out / "runs/aligned_PUBLIC", "C")
    scores = {r: public_scores(v) for r, v in state["results"].items()}
    if qualifies(scores["A"], scores["PUBLIC"]) and qualifies(
        scores["C"], scores["PUBLIC"]
    ):
        selection("AC", out / "runs/aligned_A", "AC")
        scores["AC"] = public_scores(state["results"]["AC"])
    rows = []
    for role, metrics in scores.items():
        rows.append(
            {
                "role": role,
                "public_mean_f1": metrics["selection_score"],
                **{h: metrics["heads"][h]["metrics"]["primary"] for h in HEADS},
            }
        )
    csv_file(out / "leaderboard.csv", rows, list(rows[0]))
    contenders = [r for r in ("PUBLIC", "C", "A", "AC") if r in scores]
    aligned_winner = max(contenders, key=lambda r: scores[r]["selection_score"])
    all_contenders = ["HYBRID", *contenders]
    winner = max(all_contenders, key=lambda r: scores[r]["selection_score"])
    deltas = {}

    def reps(role):
        root = Path(state["results"][role]["output"])
        folder = next(
            p
            for p in root.glob("per_head_checkpoint_report_*")
            if (p / "manifest.json").is_file()
        )
        verified(folder)
        return json.loads((folder / "bootstrap_public.json").read_text()), np.load(
            folder / "bootstrap_public_replicates.npz", allow_pickle=False
        )

    baseci, basevalues = reps("PUBLIC")
    for role in contenders:
        if role == "PUBLIC":
            continue
        ci, values = reps(role)
        if ci["design"] != baseci["design"]:
            raise ValueError("paired group design mismatch")
        deltas[role] = {}
        for h in (*HEADS, "selection_score"):
            v = interval(values[h] - basevalues[h], baseci["coverage"].get(h))
            v["caveats"] = sorted(
                set(
                    v["caveats"]
                    + ci["intervals"][h]["caveats"]
                    + baseci["intervals"][h]["caveats"]
                    + [PLAN["selection_caveat"]]
                )
            )
            deltas[role][h] = v
    atomic_json(out / "paired_vs_aligned_baseline.json", deltas)
    result = {
        "output": str(out),
        "hybrid_bundle": state["results"]["HYBRID"]["bundle"],
        "validation_selected_candidate": winner,
        "aligned_only_winner": aligned_winner,
        "selected_bundle": state["results"][winner]["bundle"],
        "results": state["results"],
        "test_accessed": False,
        "external_unseen_accessed": False,
        "encoder_trained": False,
        "real_head_training": not fixture_smoke,
        "historical_selections_preserved": True,
        "plan": PLAN,
    }
    headers = list(rows[0])
    table = (
        "<tr>" + "".join("<th>" + html.escape(k) + "</th>" for k in headers) + "</tr>"
    )
    for row in rows:
        table += (
            "<tr>"
            + "".join("<td>" + html.escape(str(row[k])) + "</td>" for k in headers)
            + "</tr>"
        )
    (out / "report.html").write_text(
        "<!doctype html><meta charset=utf-8><title>BrandBridge current model comparison</title><style>body{font:16px system-ui;margin:2rem}td,th{padding:.6rem;border:1px solid #ccc}table{border-collapse:collapse}</style><h1>Current model selection</h1><p>Validation-selected candidate: "
        + html.escape(winner)
        + ". Public-observable reference scores; no Test or external unseen evaluation. Reused validation is optimistic; per-role reports contain full metrics and support.</p><table>"
        + table
        + "</table><p>Selection uses mean of five primary F1 metrics. Inspect individual head trade-offs before integration. Historical bundles and data remain unchanged.</p>"
    )
    atomic_json(out / "workflow_result.json", result)
    atomic_json(
        out / "validation_selection.json",
        {
            "winner": winner,
            "bundle": result["selected_bundle"],
            "contenders": all_contenders,
            "selection_use_disclosed": True,
            "test_accessed": False,
        },
    )
    (out / "README.txt").write_text(
        "Open leaderboard.csv and each selection/report.html. HYBRID is separate from the aligned experiment winner. No deployment or Test.\n"
        + json.dumps(result, indent=2)
        + "\n"
    )
    seal(out, {"identity": identity, "test_accessed": False})
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in (
        "package",
        "train-cache",
        "validation-cache",
        "baseline",
        "local-root",
        "save-root",
    ):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    p.add_argument("--execute-training", action="store_true")
    p.add_argument("--config", type=Path, required=True)
    a = p.parse_args()
    print(
        json.dumps(
            execute(
                a.package,
                a.train_cache,
                a.validation_cache,
                a.baseline,
                a.local_root,
                a.save_root,
                device=a.device,
                execute_training=a.execute_training,
                base_config=json.loads(a.config.read_text()),
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
