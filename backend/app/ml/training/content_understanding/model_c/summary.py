"""Model C validation summary against approach A (read-only on the C runs folder).

    python -m app.ml.training.content_understanding.model_c.summary \
        --c-runs ../data/content_understanding/runs_p4_c1_copy --variant C1 \
        --out ../docs/ml/content-understanding/phase4_c1_summary.md

C's SINGLE best configuration (one multi-task model: the trial with the best validation mean
primary over heads, D129) vs the best seed-13 Phase 3 A trial per dimension, re-evaluated on the
same posts with the Phase 3 metrics (each run's own stored thresholds), with the paired
creator-bootstrap difference (pooled, Instagram, YouTube). The best trial per head is shown only
as an upper bound (it would need a different model per head).
Also the 10% creator-holdout curves of every trial (early stopping signal, D68).
"""

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments import approaches as ap
from app.ml.training.content_understanding.experiments import data as D
from app.ml.training.content_understanding.experiments import metrics as M
from app.ml.training.content_understanding.experiments.labels import PRIMARY, spec
from app.ml.training.content_understanding.experiments.leaderboard import load_scores
from app.ml.training.content_understanding.experiments.phase3 import DATASET, FEATURES, RUNS
from app.ml.training.content_understanding.experiments.runs import INDEX
from app.ml.training.content_understanding.model_c import HEADS
from app.ml.training.content_understanding.model_c.run import _head_outputs

SUBSETS = ("pooled", "instagram", "youtube")


def c_trials(c_runs: Path, variant: str) -> pd.DataFrame:
    idx = pd.read_parquet(Path(c_runs) / INDEX)
    done = idx[(idx.approach == "C") & (idx.variant == variant) & (idx.status == "done")].copy()
    done["cfg"] = done.params.map(json.loads)
    return done


def label_of(cfg: dict) -> str:
    """C1: LoRA rank and lr; C2 / C3: encoder and head lr (they have no LoRA)."""
    core = (
        f"r{cfg['lora_rank']} lr {cfg['lr_lora']:g}"
        if cfg["variant"] == "C1"
        else f"{cfg['variant']} enc lr {cfg['lr_encoder']:g} head lr {cfg['lr_heads']:g}"
    )
    extra = " uncertainty" if cfg["head_weighting"] == "uncertainty" else ""
    epochs = f" {cfg['max_epochs']} ep" if cfg.get("max_epochs", 5) != 5 else ""
    return f"{core} wn {cfg['weak_neg']:g} {cfg['multi_loss']}{extra}{epochs}"


def best_a(dim: str) -> pd.Series:
    idx = pd.read_parquet(RUNS / INDEX)
    a = idx[
        (idx.phase == "p3")
        & (idx.approach == "A")
        & (idx.status == "done")
        & (idx.dimension == dim)
    ]
    return a.loc[a.primary_value.astype(float).idxmax()]


def compare(
    data: D.Data, c_runs: Path, variant: str, vs_variant: str | None = None
) -> dict[str, Any]:
    trials = c_trials(c_runs, variant)
    out: dict[str, Any] = {"variant": variant, "trials": int(len(trials)), "dimensions": {}}
    best = trials.loc[trials.primary_value.astype(float).idxmax()]  # one model for all heads
    for dim in HEADS:
        s = spec(dim)
        labels = list(s.labels)
        head_max = trials.loc[trials[f"p_{dim}"].astype(float).idxmax()]
        ids, sc, tc = _head_outputs(Path(c_runs) / best.run_id, dim, labels)
        val = data.frame.set_index("post_id", drop=False).loc[ids]
        a_row = best_a(dim)
        a_val = data.frame[ap.rows(data, s, True).val]
        assert set(a_val.post_id) == set(ids), f"{dim}: C and A scored different posts"
        sa, ta = load_scores(a_row.run_id, val, s)  # A's cross-fitted thresholds follow `val`
        mc = M.evaluate(s, val, sc, tc)
        ma = M.evaluate(s, val, sa, ta)
        d = M.paired_difference(s, val, sc, sa, tc, ta)
        out["dimensions"][dim] = {
            "primary": PRIMARY[dim],
            "posts": int(len(val)),
            "c_run": best.run_id,
            "c_config": label_of(best.cfg),
            "a_run": a_row.run_id,
            "c": {k: mc["subsets"][k][PRIMARY[dim]] for k in SUBSETS},
            "a": {k: ma["subsets"][k][PRIMARY[dim]] for k in SUBSETS},
            "c_minus_a": {k: d["subsets"][k] for k in SUBSETS},
            "per_head_max_upper_bound": {
                "run_id": head_max.run_id,
                "config": label_of(head_max.cfg),
                "pooled": float(head_max[f"p_{dim}"]),
            },
        }
    overall = trials.loc[trials.primary_value.astype(float).idxmax()]
    out["best_overall"] = {
        "run_id": overall.run_id,
        "config": label_of(overall.cfg),
        "mean_primary": float(overall.primary_value),
    }
    out["curves"] = {}
    if vs_variant:  # this variant's single best config vs another variant's single best config
        other = c_trials(c_runs, vs_variant)
        ob = other.loc[other.primary_value.astype(float).idxmax()]
        out["vs"] = {"variant": vs_variant, "run_id": ob.run_id, "config": label_of(ob.cfg),
                     "mean_primary": float(ob.primary_value), "dimensions": {}}  # fmt: skip
        for dim in HEADS:
            s = spec(dim)
            labels = list(s.labels)
            ids, sc, tc = _head_outputs(Path(c_runs) / best.run_id, dim, labels)
            _, so, to = _head_outputs(Path(c_runs) / ob.run_id, dim, labels, ids)
            val = data.frame.set_index("post_id", drop=False).loc[ids]
            d = M.paired_difference(s, val, sc, so, tc, to)
            out["vs"]["dimensions"][dim] = {k: d["subsets"][k] for k in SUBSETS}
    for _, t in trials.iterrows():
        path = Path(c_runs) / t.run_id / "curves.json"
        if path.exists():
            hist = json.loads(path.read_text())
            out["curves"][t.run_id] = {
                "config": label_of(t.cfg),
                "holdout_mean": [round(e["holdout_mean"], 4) for e in hist],
                "seconds_per_epoch": round(float(np.mean([e["seconds"] for e in hist])), 1),
                "best_epoch": int(np.argmax([e["holdout_mean"] for e in hist])),
                "validation_mean_primary": float(t.primary_value),
            }
    return out


def _ci(v: dict) -> str:
    return f"{v['value']:.3f} [{v['ci95'][0]:.3f}, {v['ci95'][1]:.3f}]"


def _d(v: dict) -> str:
    star = " *" if v["significant"] else ""
    return f"{v['diff']:+.3f} [{v['ci95'][0]:+.3f}, {v['ci95'][1]:+.3f}]{star}"


def markdown(res: dict[str, Any]) -> str:
    v = res["variant"]
    b = res["best_overall"]
    L = [
        f"# Phase 4 — model {v} vs A (validation)",
        "",
        f"{res['trials']} finished {v} trials (T4, D107; C2 up to 10 epochs, D127). Comparison and selection use {v}'s "
        f"**single best configuration** — one multi-task model, the trial with the best validation "
        f"mean primary over heads (D129): **{b['config']}** (mean primary {b['mean_primary']:.4f}). "
        "It is compared with the best Phase 3 A trial per dimension on the same posts, each with "
        "its own stored (cross-fitted) thresholds; Δ = C − A, paired creator bootstrap (1,000; "
        "\\* = interval excludes 0). The last column is the best trial for that head alone: an "
        "upper bound only (a different model per head; picked among the trials on validation).",
        "",
        "| Dimension | Metric | C (single best config) | A | Δ pooled | Δ Instagram | Δ YouTube | Per-head max (upper bound) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for dim, d in res["dimensions"].items():
        ub = d["per_head_max_upper_bound"]
        L.append(
            f"| {dim} | {d['primary']} | {_ci(d['c']['pooled'])} | "
            f"{_ci(d['a']['pooled'])} | {_d(d['c_minus_a']['pooled'])} | "
            f"{_d(d['c_minus_a']['instagram'])} | {_d(d['c_minus_a']['youtube'])} | "
            f"{ub['pooled']:.3f} ({ub['config']}) |"
        )
    if "vs" in res:
        o = res["vs"]
        L += [
            "",
            f"## {v} vs {o['variant']} (single best configurations)",
            "",
            f"{v}: {b['config']} ({b['mean_primary']:.4f}) − {o['variant']}: {o['config']} "
            f"({o['mean_primary']:.4f}); paired creator bootstrap on the same posts.",
            "",
            "| Dimension | Δ pooled | Δ Instagram | Δ YouTube |",
            "|---|---|---|---|",
        ]
        for dim, d in o["dimensions"].items():
            L.append(f"| {dim} | {_d(d['pooled'])} | {_d(d['instagram'])} | {_d(d['youtube'])} |")
    L += [
        "",
        "## Holdout curves (10% creator holdout of train, mean primary over heads)",
        "",
        "| Config | Epoch 1 | 2 | 3 | 4 | 5 | Best epoch | s / epoch | Validation mean |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for c in sorted(res["curves"].values(), key=lambda c: -c["validation_mean_primary"]):
        h = c["holdout_mean"] + [None] * (5 - len(c["holdout_mean"]))
        L.append(
            f"| {c['config']} | "
            + " | ".join("—" if x is None else f"{x:.3f}" for x in h[:5])
            + f" | {c['best_epoch'] + 1} | {c['seconds_per_epoch']} | {c['validation_mean_primary']:.4f} |"
        )
    return "\n".join(L) + "\n"


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--c-runs", required=True, type=Path)
    p.add_argument("--variant", default="C1")
    p.add_argument("--vs-variant", help="also compare with this variant's single best config")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--json", type=Path)
    a = p.parse_args(argv)
    data = D.load(DATASET, FEATURES, None)
    res = compare(data, a.c_runs, a.variant, a.vs_variant)
    a.out.write_text(markdown(res))
    if a.json:
        a.json.write_text(json.dumps(res, indent=1, default=float) + "\n")
    print(json.dumps({d: v["c_minus_a"]["pooled"]["diff"] for d, v in res["dimensions"].items()}))


if __name__ == "__main__":
    main()
