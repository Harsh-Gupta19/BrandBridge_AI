"""Phase 7 / MQ8 run folder: every descriptive study on the validation caches and the facts pass, in one
report (files only; the database is read by the facts and creator-document runs before this)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.ml.training.matching_experiment import creator_documents as cd
from app.ml.training.matching_experiment import phase7 as p7
from app.ml.training.matching_experiment import rater_bias as rb
from app.ml.training.matching_experiment import scoring as sc
from app.ml.training.matching_experiment import stage_timings as st


@dataclass(frozen=True)
class Phase7Inputs:
    """The run folders Phase 7 reads."""

    cache: Path  # features_off / old / new with R4 off (M36)
    r4: Mapping[str, Path]  # R4 mode -> features_cache run with old / new (validation)
    facts: Path
    documents: Path
    search_vectors: Path  # the M34 full-coverage run
    creator_content: Path
    judge_test: Path
    timing_runs: Sequence[Path]


def read(folder: Path, generation: str) -> list[dict[str, Any]]:
    """The validation rows of one generation's cache."""
    from app.ml.training.matching_experiment.features_cache import read_cache

    return [r for r in read_cache(Path(folder) / f"features_{generation}.parquet") if r["split"] == "validation"]


def documents_study(val: Sequence[Mapping[str, Any]], ratings: p7.Ratings, weights: sc.Weights, inputs: Phase7Inputs,
                    scale: Any, prior: float, config: Any, *, gate: float, k: int, resamples: int) -> dict[str, Any]:
    """M35: content_fit from each caption count's creator vectors vs the production count (which must
    reproduce the cached content_fit)."""
    from app.ml.training.matching_experiment.search_vectors import read_vectors

    full = read_vectors(Path(inputs.search_vectors) / "full")
    rows = {n: cd.with_profile_fit(val, cd.merged(full, read_vectors(Path(inputs.documents) / f"captions_{n}")),
                                   scale.low, scale.high, prior) for n in config.phase7.document_captions}
    production = config.phase7.production_captions
    check = cd.reproduction(val, rows[production])
    if check["max_abs_difference"] > 1e-6 or check["missing_flag_differs"]:
        raise RuntimeError("the production caption count does not reproduce the cached content_fit")
    base = sc.rescore(rows[production], weights, gate_threshold=gate)
    return {"reproduction": check,
            "missing_content_fit": {str(n): sum(bool(r["content_fit__missing"]) for r in v if r["scored"])
                                    for n, v in rows.items()},
            "variants": {str(n): p7.compare(base, sc.rescore(v, weights, gate_threshold=gate), ratings, k=k,
                                            resamples=resamples)
                         for n, v in rows.items() if n != production}}


def rescale_study(val: Sequence[Mapping[str, Any]], ratings: p7.Ratings, weights: sc.Weights, inputs: Phase7Inputs,
                  scale: Any, prior: float, config: Any, *, gate: float, k: int, resamples: int) -> dict[str, Any]:
    """Cosine rescale ranges from the observed percentiles vs production's 0.70-0.92 (content_fit, content off)."""
    from app.ml.training.matching_experiment.search_vectors import read_vectors

    vectors = read_vectors(Path(inputs.search_vectors) / "full")
    base_rows = cd.with_profile_fit(val, vectors, scale.low, scale.high, prior)
    check = cd.reproduction(val, base_rows)
    base = sc.rescore(base_rows, weights, gate_threshold=gate)
    out: dict[str, Any] = {"production": [scale.low, scale.high], "reproduction": check, "ranges": {}}
    for low_p, high_p in config.phase7.rescale_percentiles:
        q = cd.cosine_percentiles(val, vectors, (low_p, high_p))
        low, high = q[str(low_p)], q[str(high_p)]
        alt = sc.rescore(cd.with_profile_fit(val, vectors, low, high, prior), weights, gate_threshold=gate)
        out["ranges"][f"p{low_p:g}-p{high_p:g}"] = {"low": low, "high": high, "cosines": q["n"],
                                                    **p7.compare(base, alt, ratings, k=k, resamples=resamples)}
    return out


def sponsored_shares(folder: Path, generation: str, config: Any) -> dict[str, Any]:
    """{creator_pid: sponsored_share} of one generation's summaries."""
    from app.ml.training.matching_experiment.content_rebuild.creator_content import read_generation

    return {pid: summary.get("sponsored_share") for pid, (summary, _) in
            read_generation(Path(folder) / generation, config.creator_content).items()}


def run_folder(inputs: Phase7Inputs, labels: Any, test_rows: Sequence[Mapping[str, Any]], pid: Callable[[str], str],
               matching_config: Any, runs_root: Path, config: Any) -> Path:
    """Phase 7 in one run folder; returns it."""
    import json

    import pyarrow.parquet as pq

    from app.ml.training.matching_experiment.baselines import rated_ratings
    from app.ml.training.matching_experiment.features_cache import read_cache
    from app.ml.training.matching_experiment.runs import start_run
    from app.ml.training.matching_experiment.timing import stage

    h, p = config.harness, config.phase7
    k, resamples, gate = h.k, h.resamples_validation, matching_config.gate.creator_side_gate
    scale = matching_config.scoring.similarity_rescale
    prior = matching_config.scoring.missing_value_policy.default_prior
    weights = sc.weights_from_config(matching_config)
    hard = [r.code for r in matching_config.eligibility.rules.values() if r.mode == "hard"]
    files = [Path(inputs.cache) / f"features_{g}.parquet" for g in ("off", "old", "new")]
    files += [Path(d) / f"features_{g}.parquet" for d in inputs.r4.values() for g in ("old", "new")]
    files += [Path(inputs.facts) / "campaigns.parquet", Path(inputs.facts) / "missing.parquet"]
    with start_run(runs_root, "phase7", config, inputs=files) as run:
        report: dict[str, Any] = {}
        with stage("load", run.timings):
            all_off = [r for r in read_cache(Path(inputs.cache) / "features_off.parquet")
                       if r["split"] in ("train", "validation")]
            val = [r for r in all_off if r["split"] == "validation"]
            on = {g: read(inputs.cache, g) for g in ("old", "new")}
            ratings = rated_ratings(labels.rated, pid)
            campaigns = {r["campaign_id"]: r for r in pq.read_table(Path(inputs.facts) / "campaigns.parquet").to_pylist()}
            missing = pq.read_table(Path(inputs.facts) / "missing.parquet").to_pylist()
        regional = p7.regional_codes(h.language_map, "other_indian_languages_and_dialects")

        def language_slice(languages: str) -> str:
            return p7.language_group(languages, p.en_hi_languages, regional)

        common = {"gate": gate, "k": k, "resamples": resamples}
        with stage("ablations", run.timings):
            report["ablations"] = p7.ablations(val, ratings, weights, **common)
        with stage("thresholds", run.timings):
            report["gate"] = p7.gate_study(val, ratings, weights, gate=gate, alternative=p.gate_alternative, k=k,
                                           resamples=resamples)
            report["rescale"] = rescale_study(val, ratings, weights, inputs, scale, prior, config, **common)
            shares = {g: sponsored_shares(inputs.creator_content, g, config) for g in on}
            report["sponsored"] = p7.sponsored_study(on, shares, ratings, weights, tolerances=p.sponsored_tolerances,
                                                     production=p.production_sponsored_tolerance, **common)
        with stage("false_exclusions", run.timings):
            report["false_exclusions"] = p7.false_exclusions(all_off, ratings, p7.TRAIN_VAL_SOURCES, hard)
        with stage("slices", run.timings):
            base = sc.rescore(val, weights, gate_threshold=gate)
            report["slices"] = p7.slices(base, ratings, campaigns, language_slice, k=k, resamples=resamples)
        with stage("missingness", run.timings):
            report["missingness"] = {**p7.missing_rates(all_off, ratings, p7.TRAIN_VAL_SOURCES),
                                     "reasons": p7.missing_reasons(missing, ratings, p7.TRAIN_VAL_SOURCES),
                                     "facts_vs_cache": p7.missing_agreement(all_off, missing)}
        with stage("rank_movement", run.timings):
            report["rank_movement"] = p7.rank_movement(sc.rescore(on["old"], weights, gate_threshold=gate),
                                                       sc.rescore(on["new"], weights, gate_threshold=gate), k)
        with stage("r4", run.timings):
            modes = {m: {g: read(d, g) for g in ("old", "new")} for m, d in inputs.r4.items()}
            report["r4"] = p7.r4_study(on, modes, ratings, weights,
                                       lambda c: language_slice(campaigns[c]["languages"]), **common)
        with stage("documents", run.timings):
            report["documents"] = documents_study(val, ratings, weights, inputs, scale, prior, config, **common)
        with stage("rater_bias", run.timings):
            report["rater_bias"] = rb.report(test_rows, labels.rated, rb.sealed_judge(inputs.judge_test),
                                             "pairs-v1-human")
        report["timings"] = st.table([*inputs.timing_runs])
        (run.folder / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True, default=str) + "\n")
        run.metrics = {"sections": sorted(report)}
        run.outputs = [run.folder / "report.json"]
    return run.folder
