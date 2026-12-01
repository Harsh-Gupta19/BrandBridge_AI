"""Phase 8 (M59): the selection record and the one-time human test locked to it.

Record (built before the test; no test labels read): the selected configuration (M51, which equals
E5b-brand) and the descriptive candidates (LambdaMART v4 / v4 + v5 from M50, learned creator weights
v4 / v4 + v5 from M46). Each entry points to a file in the record's run folder (weights JSON or XGBoost
model JSON) with its SHA-256, its settings and a hash of its training data. LambdaMART models are recreated
by one deterministic fit at the recorded setting and must reproduce M50's validation summaries and gain
importances exactly; the creator weights come from the Phase 5 report and must reproduce M46 exactly.

Test (only after the owner's approval): refuses unless the record's SHA-256 is the approved one, every
listed file matches its hash and no earlier test run exists; reads the human test labels only after those
checks; scores only what the record lists; checks the selected configuration and the noise ceiling against
M38 before writing the report. Every candidate result is descriptive and does not change the selection.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from app.ml.evaluation import metrics as hm
from app.ml.training.matching_experiment import baselines as bl
from app.ml.training.matching_experiment import metrics as mx
from app.ml.training.matching_experiment import ranker as rk
from app.ml.training.matching_experiment import scoring as sc

RECORD_NAME = "matching_selection_record_v1"
SELECTED = "M51 (= E5b-brand)"
WORDING = "descriptive; does not change the selection"
RANK = {"gate": True, "rules": True}  # ineligible pairs last, then below-gate pairs (M38)
CACHE_FILE, REPORT_FILE = "features_off.parquet", "report.json"


class RecordError(ValueError):
    """The record, a file it lists, or a reproduction check does not match."""


def canonical_sha(doc: Any) -> str:
    """SHA-256 of a JSON document's canonical form (sorted keys, no whitespace)."""
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def arrays_sha(*arrays: np.ndarray) -> str:
    """SHA-256 over the shapes, dtypes and bytes of the arrays (the training matrix, labels and groups)."""
    digest = hashlib.sha256()
    for a in arrays:
        digest.update(f"{a.shape}|{a.dtype}|".encode())
        digest.update(np.ascontiguousarray(a).tobytes())
    return digest.hexdigest()


def file_sha(path: Path) -> str:
    """SHA-256 of a file's bytes."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require_equal(what: str, got: Any, expected: Any) -> None:
    """Refuse when a reproduction differs from the recorded result."""
    if got != expected:
        raise RecordError(f"{what} does not reproduce the recorded result")


# ---------------------------------------------------------------- record (no test labels)


def write_weights(path: Path, weights: sc.Weights) -> dict[str, Any]:
    """Write brand and creator weights as JSON; returns the file reference (name and SHA-256)."""
    path.write_text(json.dumps({"brand": weights.brand, "creator": weights.creator}, indent=2, sort_keys=True) + "\n")
    return {"name": path.name, "sha256": file_sha(path)}


def read_weights(path: Path) -> sc.Weights:
    """Weights from a JSON file written by `write_weights`."""
    doc = json.loads(Path(path).read_text())
    return sc.Weights(doc["brand"], doc["creator"])


def save_model(path: Path, model: Any) -> dict[str, Any]:
    """Save an XGBoost model as JSON; returns the file reference."""
    model.save_model(str(path))
    return {"name": path.name, "sha256": file_sha(path)}


def load_model(path: Path) -> Any:
    """An XGBRanker loaded from a saved model file (refused next to torch without one OpenMP thread)."""
    rk.check_openmp()
    from xgboost import XGBRanker

    model = XGBRanker()
    model.load_model(str(path))
    return model


def slug(name: str) -> str:
    """A file-name form of an entry name."""
    return "".join(ch if ch.isalnum() else "_" for ch in name.lower()).strip("_")


def selected_entry(folder: Path, weights: sc.Weights, scoring: Mapping[str, str], gate: float,
                   reference: Any) -> dict[str, Any]:
    """The selected configuration (M51 = E5b-brand): scoring-v2 weights, harmonic, gate."""
    return {"name": SELECTED, "kind": "weights", "file": write_weights(folder / "selected_weights.json", weights),
            "settings": {"brand": "scoring-v2", "creator": "hand (scoring-v2)", "combination": "harmonic",
                         "gate": gate, "content": "off", "category_fit": "profile categories",
                         "scoring_config": dict(scoring)},
            "training": {"note": "logistic regression on v4 by the matching team (scoring-v2); not refit here"},
            "validation_reference": reference}


def creator_entry(folder: Path, name: str, variant: Mapping[str, Any], train_rows: Sequence[Mapping[str, Any]],
                  train_ratings: Mapping[tuple[str, str, str], mx.Rating], sources: Sequence[str], gate: float,
                  reproduced: Any) -> dict[str, Any]:
    """A learned-creator-weights candidate (M46): the Phase 5 weights, reproduced on validation."""
    from app.ml.training.matching_experiment.training import trainer_rows

    weights = sc.Weights(variant["refit"]["brand"], variant["refit"]["creator"])
    require_equal(name, reproduced(weights), variant["learned"])
    data = trainer_rows(train_rows, train_ratings, sources)
    return {"name": name, "kind": "weights", "file": write_weights(folder / f"{slug(name)}.json", weights),
            "settings": {"brand": "scoring-v2", "creator": "learned (M46)", "l2": variant["refit"]["l2"],
                         "combination": "harmonic", "gate": gate},
            "training": {"sources": list(sources), "rows": len(data), "sha256": canonical_sha(data)},
            "validation_reference": variant["learned"]["all"]["combined"]["ndcg_mutual"]}


def lambdamart_entry(folder: Path, name: str, recorded: Mapping[str, Any], result: Mapping[str, Any],
                     train_rows: Sequence[Mapping[str, Any]], train_ratings: Mapping[tuple[str, str, str], mx.Rating],
                     sources: Sequence[str], seed: int, gate: float, reproduced: Callable[[Any], Any],
                     base_val: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """A LambdaMART candidate (M50): one deterministic fit at the recorded setting, reproduced exactly on
    validation (summaries and gain importances), saved and checked to predict the same after reloading."""
    s = recorded["setting"]
    setting = rk.Setting(s["max_depth"], s["n_estimators"], s["learning_rate"])
    x, y, qid, groups = rk.training_set(train_rows, train_ratings, sources)
    model = rk.fit(x, y, qid, setting, seed)
    require_equal(f"{name} importances", rk.importances(model), recorded["importances"])
    require_equal(f"{name} validation", reproduced(model), result["b"])
    ref = save_model(folder / f"{slug(name)}.json", model)
    probe = np.array([rk.features(r) for r in base_val if r["scored"]], dtype=float)
    if not np.array_equal(model.predict(probe), load_model(folder / ref["name"]).predict(probe)):
        raise RecordError(f"{name}: the saved model predicts differently after reloading")
    return {"name": name, "kind": "lambdamart", "file": ref,
            "settings": {**s, "seed": seed, "objective": "rank:ndcg", "tree_method": "exact", "n_jobs": 1,
                         "columns": list(rk.COLUMNS), "score_on": "selected configuration's rows (gate and exclusions kept)",
                         "gate": gate},
            "training": {"sources": list(sources), "rows": int(len(y)), "groups": groups, "sha256": arrays_sha(x, y, qid)},
            "validation_reference": result["b"]["all"]["combined"]["ndcg_mutual"]}


def record_doc(run: str, inputs: Mapping[str, Any], selected: Mapping[str, Any],
               candidates: Sequence[Mapping[str, Any]], protocol: Mapping[str, Any]) -> dict[str, Any]:
    """The selection record (aggregates, settings and hashes only)."""
    return {"record": RECORD_NAME, "decision": "M59", "record_run": run, "inputs": dict(inputs),
            "protocol": dict(protocol), "selected": dict(selected), "candidates": [dict(c) for c in candidates],
            "note": ("The selected configuration equals E5b-brand, so selected minus E5b-brand is 0 by construction. "
                     f"Candidates are scored against E5b-brand and are {WORDING}.")}


def protocol(config: Any) -> dict[str, Any]:
    """What the test computes (M59 item 4)."""
    h, p = config.harness, config.phase8
    return {"k": h.k, "resamples": h.resamples_test, "views": list(mx.VIEWS), "rank": RANK,
            "targets": list(mx.TARGETS), "test_sources": ["pairs-v1-human (averaged)", "pairs-v2-human-adj (overrides)"],
            "single_rater_source": p.single_rater_source, "noise_ceiling_mutual": p.noise_ceiling_mutual,
            "baseline": p.baseline, "wording": WORDING}


def build_record(rows: Sequence[Mapping[str, Any]], train_ratings: Mapping[tuple[str, str, str], mx.Rating],
                 val_ratings: Mapping[tuple[str, str, str], mx.Rating], matching_config: Any, config: Any,
                 runs_root: Path, scoring: Mapping[str, str], folder: Path) -> dict[str, Any]:
    """Write every entry's file into `folder` and return the record (validation only; no test labels)."""
    from app.ml.training.matching_experiment import phase6 as p6

    h, p = config.harness, config.phase8
    gate = matching_config.gate.creator_side_gate
    train = [r for r in rows if r["split"] == "train"]
    val = [r for r in rows if r["split"] == "validation"]
    weights = sc.weights_from_config(matching_config)
    base_val = sc.rescore(val, weights, gate_threshold=gate)
    r5 = json.loads((runs_root / p.phase5_run / REPORT_FILE).read_text())
    r6 = json.loads((runs_root / p.phase6_run / REPORT_FILE).read_text())

    def summaries(scored: Sequence[Mapping[str, Any]]) -> Any:
        return p6.evaluate(scored, val_ratings, k=h.k, resamples=h.resamples_validation)[1]

    require_equal("the selected configuration", summaries(base_val), r6["mq7"]["results"]["LambdaMART v4"]["a"])
    selected = selected_entry(folder, weights, scoring, gate, r6["mq7"]["results"]["LambdaMART v4"]["a"]["all"]["combined"]["ndcg_mutual"])
    candidates = [lambdamart_entry(folder, name, r6["mq7"]["lambdamart"][name], r6["mq7"]["results"][name], train,
                                   train_ratings, sources, h.ranker_seed, gate,
                                   lambda m: summaries(rk.scored_rows(base_val, m)), base_val)
                  for name, sources in p.lambdamart]
    variant_sources = {"v4": p.lambdamart[0][1], "v4+v5": p.lambdamart[1][1]}
    candidates += [creator_entry(folder, name, r5["mq5"]["variants"][key], train, train_ratings, variant_sources[key],
                                 gate, lambda w: summaries(sc.rescore(val, w, gate_threshold=gate)))
                   for name, key in p.creator_weights]
    inputs = {"features_cache": {"run": p.cache_run, "name": CACHE_FILE, "sha256": file_sha(runs_root / p.cache_run / CACHE_FILE)},
              "labels": {"name": Path(h.labels_file).name, "sha256": h.labels_sha256},
              "scoring_config": dict(scoring),
              "baselines_report": {"run": p.baselines_run, "name": REPORT_FILE,
                                   "sha256": file_sha(runs_root / p.baselines_run / REPORT_FILE)},
              "phase5_report": {"run": p.phase5_run, "name": REPORT_FILE, "sha256": file_sha(runs_root / p.phase5_run / REPORT_FILE)},
              "phase6_report": {"run": p.phase6_run, "name": REPORT_FILE, "sha256": file_sha(runs_root / p.phase6_run / REPORT_FILE)}}
    return record_doc(folder.name, inputs, selected, candidates, protocol(config))


# ---------------------------------------------------------------- the locked test


def load_record(path: Path, approved_sha256: str) -> dict[str, Any]:
    """The record, refused unless its bytes hash to the approved SHA-256."""
    if file_sha(path) != approved_sha256:
        raise RecordError("the selection record differs from the approved one")
    return json.loads(Path(path).read_text())


def entries(record: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The selected configuration, then the candidates, as the record lists them."""
    return [dict(record["selected"]), *(dict(c) for c in record["candidates"])]


def verify_files(record: Mapping[str, Any], runs_root: Path, repo_root: Path) -> None:
    """Refuse unless every file the record lists matches its SHA-256."""
    refs = [dict(e["file"], run=record["record_run"]) for e in entries(record)]
    refs += [v for k, v in record["inputs"].items() if k not in ("labels", "scoring_config")]
    for ref in refs:
        if file_sha(runs_root / ref["run"] / ref["name"]) != ref["sha256"]:
            raise RecordError(f"{ref['name']} in {ref['run']} differs from the record")
    scoring = record["inputs"]["scoring_config"]
    if file_sha(repo_root / scoring["path"]) != scoring["sha256"]:
        raise RecordError("the scoring config differs from the record")


def refuse_second_test(runs_root: Path, kind: str) -> None:
    """The human test is scored once: refuse when any earlier test run folder exists."""
    if any(Path(runs_root).glob(f"{kind}_*")):
        raise RecordError("a Phase 8 test run already exists; the test is scored only once")


def entry_rows(entry: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], selected_rows: Sequence[Mapping[str, Any]],
               folder: Path, gate: float) -> list[dict[str, Any]]:
    """The test rows scored by one record entry (LambdaMART re-orders the selected configuration's rows)."""
    path = Path(folder) / entry["file"]["name"]
    if entry["kind"] == "weights":
        return sc.rescore(rows, read_weights(path), gate_threshold=gate)
    if entry["kind"] == "lambdamart":
        return rk.scored_rows(selected_rows, load_model(path))
    raise RecordError(f"unknown entry kind {entry['kind']!r}")


def single_rater_campaigns(rows: Sequence[Mapping[str, Any]], pairs: Mapping[str, Sequence[tuple[str, mx.Rating, mx.Rating]]],
                           pid: Callable[[str], str], view: str, k: int) -> dict[str, dict[str, float | None]]:
    """Per campaign: NDCG@k (brand / creator / mutual) and mismatch@k of the ranking against the first and the
    second rater's ratings of the double-rated pairs, averaged (M38's single-rater scale), in one view."""
    by_key = {(r["campaign_id"], r["creator_pid"]): r for r in rows if mx.in_view(r, view)}
    out: dict[str, dict[str, float | None]] = {}
    for campaign, items in pairs.items():
        present = [(by_key[(campaign, pid(c))], x, y) for c, x, y in items if (campaign, pid(c)) in by_key]
        if not present:
            continue
        ranked = sorted(present, key=lambda it: mx.rank_key(it[0], **RANK))
        values: dict[str, list[float | None]] = {t: [] for t in mx.TARGETS}
        for rater in (1, 2):
            gains = [it[rater] for it in ranked]
            values["ndcg_brand"].append(hm.ndcg_at_k([g.brand for g in gains], k))
            values["ndcg_creator"].append(hm.ndcg_at_k([g.creator for g in gains], k))
            values["ndcg_mutual"].append(hm.ndcg_at_k([g.mutual for g in gains], k))
            values["mismatch"].append(hm.mismatch_at_k([g.brand for g in gains], [g.creator for g in gains], k))
        out[campaign] = {t: bl.mean_defined(v) for t, v in values.items()}
    return out


def summarise_targets(per: Mapping[str, Mapping[str, float | None]], resamples: int) -> dict[str, Any]:
    """Bootstrap mean and CI per target, with the count of campaigns where it is undefined."""
    out: dict[str, Any] = {"campaigns": len(per)}
    for t in mx.TARGETS:
        values = {c: v[t] for c, v in per.items()}
        out[t] = hm.bootstrap(values, resamples=resamples).as_dict()
        out[f"{t}_undefined"] = sum(v is None for v in values.values())
    return out


def paired_targets(a: Mapping[str, Mapping[str, Any]], b: Mapping[str, Mapping[str, Any]], resamples: int) -> dict[str, Any]:
    """B - A per target, paired on shared campaign resamples."""
    return {t: mx.paired(a, b, t, resamples) for t in mx.TARGETS}


def evaluate_entry(scored: Sequence[Mapping[str, Any]], ratings: Mapping[tuple[str, str, str], mx.Rating],
                   pairs: Mapping[str, Sequence[tuple[str, mx.Rating, mx.Rating]]], pid: Callable[[str], str],
                   k: int) -> dict[str, dict[str, Any]]:
    """Per view: per-campaign metrics against the averaged ratings and on the single-rater scale."""
    labelled = bl.as_test_source(scored, ratings)
    return {view: {"averaged": mx.per_campaign(labelled, ratings, (bl.TEST_SOURCE,), view, k, **RANK),
                   "single_rater": single_rater_campaigns(scored, pairs, pid, view, k)} for view in mx.VIEWS}


def test_report(scored: Mapping[str, Sequence[Mapping[str, Any]]], ratings: Mapping[tuple[str, str, str], mx.Rating],
                pairs: Mapping[str, Sequence[tuple[str, mx.Rating, mx.Rating]]], pid: Callable[[str], str], *,
                baseline: str, k: int, resamples: int) -> dict[str, Any]:
    """Summaries per entry and view (averaged and single-rater), and each candidate minus the baseline."""
    per = {name: evaluate_entry(rows, ratings, pairs, pid, k) for name, rows in scored.items()}
    report: dict[str, Any] = {}
    for name, views in per.items():
        labelled = bl.as_test_source(scored[name], ratings)
        report[name] = {view: {
            "averaged": mx.summarise(v["averaged"], k, resamples) | mx.side_summary(labelled, ratings, (bl.TEST_SOURCE,), view),
            "single_rater": summarise_targets(v["single_rater"], resamples)} for view, v in views.items()}
        if name != baseline:
            report[name]["minus_baseline"] = {view: {
                "averaged": paired_targets(per[baseline][view]["averaged"], v["averaged"], resamples),
                "single_rater": paired_targets(per[baseline][view]["single_rater"], v["single_rater"], resamples)}
                for view, v in views.items()}
    return report


def check_against_m38(report: Mapping[str, Any], selected: str, ceiling: Mapping[str, Any],
                      m38: Mapping[str, Any]) -> dict[str, bool]:
    """The selected configuration (= E5b-brand) and the noise ceiling must equal M38's reproduction."""
    sel = report[selected]["all"]
    checks = {"averaged_equals_m38": sel["averaged"] == m38["test"]["E5b-brand"],
              "single_rater_equals_m38": all(sel["single_rater"][t] == m38["single_rater"]["E5b-brand"][t]
                                             for t in bl.NDCG_TARGETS),
              "noise_ceiling_equals_m38": all(ceiling[t] == m38["noise_ceiling"][t] for t in bl.NDCG_TARGETS)}
    if not all(checks.values()):
        raise RecordError(f"the test setup differs from M38: {checks}")
    return checks


def run_test(record_path: Path, approved_sha256: str, runs_root: Path, repo_root: Path, config: Any,
             load_rows: Callable[[], list[dict[str, Any]]], load_test_labels: Callable[[], list[dict[str, Any]]],
             pid: Callable[[str], str], gate: float) -> Path:
    """The one-time test. Every check runs before `load_test_labels` is called; returns the run folder."""
    from app.ml.training.matching_experiment.runs import start_run

    p, h = config.phase8, config.harness
    record = load_record(record_path, approved_sha256)
    verify_files(record, runs_root, repo_root)
    refuse_second_test(runs_root, p.test_kind)
    record_folder = Path(runs_root) / record["record_run"]
    with start_run(runs_root, p.test_kind, config, inputs=[record_path]) as run:
        rows = [r for r in load_rows() if r["split"] == "test"]
        test_labels = load_test_labels()
        ratings = bl.test_ratings(test_labels, pid)
        pairs, basis = bl.double_rated(test_labels)
        listed = entries(record)
        selected_rows = entry_rows(listed[0], rows, rows, record_folder, gate)
        scored = {e["name"]: entry_rows(e, rows, selected_rows, record_folder, gate) for e in listed}
        report = test_report(scored, ratings, pairs, pid, baseline=SELECTED, k=h.k, resamples=h.resamples_test)
        ceiling = bl.noise_ceiling(pairs, h.k, h.resamples_test)
        m38 = json.loads((Path(runs_root) / record["inputs"]["baselines_report"]["run"] / REPORT_FILE).read_text())
        doc = {"record_sha256": approved_sha256, "wording": WORDING, "entries": report,
               "checks": check_against_m38(report, SELECTED, ceiling, m38),
               "noise_ceiling": {"basis": basis, **ceiling},
               "random": {"averaged": bl.random_report(bl.as_test_source(rows, ratings), ratings, {"test": (bl.TEST_SOURCE,)},
                                                       mx.VIEWS, h.resamples_test, h.k)["test"],
                          "single_rater": bl.single_rater(None, pairs, pid, h.k, h.resamples_test)},
               "labelled_pairs": len(ratings), "scored_pairs": sum(r["scored"] for r in bl.as_test_source(rows, ratings))}
        (run.folder / REPORT_FILE).write_text(json.dumps(doc, indent=2, sort_keys=True, default=str) + "\n")
        run.metrics = {"record_sha256": approved_sha256, "entries": sorted(report)}
        run.outputs = [run.folder / REPORT_FILE]
    return run.folder
