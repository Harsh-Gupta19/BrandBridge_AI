"""Phase 3 runner: trial grids per approach-variant × dimension (≤ 20 trials each, D66).

    python -m app.ml.training.content_understanding.experiments.phase3 \
        --approach B --variant probe [--dimension category ...] [--runs ../data/content_understanding/runs]

Every trial is a run folder + a row in runs_index.parquet. Tags / formats get thresholds by 2-fold
creator cross-fitting on validation. Stochastic approaches (MLP, B0 prior) re-run their best
configuration with seeds 14 and 15 (seed 13 is the trial itself): 3 seeds in total.
"""

import argparse
import itertools
import json
import shutil
import time
from pathlib import Path
from typing import Any

import pandas as pd

from app.ml.training.content_understanding.experiments import approaches as ap
from app.ml.training.content_understanding.experiments import data as D
from app.ml.training.content_understanding.experiments import metrics as M
from app.ml.training.content_understanding.experiments import thresholds as T
from app.ml.training.content_understanding.experiments.labels import DIMENSIONS, PRIMARY, spec
from app.ml.training.content_understanding.experiments.runs import INDEX, Run

ROOT = Path(__file__).resolve().parents[6]
DATASET = ROOT / "data/content_understanding/dataset_v1"
FEATURES = ROOT / "data/content_understanding/features/preprocess_v2"
VECTORS = ROOT / "data/content_understanding/vectors/frozen_e5_v1"
RUNS = ROOT / "data/content_understanding/runs"
SEED = 13
EXTRA_SEEDS = (14, 15)
MIN_FREE_GB = 3.0


def grid(approach: str, variant: str, multi: bool) -> list[dict[str, Any]]:
    def prod(**axes):
        keys = list(axes)
        return [dict(zip(keys, vals, strict=True)) for vals in itertools.product(*axes.values())]

    weak = {"weak_neg": [0.1, 0.3, 1.0]}
    if approach == "B0" or approach == "Z":
        return [{}]
    if approach == "A":
        return (
            prod(C=[0.25, 1, 4], **weak)
            if multi
            else prod(C=[0.25, 1, 4, 16], class_weight=["none", "sqrt"])
        )
    if variant == "probe":
        return (
            prod(C=[0.3, 1, 3], **weak)
            if multi
            else prod(C=[0.1, 0.3, 1, 3, 10, 30], class_weight=["none", "sqrt"])
        )
    if variant == "knn":
        return prod(k=[5, 10, 20, 40, 80])
    if variant == "mlp":
        base = {"lr": [1e-3, 3e-3], "dropout": [0.1, 0.3]}
        return prod(**base, **weak) if multi else prod(**base, weight_decay=[0.0, 1e-4])
    raise ValueError((approach, variant))


B0_VARIANTS = {False: ("majority", "prior"), True: ("empty", "most_frequent")}
STOCHASTIC = {("B", "mlp"), ("B+", "mlp"), ("B0", "prior")}


def input_hashes() -> dict[str, str]:
    ds = json.loads((DATASET / "manifest.json").read_text())
    fm = json.loads((FEATURES / "manifest.json").read_text())
    out = {
        "dataset": ds["files"]["dataset_v1_trainval.parquet"]["sha256"],
        "preprocess": fm["freeze"]["file_sha256"]["features_trainval.parquet"],
    }
    if (VECTORS / "manifest.json").exists():
        out["vectors"] = json.loads((VECTORS / "manifest.json").read_text())["files"][
            "model_input.npy"
        ]
    return out


def check_disk() -> None:
    free = shutil.disk_usage(RUNS.parent).free / 1e9
    if free < MIN_FREE_GB:
        raise SystemExit(f"free disk {free:.1f} GB < {MIN_FREE_GB} GB: stopping (D76)")


def scores_for(approach, variant, s, data, params, seed, cache) -> dict[str, Any]:
    if approach == "B0":
        return {"scores": ap.b0(s, data, variant, seed)}
    if approach == "Z":
        return ap.zero_shot(s, data, VECTORS, variant)
    if approach == "A":
        kind = ap.text_kind(s.name)
        if kind not in cache:
            cache[kind] = ap.TfidfFeatures(data, kind)
        key = ("A", s.name)
        if key not in cache:
            cache[key] = cache[kind].with_structured(data, s.name)
        return ap.linear(s, data, cache[key], params, seed)
    X = ap.dense_inputs(data, s.name, plus=approach == "B+")
    if variant == "probe":
        return ap.linear(s, data, X, {**params, "max_iter": 1000}, seed)
    if variant == "knn":
        return ap.knn(s, data, X, params)
    if variant == "mlp":
        return ap.mlp(s, data, X, params, seed)
    raise ValueError(variant)


def one_trial(approach, variant, dim, params, seed, data, cache, inputs) -> tuple[str, float]:
    check_disk()
    s = spec(dim)
    run = Run.start(
        RUNS,
        phase="p3",
        approach=approach,
        variant=variant,
        dimension=dim,
        seed=seed,
        config=params,
        inputs=inputs,
    )
    try:
        t0 = time.time()
        out = scores_for(approach, variant, s, data, params, seed, cache)
        val = data.frame[ap.rows(data, s, True).val]
        thr_matrix, fitted = None, None
        if s.multi and not (approach == "B0"):
            thr_matrix, fitted = T.cross_fit(
                s.gold(val),
                out["scores"],
                val.sample_weight.to_numpy(float),
                val.creator_pid.to_numpy(),
            )
        elif s.multi:
            thr_matrix = 0.5
        metrics = M.evaluate(
            s, val, out["scores"], thr_matrix, category_pred=out.get("category_pred")
        )
        metrics["seconds"] = round(time.time() - t0, 1)
        metrics["fit_info"] = {
            k: v for k, v in out.items() if k in ("epochs", "holdout_loss", "threshold_on")
        }
        run.finish(
            metrics,
            val.post_id,
            out["scores"],
            s.labels,
            thresholds={"cross_fitted": fitted} if fitted else {"fixed": 0.5 if s.multi else None},
        )
        return run.run_id, metrics["subsets"]["pooled"][PRIMARY[dim]]["value"]
    except Exception as exc:
        run.fail(exc)
        raise


def run_variant(approach: str, variant: str, dims: list[str], data, cache) -> list[dict[str, Any]]:
    inputs = input_hashes()
    log = []
    for dim in dims:
        s = spec(dim)
        variants = B0_VARIANTS[s.multi] if approach == "B0" else (variant,)
        for v in variants:
            trials = grid(approach, v, s.multi)
            assert len(trials) <= 20, "trial budget (D66)"
            results = []
            for params in trials:
                rid, val = one_trial(approach, v, dim, params, SEED, data, cache, inputs)
                results.append((val, params, rid))
                print(
                    json.dumps(
                        {
                            "approach": approach,
                            "variant": v,
                            "dimension": dim,
                            "params": params,
                            PRIMARY[dim]: round(val, 4),
                        }
                    ),
                    flush=True,
                )
            best = max(results, key=lambda x: x[0])
            if (approach, v) in STOCHASTIC:
                for seed in EXTRA_SEEDS:
                    one_trial(approach, v, dim, best[1], seed, data, cache, inputs)
            log.append(
                {
                    "approach": approach,
                    "variant": v,
                    "dimension": dim,
                    "best": best[2],
                    "value": best[0],
                }
            )
    return log


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--approach", required=True, choices=["B0", "Z", "A", "B", "B+"])
    p.add_argument("--variant", default="-")
    p.add_argument("--dimension", nargs="*", default=list(DIMENSIONS))
    a = p.parse_args(argv)
    RUNS.mkdir(parents=True, exist_ok=True)
    needs_vectors = a.approach in ("Z", "B", "B+")
    data = D.load(DATASET, FEATURES, VECTORS if needs_vectors else None)
    variants = (
        ("name", "name_definition", "name_definition_cues")
        if a.approach == "Z" and a.variant == "-"
        else (a.variant,)
    )
    for v in variants:
        print(json.dumps(run_variant(a.approach, v, a.dimension, data, {})), flush=True)
    print(pd.read_parquet(RUNS / INDEX).status.value_counts().to_dict())


if __name__ == "__main__":
    main()
