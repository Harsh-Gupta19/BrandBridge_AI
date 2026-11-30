"""Phase 6 (validation only; content off, profile category_fit, scoring-v2 brand side, hand creator side):
MQ6 combination of Sb and Sc and MQ7 LambdaMART vs logistic regression, training on v4 vs v4 + v5.

Every comparison reports, beside the deciding combined result: the source-stratified secondary view, the
within- vs cross-source decomposition (M48) and, for variants trained on v4 + v5 or on creator labels, the
result without the flagged circular v5 pairs; and whether a pass rests only on cross-source ordering or on
the circular pairs.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from app.ml.training.matching_experiment import metrics as mx
from app.ml.training.matching_experiment import phase4 as p4
from app.ml.training.matching_experiment import phase5 as p5
from app.ml.training.matching_experiment import ranker as rk
from app.ml.training.matching_experiment import scoring as sc
from app.ml.training.matching_experiment import training as tr
from app.ml.training.matching_experiment.diagnostics import decomposition

VALIDATION_SOURCES = ("pairs-v4-ai-val", "pairs-v5-ai-val")
V4, V4_V5 = (p5.V4_TRAIN,), (p5.V4_TRAIN, p5.V5_TRAIN)


def evaluate(rows: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], mx.Rating], *, k: int,
             resamples: int) -> tuple[dict, dict]:
    """(per-campaign metrics, summaries) per view of already-scored rows."""
    per = p4.evaluate_views(rows, ratings, k)
    return per, p4.summaries(per, k, resamples)


def comparison(rows_a: Sequence[Mapping[str, Any]], rows_b: Sequence[Mapping[str, Any]],
               ratings: Mapping[tuple[str, str, str], mx.Rating], *, flagged: set[tuple[str, str]] | None, k: int,
               resamples: int) -> dict[str, Any]:
    """B vs A: summaries, paired differences, the rule (combined; stratified secondary), the decomposition and,
    when `flagged` is given, the same without the circular v5 pairs; plus how a pass is carried."""
    per_a, sum_a = evaluate(rows_a, ratings, k=k, resamples=resamples)
    per_b, sum_b = evaluate(rows_b, ratings, k=k, resamples=resamples)
    out = {"a": sum_a, "b": sum_b, **p4.compare(per_a, per_b, sum_a, sum_b, resamples, rule=True),
           "decomposition": decomposition(rows_a, rows_b, ratings, VALIDATION_SOURCES, k, resamples)}
    if flagged is not None:
        clean = p5.without(ratings, flagged, p5.V5_VALIDATION)
        pa, sa = evaluate(rows_a, clean, k=k, resamples=resamples)
        pb, sb = evaluate(rows_b, clean, k=k, resamples=resamples)
        out["without_circular"] = {"flagged": len(flagged), "a": sa, "b": sb, **p4.compare(pa, pb, sa, sb, resamples,
                                                                                            rule=True)}
    out["carried_by"] = carried_by(out)
    return out


def carried_by(result: Mapping[str, Any]) -> dict[str, bool]:
    """For an adopted variant: does the within-source gain's CI include 0 (only cross-source ordering), and does it
    fail without the circular pairs (only through them)?"""
    adopt = result["decision"]["adopt"]
    within_low = result["decomposition"]["within_source"]["ci95"][0]
    circular = result.get("without_circular")
    return {"adopted": adopt,
            "only_cross_source": bool(adopt and (within_low is None or within_low <= 0)),
            "only_with_circular_pairs": bool(adopt and circular is not None and not circular["decision"]["adopt"])}


def best_adopted(results: Mapping[str, Mapping[str, Any]], default: str) -> str:
    """The adopted variant with the highest combined mutual NDCG@5 (point estimate), else the default."""
    adopted = {name: r["b"]["all"]["combined"]["ndcg_mutual"]["mean"] for name, r in results.items()
               if r["decision"]["adopt"]}
    return max(adopted, key=lambda n: (adopted[n], n)) if adopted else default


def choose_share(rows: Sequence[Mapping[str, Any]], weights: sc.Weights, ratings: Mapping[tuple[str, str, str], mx.Rating],
                 shares: Sequence[float], *, gate_threshold: float, k: int, resamples: int) -> dict[str, Any]:
    """The weighted mean's brand share with the best tuning (v4-val) mutual NDCG@k; ties -> 0.5, then the lower share."""
    trials = []
    for share in shares:
        rescored = sc.rescore(rows, weights, method="weighted", gate_threshold=gate_threshold, brand_share=share)
        per = mx.per_campaign(rescored, ratings, p4.TUNE_SOURCES, "all", k)
        trials.append((share, mx.summarise(per, k, resamples)["ndcg_mutual"]["mean"]))
    share, _ = max(trials, key=lambda t: ((t[1] if t[1] is not None else -1.0), -abs(t[0] - 0.5), -t[0]))
    return {"share": share, "grid": [{"share": s, "ndcg_mutual": v} for s, v in trials]}


def mq6(val: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], mx.Rating], weights: sc.Weights,
        config: Any, *, gate_threshold: float, k: int, resamples: int) -> dict[str, Any]:
    """Harmonic (default) vs product, minimum and weighted mean (share chosen on v4-val)."""
    harmonic = sc.rescore(val, weights, method="harmonic", gate_threshold=gate_threshold)
    share = choose_share(val, weights, ratings, config.weighted_mean_shares, gate_threshold=gate_threshold, k=k,
                         resamples=resamples)
    variants = {"product": sc.rescore(val, weights, method="product", gate_threshold=gate_threshold),
                "min": sc.rescore(val, weights, method="min", gate_threshold=gate_threshold),
                "weighted": sc.rescore(val, weights, method="weighted", gate_threshold=gate_threshold,
                                       brand_share=share["share"])}
    results = {name: comparison(harmonic, rows, ratings, flagged=None, k=k, resamples=resamples)
               for name, rows in variants.items()}
    chosen = best_adopted(results, "harmonic")
    return {"weighted_share": share, "results": results, "chosen": chosen,
            "chosen_share": share["share"] if chosen == "weighted" else None}


def mq7(train: Sequence[Mapping[str, Any]], val: Sequence[Mapping[str, Any]],
        train_r: Mapping[tuple[str, str, str], mx.Rating], val_r: Mapping[tuple[str, str, str], mx.Rating],
        weights: sc.Weights, method: str, share: float | None, config: Any, *, gate_threshold: float, k: int,
        resamples: int) -> dict[str, Any]:
    """LR on v4 (the current weights) vs LR on v4 + v5 (brand side refit) and LambdaMART on v4 / v4 + v5."""
    combine = {"method": method, "gate_threshold": gate_threshold, "brand_share": share if share is not None else 0.6}
    base = sc.rescore(val, weights, **combine)
    flagged = p5.circular_pairs(val, p5.V5_VALIDATION)
    lr45 = tr.refit_brand(train, train_r, val, val_r, weights, train_source=V4_V5, tune_sources=p4.TUNE_SOURCES,
                          k=k, gate_threshold=gate_threshold, resamples=resamples)
    rows = {"LR v4+v5": sc.rescore(val, lr45.weights, **combine)}
    fits = {}
    for name, sources in (("LambdaMART v4", V4), ("LambdaMART v4+v5", V4_V5)):
        fitted = rk.tune(train, train_r, base, val_r, train_sources=sources, tune_sources=p4.TUNE_SOURCES,
                         config=config, k=k, resamples=resamples)
        fits[name] = {"setting": fitted.setting.__dict__, "grid": fitted.grid, "n_rows": fitted.n_rows,
                      "n_groups": fitted.n_groups, "importances": rk.importances(fitted.model)}
        rows[name] = rk.scored_rows(base, fitted.model)
    results = {name: comparison(base, r, val_r, flagged=flagged, k=k, resamples=resamples) for name, r in rows.items()}
    return {"lr_v4_v5_refit": {"l2": lr45.l2, "mode": lr45.mode, "n_rows": lr45.n_rows, "grid": lr45.grid,
                               "brand": lr45.weights.brand},
            "lambdamart": fits, "results": results, "chosen": best_adopted(results, "LR v4"),
            "flagged_circular_v5_validation_pairs": len(flagged)}


def provisional(matching_config: Any, weights: sc.Weights, q6: Mapping[str, Any], q7: Mapping[str, Any]) -> dict[str, Any]:
    """The configuration chosen so far, as a table-ready dict."""
    return {"content": "off (M43)", "category_fit": "profile categories (M42)",
            "brand_weights": "scoring-v2 (M45)" if q7["chosen"] != "LR v4+v5" else "LR refit on v4 + v5",
            "brand_weights_per_objective": weights.brand if q7["chosen"] != "LR v4+v5" else q7["lr_v4_v5_refit"]["brand"],
            "creator_weights": weights.creator, "creator_weights_source": "hand (scoring-v2 creator side; M46)",
            "combination": q6["chosen"], "weighted_share": q6["chosen_share"],
            "gate": matching_config.gate.creator_side_gate,
            "training_method": {"LR v4": "logistic regression on v4 (scoring-v2)", "LR v4+v5": "logistic regression on v4 + v5",
                                "LambdaMART v4": "LambdaMART on v4", "LambdaMART v4+v5": "LambdaMART on v4 + v5"}[q7["chosen"]]}


def run_folder(cache_dir: Path, labels: Any, pid: Callable[[str], str], matching_config: Any, runs_root: Path,
               config: Any) -> Path:
    """Phase 6 on the content-off cache; returns the run folder."""
    import json

    from app.ml.training.matching_experiment.baselines import rated_ratings
    from app.ml.training.matching_experiment.features_cache import read_cache
    from app.ml.training.matching_experiment.runs import start_run
    from app.ml.training.matching_experiment.timing import stage

    h = config.harness
    k, resamples, gate = h.k, h.resamples_validation, matching_config.gate.creator_side_gate
    features = Path(cache_dir) / "features_off.parquet"
    with start_run(runs_root, "phase6", config, inputs=[features]) as run:
        with stage("load", run.timings):
            rows = read_cache(features)
            train, val = p4.split_rows(rows, "train"), p4.split_rows(rows, "validation")
            train_r = rated_ratings([r for r in labels.rated if r.split == "train"], pid)
            val_r = rated_ratings([r for r in labels.rated if r.split == "validation"], pid)
        weights = sc.weights_from_config(matching_config)
        with stage("mq6", run.timings):
            q6 = mq6(val, val_r, weights, h, gate_threshold=gate, k=k, resamples=resamples)
        with stage("mq7", run.timings):
            q7 = mq7(train, val, train_r, val_r, weights, q6["chosen"], q6["chosen_share"], h, gate_threshold=gate,
                     k=k, resamples=resamples)
        report = {"mq6": q6, "mq7": q7, "provisional": provisional(matching_config, weights, q6, q7)}
        (run.folder / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True, default=str) + "\n")
        run.metrics = {"mq6_chosen": q6["chosen"], "mq7_chosen": q7["chosen"],
                       "mq6": {n: r["decision"]["adopt"] for n, r in q6["results"].items()},
                       "mq7": {n: r["decision"]["adopt"] for n, r in q7["results"].items()}}
        run.outputs = [run.folder / "report.json"]
    return run.folder
