"""Phase 3 baselines (content off): random order, E5 (scoring-v1) and E5b-brand (scoring-v2) on validation,
their reproduction on the human test (M20), and the human-vs-human noise ceiling.

All scores come from the content-off feature cache, re-scored with each configuration's weights (the two
configurations differ only in brand_side, so the cached features are the same). Test labels are read only
through `labels.load_test_rows_m20` and aggregated with the team's own `matching_evaluation.labels_for`.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from app.ml.evaluation import metrics as hm
from app.ml.training.matching_experiment import metrics as mx
from app.ml.training.matching_experiment import scoring as sc
from app.ml.training.matching_experiment.labels import RatedPair

TEST_SOURCE = "test-human"
VALIDATION_SOURCES = {"v4": ("pairs-v4-ai-val",), "v5": ("pairs-v5-ai-val",),
                      "combined": ("pairs-v4-ai-val", "pairs-v5-ai-val")}
NDCG_TARGETS = ("ndcg_brand", "ndcg_creator", "ndcg_mutual")


def rated_ratings(rated: Sequence[RatedPair], pid: Callable[[str], str]) -> dict[tuple[str, str, str], mx.Rating]:
    """{(campaign, creator_pid, source): Rating} for usable train / validation labels."""
    return {(r.campaign_id, pid(r.creator_id), r.label_source): mx.Rating(r.brand_rating, r.creator_rating)
            for r in rated}


def test_ratings(rows: Sequence[Mapping[str, Any]], pid: Callable[[str], str]) -> dict[tuple[str, str, str], mx.Rating]:
    """The harness's test labels (v1-human averaged, v2-human-adj overriding) keyed under one source."""
    from app.services.matching_evaluation import labels_for

    return {(str(lb.campaign_id), pid(str(lb.creator_id)), TEST_SOURCE): mx.Rating(lb.brand_rating, lb.creator_rating)
            for lb in labels_for(list(rows), "test")}


def as_test_source(rows: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], mx.Rating]) -> list[dict]:
    """Cache rows of the labelled test pairs, with their label source renamed to the harness's test set."""
    keys = {(c, p) for c, p, _ in ratings}
    return [dict(r, label_sources=TEST_SOURCE) for r in rows
            if r["split"] == "test" and (r["campaign_id"], r["creator_pid"]) in keys]


def variant_rows(rows: Sequence[Mapping[str, Any]], config: Any) -> list[dict[str, Any]]:
    """The cache rows re-scored with a matching configuration's weights, combination and gate."""
    return sc.rescore(rows, sc.weights_from_config(config), method=config.scoring.combine,
                      gate_threshold=config.gate.creator_side_gate)


def random_report(rows: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], mx.Rating],
                  source_sets: Mapping[str, Sequence[str]], views: Sequence[str], resamples: int, k: int) -> dict:
    """Expected NDCG@k of a random order, per source set and view, with bootstrap CIs."""
    out: dict[str, Any] = {}
    for name, sources in source_sets.items():
        out[name] = {}
        for view in views:
            per = mx.random_per_campaign(rows, ratings, sources, view, k)
            out[name][view] = {"campaigns": len(per), **{
                t: hm.bootstrap({c: v[t] for c, v in per.items()}, resamples=resamples).as_dict() for t in NDCG_TARGETS}}
    return out


def double_rated(rows: Sequence[Mapping[str, Any]]) -> tuple[dict[str, list[tuple[str, mx.Rating, mx.Rating]]], dict]:
    """campaign -> [(creator id, rating of the first rater, of the second)] for pairs-v1-human pairs with
    >= 2 raters. Raters are ordered by their pseudonym; a rater's first rating of a pair (file order) counts."""
    by_pair: dict[tuple[str, str], dict[str, mx.Rating]] = defaultdict(dict)
    repeats = 0
    for r in rows:
        if r["label_source"] != "pairs-v1-human":
            continue
        ratings = by_pair[(r["campaign_id"], r["creator_id"])]
        if r["rater"] in ratings:
            repeats += 1
            continue
        ratings[r["rater"]] = mx.Rating(r["brand_rating"], r["creator_rating"])
    out: dict[str, list[tuple[str, mx.Rating, mx.Rating]]] = defaultdict(list)
    more = 0
    for (campaign, creator), raters in sorted(by_pair.items()):
        if len(raters) >= 2:
            first, second = (raters[k] for k in sorted(raters)[:2])
            out[campaign].append((creator, first, second))
            more += len(raters) > 2
    return dict(out), {"pairs": sum(len(v) for v in out.values()), "campaigns": len(out),
                       "pairs_with_more_than_two_raters": more, "repeated_ratings_ignored": repeats}


def side(rating: mx.Rating, target: str) -> float:
    """The rating a target reads: brand, creator or mutual (the lower side)."""
    return {"ndcg_brand": rating.brand, "ndcg_creator": rating.creator, "ndcg_mutual": rating.mutual}[target]


def mean_defined(values: Sequence[float | None]) -> float | None:
    """Mean of the defined values (None when none is defined)."""
    kept = [v for v in values if v is not None]
    return sum(kept) / len(kept) if kept else None


def noise_ceiling(pairs: Mapping[str, Sequence[tuple[str, mx.Rating, mx.Rating]]], k: int, resamples: int) -> dict:
    """Human-vs-human NDCG@k: one rater's ratings rank the pairs and the other's are the gains, both ways,
    averaged per campaign (ties ordered at random, in expectation); bootstrap over campaigns."""
    report: dict[str, Any] = {}
    for target in NDCG_TARGETS:
        per: dict[str, float | None] = {}
        for campaign, items in pairs.items():
            a = [side(x, target) for _, x, _ in items]
            b = [side(y, target) for _, _, y in items]
            per[campaign] = mean_defined([mx.tie_aware_ndcg(a, b, k), mx.tie_aware_ndcg(b, a, k)])
        report[target] = hm.bootstrap(per, resamples=resamples).as_dict()
        report[f"{target}_undefined"] = sum(v is None for v in per.values())
    return report


def single_rater(rows: Sequence[Mapping[str, Any]] | None, pairs: Mapping[str, Sequence[tuple[str, mx.Rating, mx.Rating]]],
                 pid: Callable[[str], str], k: int, resamples: int, **rank: Any) -> dict:
    """NDCG@k of a ranking against each single rater's ratings of the double-rated pairs (first and second
    rater, averaged per campaign); `rows=None` gives the expected value of a random order."""
    by_key = {(r["campaign_id"], r["creator_pid"]): r for r in rows or ()}
    report: dict[str, Any] = {}
    for target in NDCG_TARGETS:
        per: dict[str, float | None] = {}
        for campaign, items in pairs.items():
            if rows is None:
                a = [side(x, target) for _, x, _ in items]
                b = [side(y, target) for _, _, y in items]
                per[campaign] = mean_defined([hm.random_ndcg_at_k(a, k), hm.random_ndcg_at_k(b, k)])
                continue
            present = [(by_key[(campaign, pid(c))], x, y) for c, x, y in items if (campaign, pid(c)) in by_key]
            ranked = sorted(present, key=lambda it: mx.rank_key(it[0], **rank))
            per[campaign] = mean_defined([hm.ndcg_at_k([side(x, target) for _, x, _ in ranked], k),
                                          hm.ndcg_at_k([side(y, target) for _, _, y in ranked], k)])
        report[target] = hm.bootstrap(per, resamples=resamples).as_dict()
        report[f"{target}_undefined"] = sum(v is None for v in per.values())
    return report


def run_folder(cache_dir: Any, labels: Any, test_rows: Sequence[Mapping[str, Any]], pid: Callable[[str], str],
               configs: Mapping[str, Any], runs_root: Any, config: Any, inputs: Sequence[Any] = ()) -> Any:
    """Validation baselines, the test reproduction (M20) and the noise ceiling, in one run folder."""
    import json
    from pathlib import Path

    from app.ml.training.matching_experiment.features_cache import read_cache
    from app.ml.training.matching_experiment.runs import start_run
    from app.ml.training.matching_experiment.timing import stage

    h = config.harness
    rank = {"gate": True, "rules": True}
    with start_run(runs_root, "baselines", config, inputs=[Path(cache_dir) / "features_off.parquet", *inputs]) as run:
        with stage("load", run.timings) as t:
            rows = read_cache(Path(cache_dir) / "features_off.parquet")
            t.items = len(rows)
        validation = [r for r in rows if r["split"] == "validation"]
        val_ratings = rated_ratings([r for r in labels.rated if r.split == "validation"], pid)
        t_ratings = test_ratings(test_rows, pid)
        t_rows = as_test_source(rows, t_ratings)
        report: dict[str, Any] = {
            "configs": {name: {"file": c.files["scoring"].file, "sha256": c.files["scoring"].sha256} for name, c in configs.items()},
            "validation": {"random": random_report(validation, val_ratings, VALIDATION_SOURCES, mx.VIEWS,
                                                   h.resamples_validation, h.k)},
            "test": {"labelled_pairs": len(t_ratings), "pairs_in_cache": len(t_rows),
                     "scored_in_cache": sum(r["scored"] for r in t_rows),
                     "random": random_report(t_rows, t_ratings, {"test": (TEST_SOURCE,)}, ("all",), h.resamples_test, h.k)}}
        per_test: dict[str, Any] = {}
        with stage("score", run.timings):
            for name, cfg in configs.items():
                val = variant_rows(validation, cfg)
                report["validation"][name] = mx.evaluate(val, val_ratings, VALIDATION_SOURCES, k=h.k,
                                                         resamples=h.resamples_validation, **rank)
                test = variant_rows(t_rows, cfg)
                per_test[name] = mx.per_campaign(test, t_ratings, (TEST_SOURCE,), "all", h.k, **rank)
                report["test"][name] = mx.summarise(per_test[name], h.k, h.resamples_test) | mx.side_summary(
                    test, t_ratings, (TEST_SOURCE,), "all")
        if {"E5", "E5b-brand"} <= set(per_test):
            report["test"]["E5b-brand_minus_E5"] = {t: mx.paired(per_test["E5"], per_test["E5b-brand"], t, h.resamples_test)
                                                    for t in NDCG_TARGETS}
        pairs, counts = double_rated(test_rows)
        report["noise_ceiling"] = {"basis": counts, **noise_ceiling(pairs, h.k, h.resamples_test)}
        test_cache = [r for r in rows if r["split"] == "test"]
        report["single_rater"] = {"basis": counts, "random": single_rater(None, pairs, pid, h.k, h.resamples_test),
                                  **{name: single_rater(variant_rows(test_cache, cfg), pairs, pid, h.k, h.resamples_test, **rank)
                                     for name, cfg in configs.items()}}
        (Path(run.folder) / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        run.metrics = report
        run.outputs = [Path(run.folder) / "report.json"]
    return run.folder
