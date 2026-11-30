"""Phase 4 (content signals, validation only): cosine distributions, MQ1 (content off vs on, scoring-v2 frozen)
and MQ2 (generations with the brand side refit by the existing trainer), with the pre-registered rule."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from app.ml.training.matching_experiment import cosines as cs
from app.ml.training.matching_experiment import metrics as mx
from app.ml.training.matching_experiment import scoring as sc
from app.ml.training.matching_experiment import selection as sl
from app.ml.training.matching_experiment import training as tr

VALIDATION_SOURCES = ("pairs-v4-ai-val", "pairs-v5-ai-val")
TRAIN_SOURCE = "pairs-v4-ai-train"
TUNE_SOURCES = ("pairs-v4-ai-val",)


def split_rows(rows: Sequence[Mapping[str, Any]], split: str) -> list[Mapping[str, Any]]:
    """The cache rows of one split."""
    return [r for r in rows if r["split"] == split]


def labelled(rows: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], mx.Rating],
             sources: Sequence[str]) -> list[tuple[Mapping[str, Any], mx.Rating]]:
    """(row, rating) of every row labelled by one of the sources."""
    out = []
    for r in rows:
        for s in (r["label_sources"] or "").split(";"):
            rating = ratings.get((r["campaign_id"], r["creator_pid"], s))
            if s in sources and rating is not None:
                out.append((r, rating))
    return out


def cosine_report(pairs: Sequence[tuple[Mapping[str, Any], mx.Rating]], vectors: Mapping[tuple[str, str], Any],
                  centroids: Mapping[str, Mapping[str, Sequence[Any]]], low: float, high: float) -> dict[str, Any]:
    """Profile and best-cluster cosine distributions, mutual positives vs negatives, per generation."""
    def vec(kind: str, key: str) -> Any:
        found = vectors.get((kind, key))
        return None if found is None else found[0]

    groups: dict[str, dict[str, list[float]]] = {"profile": {"positive": [], "negative": []},
                                                 **{f"best_cluster:{g}": {"positive": [], "negative": []}
                                                    for g in centroids}}
    for row, rating in pairs:
        side = "positive" if rating.mutual >= mx.m.POSITIVE else "negative"
        campaign = vec("campaign", row["campaign_id"])
        value = cs.cosine(vec("creator", row["creator_pid"]), campaign)
        if value is not None:
            groups["profile"][side].append(value)
        for g, by_creator in centroids.items():
            best = cs.best_cluster_cosine(by_creator.get(row["creator_pid"], ()), campaign)
            if best is not None:
                groups[f"best_cluster:{g}"][side].append(best)
    return {name: cs.grouped({**parts, "all": parts["positive"] + parts["negative"]}, low, high)
            for name, parts in groups.items()}


def evaluate_views(rows: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], mx.Rating], k: int
                   ) -> dict[str, dict[str, dict[str, dict[str, Any]]]]:
    """{view: {source set: per-campaign metrics}}."""
    return {view: sl.per_source(rows, ratings, view, k) for view in mx.VIEWS}


def summaries(per: Mapping[str, Any], k: int, resamples: int) -> dict[str, Any]:
    """{view: {source set: summary}}."""
    return {view: sl.summary(p, k, resamples) for view, p in per.items()}


def compare(per_a: Mapping[str, Any], per_b: Mapping[str, Any], sum_a: Mapping[str, Any], sum_b: Mapping[str, Any],
            resamples: int, rule: bool) -> dict[str, Any]:
    """Paired B - A differences in every view; the selection rule on the all-creator view when `rule`."""
    diffs = {view: sl.differences(per_a[view], per_b[view], resamples) for view in mx.VIEWS}
    out: dict[str, Any] = {"differences": diffs}
    if rule:
        out["decision"] = sl.decide(diffs["all"], sum_a["all"], sum_b["all"], main=sl.PRIMARY_SET)
        out["decision_stratified"] = sl.decide(diffs["all"], sum_a["all"], sum_b["all"], main=sl.STRATIFIED)
    return out


def mq1(caches: Mapping[str, Sequence[Mapping[str, Any]]], ratings: Mapping[tuple[str, str, str], mx.Rating],
        weights: sc.Weights, *, k: int, resamples: int, gate_threshold: float) -> dict[str, Any]:
    """Content off vs on (OLD, NEW) with the scoring-v2 weights frozen (descriptive)."""
    per = {g: evaluate_views(sc.rescore(split_rows(caches[g], "validation"), weights, gate_threshold=gate_threshold),
                             ratings, k) for g in ("off", "old", "new")}
    sums = {g: summaries(p, k, resamples) for g, p in per.items()}
    return {"summaries": sums,
            "on_minus_off": {g: compare(per["off"], per[g], sums["off"], sums[g], resamples, rule=False)
                             for g in ("old", "new")}}


def mq2(caches: Mapping[str, Sequence[Mapping[str, Any]]], train_ratings: Mapping[tuple[str, str, str], mx.Rating],
        val_ratings: Mapping[tuple[str, str, str], mx.Rating], base: sc.Weights, *, k: int, resamples: int,
        gate_threshold: float) -> dict[str, Any]:
    """Each generation with its brand side refit; NEW vs OLD by the rule; ORACLE and NEW-on-gold as references."""
    per, sums, refits = {}, {}, {}
    for g in ("old", "new", "oracle", "new_on_gold"):
        refit = tr.refit_brand(split_rows(caches[g], "train"), train_ratings, split_rows(caches[g], "validation"),
                               val_ratings, base, train_source=TRAIN_SOURCE, tune_sources=TUNE_SOURCES, k=k,
                               gate_threshold=gate_threshold, resamples=resamples)
        refits[g] = {"l2": refit.l2, "mode": refit.mode, "grid": refit.grid, "n_rows": refit.n_rows,
                     "positives": refit.positives, "brand_weights": refit.weights.brand}
        rescored = sc.rescore(split_rows(caches[g], "validation"), refit.weights, gate_threshold=gate_threshold)
        per[g] = evaluate_views(rescored, val_ratings, k)
        sums[g] = summaries(per[g], k, resamples)
    return {"refits": refits, "summaries": sums,
            "new_vs_old": compare(per["old"], per["new"], sums["old"], sums["new"], resamples, rule=True),
            "oracle_vs_new": compare(per["new"], per["oracle"], sums["new"], sums["oracle"], resamples, rule=False),
            "new_on_gold_vs_oracle": compare(per["oracle"], per["new_on_gold"], sums["oracle"], sums["new_on_gold"],
                                             resamples, rule=False)}


def centroids_by_creator(folder: Path, creator_content_config: Any) -> dict[str, list[np.ndarray]]:
    """{creator_pid: [centroid, ...]} of a written generation."""
    from app.ml.training.matching_experiment.content_rebuild.creator_content import read_generation

    return {pid: [c.embedding for c in clusters] for pid, (_, clusters) in read_generation(folder, creator_content_config).items()}


def run_folder(cache_dirs: Sequence[Path], creator_content: Path, search_vectors: Path, labels: Any,
               pid: Callable[[str], str], matching_config: Any, runs_root: Path, config: Any) -> Path:
    """Step 0, MQ1 and MQ2 in one run folder; returns it."""
    import json

    from app.ml.training.matching_experiment.baselines import rated_ratings
    from app.ml.training.matching_experiment.features_cache import read_cache
    from app.ml.training.matching_experiment.runs import start_run
    from app.ml.training.matching_experiment.search_vectors import read_vectors
    from app.ml.training.matching_experiment.timing import stage

    h = config.harness
    files = {p.stem.removeprefix("features_"): p for d in cache_dirs for p in sorted(Path(d).glob("features_*.parquet"))}
    with start_run(runs_root, "phase4", config, inputs=list(files.values())) as run:
        with stage("load", run.timings):
            caches = {g: read_cache(p) for g, p in files.items()}
            val_ratings = rated_ratings([r for r in labels.rated if r.split == "validation"], pid)
            train_ratings = rated_ratings([r for r in labels.rated if r.split == "train"], pid)
        scale = matching_config.scoring.similarity_rescale
        base = sc.weights_from_config(matching_config)
        gate = matching_config.gate.creator_side_gate
        with stage("cosines", run.timings):
            pairs = labelled(split_rows(caches["off"], "validation"), val_ratings, VALIDATION_SOURCES)
            centroids = {g: centroids_by_creator(Path(creator_content) / g, config.creator_content)
                         for g in ("old", "new", "oracle")}
            cos = cosine_report(pairs, read_vectors(Path(search_vectors) / "full"), centroids, scale.low, scale.high)
        with stage("mq1", run.timings):
            q1 = mq1(caches, val_ratings, base, k=h.k, resamples=h.resamples_validation, gate_threshold=gate)
        with stage("mq2", run.timings):
            q2 = mq2(caches, train_ratings, val_ratings, base, k=h.k, resamples=h.resamples_validation,
                     gate_threshold=gate)
        report = {"rescale": {"low": scale.low, "high": scale.high}, "cosines": cos, "mq1": q1, "mq2": q2,
                  "files": {g: str(p.name) for g, p in files.items()}}
        (run.folder / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True, default=str) + "\n")
        run.metrics = {"mq2_decision": q2["new_vs_old"]["decision"]}
        run.outputs = [run.folder / "report.json"]
    return run.folder


CATEGORY_VARIANTS = ("profile", "summary", "mix")


def with_category(rows: Sequence[Mapping[str, Any]], summary_fit: Mapping[tuple[str, str], tuple[float, bool]],
                  variant: str) -> list[dict[str, Any]]:
    """Rows with category_fit from the profile (as cached), the content summary, or the larger of the two
    (missing only when both are missing). Rows without a summary value keep the profile value."""
    out = []
    for r in rows:
        new = dict(r)
        found = summary_fit.get((r["campaign_id"], r["creator_pid"]))
        if r["scored"] and found is not None and variant != "profile":
            s_value, s_missing = found
            p_value, p_missing = r["category_fit__value"], r["category_fit__missing"]
            if variant == "summary":
                new["category_fit__value"], new["category_fit__missing"] = s_value, s_missing
            else:
                defined = [v for v, miss in ((p_value, p_missing), (s_value, s_missing)) if not miss]
                new["category_fit__value"] = max(defined) if defined else p_value
                new["category_fit__missing"] = not defined
            new["category_fit__confidence"] = 0.0 if new["category_fit__missing"] else 1.0
        out.append(new)
    return out


def mq3(rows: Sequence[Mapping[str, Any]], summary_fit: Mapping[tuple[str, str], tuple[float, bool]],
        train_ratings: Mapping[tuple[str, str, str], mx.Rating], val_ratings: Mapping[tuple[str, str, str], mx.Rating],
        base: sc.Weights, *, k: int, resamples: int, gate_threshold: float) -> dict[str, Any]:
    """category_fit variants on one generation, each with its brand side refit; summary and mix vs profile."""
    per, sums, refits = {}, {}, {}
    for variant in CATEGORY_VARIANTS:
        data = with_category(rows, summary_fit, variant)
        refit = tr.refit_brand(split_rows(data, "train"), train_ratings, split_rows(data, "validation"), val_ratings,
                               base, train_source=TRAIN_SOURCE, tune_sources=TUNE_SOURCES, k=k,
                               gate_threshold=gate_threshold, resamples=resamples)
        refits[variant] = {"l2": refit.l2, "mode": refit.mode, "grid": refit.grid, "brand_weights": refit.weights.brand}
        rescored = sc.rescore(split_rows(data, "validation"), refit.weights, gate_threshold=gate_threshold)
        per[variant] = evaluate_views(rescored, val_ratings, k)
        sums[variant] = summaries(per[variant], k, resamples)
    return {"refits": refits, "summaries": sums,
            **{f"{v}_vs_profile": compare(per["profile"], per[v], sums["profile"], sums[v], resamples, rule=True)
               for v in ("summary", "mix")}}


def run_folder_mq3(cache_dir: Path, generation: str, labels: Any, pid: Callable[[str], str], matching_config: Any,
                   runs_root: Path, config: Any) -> Path:
    """MQ3 on one generation's cache and its summary-based category_fit side file; returns the run folder."""
    import json

    import pyarrow.parquet as pq

    from app.ml.training.matching_experiment.baselines import rated_ratings
    from app.ml.training.matching_experiment.features_cache import read_cache
    from app.ml.training.matching_experiment.runs import start_run
    from app.ml.training.matching_experiment.timing import stage

    h = config.harness
    features, side = Path(cache_dir) / f"features_{generation}.parquet", Path(cache_dir) / f"category_{generation}.parquet"
    with start_run(runs_root, f"mq3_{generation}", config, inputs=[features, side]) as run:
        with stage("load", run.timings):
            rows = read_cache(features)
            table = pq.read_table(side).to_pydict()
            summary_fit = {(c, p): (v, m) for c, p, v, m in zip(table["campaign_id"], table["creator_pid"],
                                                                 table["category_fit_summary__value"],
                                                                 table["category_fit_summary__missing"], strict=True)}
            val_ratings = rated_ratings([r for r in labels.rated if r.split == "validation"], pid)
            train_ratings = rated_ratings([r for r in labels.rated if r.split == "train"], pid)
        coverage = {"scored_rows": sum(r["scored"] for r in rows), "summary_values": len(summary_fit),
                    "summary_missing": sum(m for _, m in summary_fit.values()),
                    "profile_missing": sum(bool(r["category_fit__missing"]) for r in rows if r["scored"])}
        with stage("mq3", run.timings):
            report = mq3(rows, summary_fit, train_ratings, val_ratings, sc.weights_from_config(matching_config),
                         k=h.k, resamples=h.resamples_validation, gate_threshold=matching_config.gate.creator_side_gate)
        report = {"generation": generation, "coverage": coverage, **report}
        (run.folder / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True, default=str) + "\n")
        run.metrics = {v: report[f"{v}_vs_profile"]["decision"] for v in ("summary", "mix")}
        run.outputs = [run.folder / "report.json"]
    return run.folder


def content_on_vs_off(caches: Mapping[str, Sequence[Mapping[str, Any]]], generation: str,
                      train_ratings: Mapping[tuple[str, str, str], mx.Rating],
                      val_ratings: Mapping[tuple[str, str, str], mx.Rating], base: sc.Weights, *, k: int,
                      resamples: int, gate_threshold: float) -> dict[str, Any]:
    """The selection rule on content on (one generation) vs content off, each with its brand side refit by
    the same trainer on the same rows (M43)."""
    per, sums, refits = {}, {}, {}
    for g in ("off", generation):
        refit = tr.refit_brand(split_rows(caches[g], "train"), train_ratings, split_rows(caches[g], "validation"),
                               val_ratings, base, train_source=TRAIN_SOURCE, tune_sources=TUNE_SOURCES, k=k,
                               gate_threshold=gate_threshold, resamples=resamples)
        refits[g] = {"l2": refit.l2, "mode": refit.mode, "grid": refit.grid, "n_rows": refit.n_rows,
                     "positives": refit.positives, "brand_weights": refit.weights.brand}
        rescored = sc.rescore(split_rows(caches[g], "validation"), refit.weights, gate_threshold=gate_threshold)
        per[g] = evaluate_views(rescored, val_ratings, k)
        sums[g] = summaries(per[g], k, resamples)
    return {"generation": generation, "refits": refits, "summaries": sums,
            "on_vs_off": compare(per["off"], per[generation], sums["off"], sums[generation], resamples, rule=True)}


def run_folder_on_off(cache_dirs: Sequence[Path], generation: str, labels: Any, pid: Callable[[str], str],
                      matching_config: Any, runs_root: Path, config: Any) -> Path:
    """M43 in one run folder (later cache folders override earlier ones); returns it."""
    import json

    from app.ml.training.matching_experiment.baselines import rated_ratings
    from app.ml.training.matching_experiment.features_cache import read_cache
    from app.ml.training.matching_experiment.runs import start_run
    from app.ml.training.matching_experiment.timing import stage

    h = config.harness
    files = {p.stem.removeprefix("features_"): p for d in cache_dirs for p in sorted(Path(d).glob("features_*.parquet"))}
    with start_run(runs_root, "on_off", config, inputs=[files["off"], files[generation]]) as run:
        with stage("load", run.timings):
            caches = {g: read_cache(files[g]) for g in ("off", generation)}
            val_ratings = rated_ratings([r for r in labels.rated if r.split == "validation"], pid)
            train_ratings = rated_ratings([r for r in labels.rated if r.split == "train"], pid)
        same_rows = [(r["split"], r["campaign_id"], r["creator_pid"], r["scored"]) for r in caches["off"]
                     if r["split"] in ("train", "validation")] == [
                     (r["split"], r["campaign_id"], r["creator_pid"], r["scored"]) for r in caches[generation]]
        with stage("compare", run.timings):
            report = content_on_vs_off(caches, generation, train_ratings, val_ratings,
                                       sc.weights_from_config(matching_config), k=h.k,
                                       resamples=h.resamples_validation,
                                       gate_threshold=matching_config.gate.creator_side_gate)
        report["same_rows_and_scored_pairs"] = same_rows
        (run.folder / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True, default=str) + "\n")
        run.metrics = {"decision": report["on_vs_off"]["decision"], "same_rows": same_rows}
        run.outputs = [run.folder / "report.json"]
    return run.folder
