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


def configure(*, dataset=None, features=None, vectors=None, runs=None) -> None:
    """Point the runner at other folders (e.g. staged inputs on Colab, a Drive runs folder)."""
    global DATASET, FEATURES, VECTORS, RUNS
    DATASET = Path(dataset) if dataset else DATASET
    FEATURES = Path(features) if features else FEATURES
    VECTORS = Path(vectors) if vectors else VECTORS
    RUNS = Path(runs) if runs else RUNS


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
        return _finish(run, approach, s, data, out, t0)
    except Exception as exc:
        run.fail(exc)
        raise


def _finish(run, approach, s, data, out, t0) -> tuple[str, float]:
    """Thresholds (cross-fitted for tags / format), metrics, run folder. Main process only."""
    dim = s.name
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
    metrics = M.evaluate(s, val, out["scores"], thr_matrix, category_pred=out.get("category_pred"))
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


LBFGS_COPIES = 28  # scipy L-BFGS-B work array (~25 x n_params) + coefficients and gradient
RESERVE_GB = 8.0


def safe_jobs(requested: int, per_fit_gb: float) -> int:
    """Workers that fit in free RAM: min(cores or requested, (available - reserve) / per fit)."""
    import os

    try:
        import psutil

        avail = psutil.virtual_memory().available / 1e9
    except ImportError:
        avail = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_AVPHYS_PAGES") / 1e9
    cores = os.cpu_count() or 1
    n = cores if requested in (-1, None) else min(requested, cores)
    return max(1, min(n, int((avail - RESERVE_GB) // max(per_fit_gb, 0.1))))


def _indexed(i: int, fn, *args):
    """Run fn(*args) and tag the result with its position (results may arrive in any order)."""
    return i, fn(*args)


def run_A(dims: list[str] | None = None, n_jobs: int = -1) -> list[dict[str, Any]]:
    """Approach A with joblib parallelism, resume-safe (finished trials are skipped).

    Every pending trial's config.yaml is written before any training; single-label trials of a
    dimension are fitted in parallel, one-vs-rest labels of tags / format in parallel within a
    trial; scoring and run folders stay in the main process (one writer of runs_index). Each fit
    uses one BLAS thread, so the results equal a serial run.
    """
    from joblib import Parallel, delayed

    RUNS.mkdir(parents=True, exist_ok=True)
    data = D.load(DATASET, FEATURES, None)
    inputs, cache, log = input_hashes(), {}, []
    for dim in dims or list(DIMENSIONS):
        s = spec(dim)
        kind = ap.text_kind(dim)
        if kind not in cache:
            cache[kind] = ap.TfidfFeatures(data, kind)
        X = cache[kind].with_structured(data, dim)
        runs, pending = [], []
        for params in grid("A", "tfidf-lr", s.multi):
            run = Run.resume_or_start(
                RUNS,
                phase="p3",
                approach="A",
                variant="tfidf-lr",
                dimension=dim,
                seed=SEED,
                config=params,
                inputs=inputs,
            )
            runs.append(run)
            if not run.is_done():
                pending.append((run, params))
        print(
            json.dumps({"dimension": dim, "trials": len(runs), "pending": len(pending)}), flush=True
        )
        if not s.multi and pending:
            t0 = time.time()
            r = ap.rows(data, s, True)
            X_tr, X_va = X[r.train], X[r.val]  # sliced once, shared by every trial (memmapped)
            sw = data.frame.sample_weight.to_numpy(dtype=float)[r.train]
            y = s.gold(data.frame[r.train])
            weights = [
                sw
                * (
                    ap.sqrt_class_weights(y, sw, len(s.labels))
                    if p.get("class_weight") == "sqrt"
                    else 1.0
                )
                for _, p in pending
            ]
            # + lbfgs' float64 copy of the training rows (value + index per non-zero)
            per_fit = (
                LBFGS_COPIES * X.shape[1] * len(s.labels) * 8 / 1e9 + X_tr.nnz * 12 / 1e9 + 0.5
            )
            jobs = safe_jobs(n_jobs, per_fit)
            print(
                json.dumps({"dimension": dim, "workers": jobs, "per_fit_gb": round(per_fit, 1)}),
                flush=True,
            )
            # Results arrive as each fit ends (not all at once), so every trial is saved and
            # printed as soon as it finishes; a crash loses only the fits still running (D100).
            done_fits = Parallel(
                n_jobs=jobs, backend="loky", max_nbytes="1M", return_as="generator_unordered"
            )(
                delayed(_indexed)(
                    i,
                    ap.fit_single,
                    X_tr,
                    y,
                    w,
                    X_va,
                    p["C"],
                    p.get("max_iter", 300),
                    SEED,
                    len(s.labels),
                )
                for i, (w, (_, p)) in enumerate(zip(weights, pending, strict=True))
            )
            for i, pr in done_fits:
                run, params = pending[i]
                try:
                    rid, val = _finish(run, "A", s, data, ap.finish_single(s, pr), t0)
                    log.append(
                        {
                            "dimension": dim,
                            "params": params,
                            PRIMARY[dim]: round(val, 4),
                            "run_id": rid,
                        }
                    )
                    print(json.dumps(log[-1]), flush=True)
                except Exception as exc:
                    run.fail(exc)
                    raise
        for run, params in pending if s.multi else []:
            t0 = time.time()
            try:
                r = ap.rows(data, s, True)
                per_fit = (
                    X[r.train].nnz * 16 / 1e9 + 0.3
                )  # liblinear keeps its own copy of the rows
                jobs = safe_jobs(n_jobs, per_fit)
                print(
                    json.dumps(
                        {"dimension": dim, "workers": jobs, "per_fit_gb": round(per_fit, 1)}
                    ),
                    flush=True,
                )
                out = ap.linear(s, data, X, params, SEED, n_jobs=jobs)
                rid, val = _finish(run, "A", s, data, out, t0)
                log.append(
                    {"dimension": dim, "params": params, PRIMARY[dim]: round(val, 4), "run_id": rid}
                )
                print(json.dumps(log[-1]), flush=True)
            except Exception as exc:
                run.fail(exc)
                raise
        del X
    return log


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
