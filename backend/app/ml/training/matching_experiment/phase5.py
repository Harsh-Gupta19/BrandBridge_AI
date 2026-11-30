"""Phase 5 (validation only, content off per M43): label counts, MQ4 learned brand side vs scoring-v2,
MQ5 learned creator side vs the hand weights (v4, and v4 + v5 as a variant), the v5 circularity check,
and the creator-gate re-check."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from app.ml.training.matching_experiment import metrics as mx
from app.ml.training.matching_experiment import phase4 as p4
from app.ml.training.matching_experiment import scoring as sc
from app.ml.training.matching_experiment import training as tr

V4_TRAIN, V5_TRAIN = "pairs-v4-ai-train", "pairs-v5-ai-train"
V5_VALIDATION = "pairs-v5-ai-val"


def label_counts(rows: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], mx.Rating],
                 sources: Sequence[str]) -> dict[str, dict[str, int]]:
    """Per objective: labels, scored labels, brand and creator positives (rating >= 2) among the scored."""
    out: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        for s in (r["label_sources"] or "").split(";"):
            rating = ratings.get((r["campaign_id"], r["creator_pid"], s))
            if s not in sources or rating is None:
                continue
            c = out[r["objective"]]
            c["labels"] += 1
            if r["scored"]:
                c["scored"] += 1
                c["brand_positive"] += rating.brand >= mx.m.POSITIVE
                c["creator_positive"] += rating.creator >= mx.m.POSITIVE
    return {o: dict(c) for o, c in sorted(out.items())}


def circular_pairs(rows: Sequence[Mapping[str, Any]], source: str) -> set[tuple[str, str]]:
    """Pairs of `source` where the judge's creator-side 0 rule could decide the label: deal type not accepted
    (deal_model_fit = 0) or the campaign pays less than the creator asks (pay_fit < 1). A feature proxy."""
    return {(r["campaign_id"], r["creator_pid"]) for r in rows
            if r["scored"] and source in (r["label_sources"] or "").split(";")
            and (r["deal_model_fit__value"] == 0.0 or r["pay_fit__value"] < 1.0)}


def without(ratings: Mapping[tuple[str, str, str], mx.Rating], pairs: set[tuple[str, str]],
            source: str) -> dict[tuple[str, str, str], mx.Rating]:
    """The ratings without the given pairs of one source."""
    return {k: v for k, v in ratings.items() if not (k[2] == source and (k[0], k[1]) in pairs)}


def gate_sweep(rows: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], mx.Rating],
               source_sets: Mapping[str, Sequence[str]], thresholds: Sequence[float]) -> dict[str, Any]:
    """Per source set and threshold: the share of creator-positive pairs below the gate (Sc < t) and of
    creator-negative pairs at or above it, over the scored labelled pairs."""
    out: dict[str, Any] = {}
    for name, sources in source_sets.items():
        items = [(row, rating) for group in mx.labelled_rows(rows, sources, ratings, "all").values()
                 for row, rating in group if row["scored"]]
        pos = [row["sc"] for row, rating in items if rating.creator >= mx.m.POSITIVE]
        neg = [row["sc"] for row, rating in items if rating.creator < mx.m.POSITIVE]
        out[name] = {"creator_positive": len(pos), "creator_negative": len(neg), "thresholds": [
            {"threshold": t, "positive_below": round(sum(x < t for x in pos) / len(pos), 4) if pos else None,
             "negative_above": round(sum(x >= t for x in neg) / len(neg), 4) if neg else None} for t in thresholds]}
    return out


def evaluate(rows: Sequence[Mapping[str, Any]], weights: sc.Weights, ratings: Mapping[tuple[str, str, str], mx.Rating],
             *, k: int, resamples: int, gate_threshold: float) -> tuple[dict, dict]:
    """(per-campaign metrics, summaries) per view of the validation rows under these weights."""
    per = p4.evaluate_views(sc.rescore(rows, weights, gate_threshold=gate_threshold), ratings, k)
    return per, p4.summaries(per, k, resamples)


def refit_info(refit: tr.Refit) -> dict[str, Any]:
    """The refit's choice and grid, and its weights."""
    return {"l2": refit.l2, "mode": refit.mode, "grid": refit.grid, "n_rows": refit.n_rows,
            "positives": refit.positives, "brand": refit.weights.brand, "creator": refit.weights.creator}


def run_folder(cache_dir: Path, labels: Any, pid: Callable[[str], str], matching_config: Any, runs_root: Path,
               config: Any) -> Path:
    """Phase 5 on the content-off cache; returns the run folder."""
    import json

    from app.ml.training.matching_experiment.baselines import rated_ratings
    from app.ml.training.matching_experiment.features_cache import read_cache
    from app.ml.training.matching_experiment.runs import start_run
    from app.ml.training.matching_experiment.timing import stage

    h = config.harness
    k, resamples, gate = h.k, h.resamples_validation, matching_config.gate.creator_side_gate
    features = Path(cache_dir) / "features_off.parquet"
    with start_run(runs_root, "phase5", config, inputs=[features]) as run:
        with stage("load", run.timings):
            rows = read_cache(features)
            train, val = p4.split_rows(rows, "train"), p4.split_rows(rows, "validation")
            train_r = rated_ratings([r for r in labels.rated if r.split == "train"], pid)
            val_r = rated_ratings([r for r in labels.rated if r.split == "validation"], pid)
        base = sc.weights_from_config(matching_config)
        common = {"k": k, "gate_threshold": gate, "resamples": resamples}
        report: dict[str, Any] = {"counts": {"v4": label_counts(train, train_r, (V4_TRAIN,)),
                                             "v4+v5": label_counts(train, train_r, (V4_TRAIN, V5_TRAIN)),
                                             "v5": label_counts(train, train_r, (V5_TRAIN,))}}
        base_per, base_sum = evaluate(val, base, val_r, k=k, resamples=resamples, gate_threshold=gate)
        with stage("mq4", run.timings):
            brand = tr.refit_brand(train, train_r, val, val_r, base, train_source=V4_TRAIN,
                                   tune_sources=p4.TUNE_SOURCES, **common)
            per4, sum4 = evaluate(val, brand.weights, val_r, k=k, resamples=resamples, gate_threshold=gate)
            mq4 = p4.compare(base_per, per4, base_sum, sum4, resamples, rule=True)
            report["mq4"] = {"refit": refit_info(brand), "baseline": base_sum, "learned": sum4, **mq4}
        after4 = brand.weights if mq4["decision"]["adopt"] else base
        per_b, sum_b = (per4, sum4) if after4 is brand.weights else (base_per, base_sum)
        with stage("mq5", run.timings):
            report["mq5"] = {"base": "MQ4 learned" if after4 is brand.weights else "scoring-v2", "variants": {}}
            learned_by: dict[str, sc.Weights] = {}
            for name, sources in (("v4", (V4_TRAIN,)), ("v4+v5", (V4_TRAIN, V5_TRAIN))):
                fit = tr.refit_creator(train, train_r, val, val_r, after4, fixed=h.fixed_creator_features,
                                       train_sources=sources, tune_sources=p4.TUNE_SOURCES, **common)
                per5, sum5 = evaluate(val, fit.weights, val_r, k=k, resamples=resamples, gate_threshold=gate)
                learned_by[name] = fit.weights
                report["mq5"]["variants"][name] = {"refit": refit_info(fit), "learned": sum5,
                                                   **p4.compare(per_b, per5, sum_b, sum5, resamples, rule=True)}
            report["mq5"]["hand"] = sum_b
        with stage("circularity", run.timings):
            flagged = circular_pairs(val, V5_VALIDATION)
            clean_r = without(val_r, flagged, V5_VALIDATION)
            hand_per, hand_sum = evaluate(val, after4, clean_r, k=k, resamples=resamples, gate_threshold=gate)
            circ = {"flagged_v5_validation_pairs": len(flagged), "hand": hand_sum, "variants": {}}
            for name, weights in learned_by.items():
                per_c, sum_c = evaluate(val, weights, clean_r, k=k, resamples=resamples, gate_threshold=gate)
                circ["variants"][name] = {"learned": sum_c, **p4.compare(hand_per, per_c, hand_sum, sum_c, resamples,
                                                                        rule=True)}
            report["circularity"] = circ
        with stage("diagnosis", run.timings):
            from app.ml.training.matching_experiment.diagnostics import decomposition

            hand_rows = sc.rescore(val, after4, gate_threshold=gate)
            report["combined_decomposition"] = {
                name: decomposition(hand_rows, sc.rescore(val, w, gate_threshold=gate), val_r,
                                    ("pairs-v4-ai-val", V5_VALIDATION), k, resamples)
                for name, w in learned_by.items()}
        with stage("gate", run.timings):
            candidates = {"hand": after4, **{f"learned {n}": w for n, w in learned_by.items()}}
            report["gate_recheck"] = {name: gate_sweep(sc.rescore(val, w, gate_threshold=gate), val_r, p4.sl.SOURCES,
                                                       h.gate_thresholds) for name, w in candidates.items()}
        (run.folder / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True, default=str) + "\n")
        run.metrics = {"mq4": mq4["decision"], "mq5_v4": report["mq5"]["variants"]["v4"]["decision"],
                       "mq5_v4+v5": report["mq5"]["variants"]["v4+v5"]["decision"]}
        run.outputs = [run.folder / "report.json"]
    return run.folder
