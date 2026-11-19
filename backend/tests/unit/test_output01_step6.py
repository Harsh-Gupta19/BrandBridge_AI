"""Hand-checkable CPU reporting fixtures only; no real-data training or Test access."""

import copy
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from experiments.output_01.portable.brandbridge_output01.head_data import (
    prepare_targets,
    taxonomy_info,
)
from experiments.output_01.portable.brandbridge_output01.head_hierarchy import constrain
from experiments.output_01.portable.brandbridge_output01.val_bootstrap import bootstrap
from experiments.output_01.portable.brandbridge_output01.val_compare import (
    compare_reports,
    freeze_selected,
)
from experiments.output_01.portable.brandbridge_output01.val_io import fingerprint, seal, verified
from experiments.output_01.portable.brandbridge_output01.val_metrics import compute_metrics, ranking
from experiments.output_01.portable.brandbridge_output01.val_predictions import (
    persist_predictions,
    read_predictions,
)
from experiments.output_01.portable.brandbridge_output01.val_reports import generate_report

ROOT = Path(__file__).resolve().parents[3]
TAX = json.loads((ROOT / "experiments/output_01/taxonomies/user_taxonomy_v1_0.json").read_text())


def test_report_notebook_is_thin_cpu_only_and_has_explicit_execution_switches():
    from experiments.output_01.step6.release import FILES, REPORT_PINS, notebook

    nb = notebook("fixture_bundle", "code_sha", "pins_sha", "data_sha")
    sources = []
    for cell in nb["cells"]:
        if cell["cell_type"] == "code":
            assert cell["execution_count"] is None and cell["outputs"] == []
            source = "".join(cell["source"])
            compile(source, "<step6-fixture>", "exec")
            sources.append(source)
    source = "\n".join(sources)
    assert "RUN_REPORTS = False" in source and "FREEZE_SELECTION = False" in source
    assert "training_upload" in source and "recover_validation" in source
    assert "train-lr" not in source and "train-mlp" not in source
    assert "torch" not in REPORT_PINS and "scikit-learn" not in REPORT_PINS
    assert len(FILES) == len(set(FILES)) == 19
    assert "embedding_runtime.py" not in FILES


@pytest.fixture
def case():
    labels, parents = taxonomy_info(TAX)
    rows = []
    extra = {}
    n = 36
    for i in range(n):
        c = i % 2
        sub = int(np.flatnonzero(parents["subcategory"] == c)[0])
        tag = int(np.flatnonzero(parents["subject_tags"] == c)[0])
        r = {
            "post_id": "private_post_" + str(i),
            "input_hash": fingerprint(str(i)),
            "creator_id": "creator_" + str(i // 3),
            "identity_component_id": "component_" + str(i // 3),
            "split": "validation",
            "gate_unclear": False,
            "reason": "",
            "category_v1": labels["category"][c],
            "subcategory_v1": labels["subcategory"][sub],
            "subject_tag_ids": [labels["subject_tags"][tag]] if i % 3 else [],
            "editorial_format": [labels["editorial_format"][0]] if i % 3 else [],
            "intent": labels["intent"][i % 2],
            "label_provenance": json.dumps(
                {
                    h: {
                        "reference_status": "provisional_weak_reference"
                        if h in ("subject_tags", "editorial_format")
                        else "provisional_proxy"
                    }
                    for h in labels
                }
            ),
        }
        for h in labels:
            r.update(
                {
                    h + "_known": True,
                    h + "_train_eligible": False,
                    h + "_eval_eligible": True,
                    h + "_human_eval_eligible": False,
                    h + "_cleaner_proxy_eligible": True,
                    h + "_element_mask": ((parents[h] < 0) | (parents[h] == c)).tolist()
                    if h in parents
                    else [True] * len(labels[h]),
                }
            )
        rows.append(r)
        extra[r["post_id"]] = {
            "raw_caption": "private caption " + str(i),
            "hashtags": ["viral"] if i % 2 else [],
            "language_group": "english" if i < 24 else "<script>alert(1)</script>",
        }
    data = prepare_targets(rows, TAX, "validation")
    raw = {h: np.zeros((n, len(ids))) for h, ids in labels.items()}
    for i in range(n):
        c = i % 2
        predicted = 1 - c if i % 4 == 0 else c
        raw["category"][i] = 0.1 / 13
        raw["category"][i, predicted] = 0.9
        for parent in range(14):
            raw["subcategory"][i, np.flatnonzero(parents["subcategory"] == parent)[0]] = 1
        raw["intent"][i] = 0.1 / 6
        raw["intent"][i, i % 2] = 0.9
        raw["subject_tags"][i] = 0.1
        raw["editorial_format"][i] = 0.1
        if i % 3:
            raw["subject_tags"][i, np.flatnonzero(parents["subject_tags"] == c)[0]] = 0.9
            raw["editorial_format"][i, 0] = 0.9
    available = {h: True for h in labels}
    p = constrain(raw, labels, parents, available)
    oracle = constrain(raw, labels, parents, available, oracle_parent=data["y"]["category"])
    thresholds = {"subject_tags": [0.5] * 90, "editorial_format": [0.5] * 16}
    return data, p, oracle, thresholds, available, extra


def prediction_artifact(tmp_path, case, name="lr_fixture", probabilities=None):
    data, p, oracle, thresholds, available, extra = case
    p = probabilities or p
    root = tmp_path / name
    root.mkdir()
    source = {
        "run_id": name,
        "kind": "lr" if name.startswith("lr") else "mlp",
        "references": {
            "dataset": "same_fixture",
            "validation": {
                "rows": len(data["rows"]),
                "input_order_sha256": fingerprint(
                    [(r["post_id"], r["input_hash"]) for r in data["rows"]]
                ),
            },
        },
        "annotation_contract_sha256": "a" * 64,
        "preprocessing_sha256": "b" * 64,
        "split_membership_sha256": "c" * 64,
        "taxonomy_sha256": "d" * 64,
    }
    persist_predictions(root, data, p, oracle, thresholds, available, source, extra, TAX)
    (root / "historical_selection.json").write_text(
        json.dumps(
            {
                "post_threshold_score": 0.1,
                "checkpoint_fixed_0_5_score": 0.09,
                "selection_population": "non_human_reference",
            }
        )
    )
    (root / "run_binding.json").write_text(
        json.dumps({"config": {"fixture": True}, "git_revision": "fixture", "git_dirty": True})
    )
    model = root / "fixture_model.joblib"
    model.write_bytes(b"fixture-only model placeholder; not deserialized")
    from experiments.output_01.audit import digest

    (root / "model_source.json").write_text(
        json.dumps(
            {
                "source_artifacts": {model.name: str(model)},
                "model_filename": model.name,
                "model_sha256": digest(model),
                "fixture_only": True,
            }
        )
    )
    seal(root, {"kind": "validation_predictions", "fixture_only": True})
    return root


def test_primary_metrics_and_end_to_end_parent_misses(case, tmp_path):
    path = prediction_artifact(tmp_path, case)
    data, p, oracle, _, contract, _ = read_predictions(path)
    m = compute_metrics(data, p, contract)
    o = compute_metrics(data, oracle, contract)
    assert m["heads"]["category"]["metrics"]["accuracy"] == 0.75
    assert m["heads"]["subcategory"]["metrics"]["conditional_accuracy"] == 1
    assert m["heads"]["subcategory"]["metrics"]["end_to_end_accuracy"] == 0.75
    assert m["heads"]["subcategory"]["metrics"]["structural_consistency"] == 1
    assert (
        m["heads"]["subject_tags"]["metrics"]["primary"]
        < o["heads"]["subject_tags"]["metrics"]["primary"]
    )
    assert (
        m["heads"]["category"]["metrics"]["fixed_macro_f1"]
        < m["heads"]["category"]["metrics"]["supported_macro_f1"]
    )
    assert len(m["heads"]["subcategory"]["confusion_counts"]) == 74
    assert len(m["heads"]["subcategory"]["confusion_counts"][0]) == 75
    assert sum(sum(row) for row in m["heads"]["subcategory"]["confusion_counts"]) == 36


def test_empty_set_ranking_and_zero_candidates():
    truth = np.array([[0, 0], [1, 0], [0, 0]], bool)
    p = np.array([[0.2, 0.1], [0.8, 0.1], [0, 0]])
    observed = np.ones_like(truth)
    candidates = np.array([[1, 1], [0, 0], [0, 0]], bool)
    r = ranking(truth, p, observed, candidates, ["a", "b"])
    assert (
        r["ranking_counts"]["true_empty_rows"] == 2
        and r["ranking_counts"]["no_eligible_rank_rows"] == 2
    )
    assert r["recall_at3"] == 0 and r["lrap"] == 1
    assert r["precision_at3"] == 0
    only_empty = ranking(truth[:1], p[:1], observed[:1], candidates[:1], ["a", "b"])
    assert only_empty["lrap"] is None and only_empty["recall_at3"] is None


def test_samples_f1_empty_empty_is_one(case, tmp_path):
    copied = copy.deepcopy(case)
    copied[0]["y"]["editorial_format"][:] = 0
    copied[1]["editorial_format"][:] = 0
    copied[2]["editorial_format"][:] = 0
    path = prediction_artifact(tmp_path, copied)
    data, p, _, _, contract, _ = read_predictions(path)
    m = compute_metrics(data, p, contract)["heads"]["editorial_format"]
    assert m["metrics"]["samples_f1"] == 1 and m["metrics"]["exact_match"] == 1
    assert m["metrics"]["fixed_macro_f1"] == 0


def test_unavailable_heads_null_same_keys(case, tmp_path):
    copied = copy.deepcopy(case)
    copied[4]["intent"] = False
    copied[1]["intent"][:] = 0
    path = prediction_artifact(tmp_path, copied)
    data, p, _, _, contract, _ = read_predictions(path)
    m = compute_metrics(data, p, contract)
    assert m["selection_score"] is None and m["heads"]["intent"]["metrics"]["primary"] is None
    assert set(m["heads"]["intent"]["metrics"]) == set(m["heads"]["category"]["metrics"])
    assert m["heads"]["intent"]["reason"]


def test_group_bootstrap_determinism_and_insufficient_groups(case, tmp_path):
    root = prediction_artifact(tmp_path, case)
    data, p, _, _, contract, _ = read_predictions(root)
    a, arr = bootstrap(data, p, contract)
    b, br = bootstrap(data, p, contract)
    assert a == b and np.array_equal(arr["category"], br["category"])
    assert a["design"]["resamples"] == 1000 and a["design"]["group_count"] == 12
    for row in data["rows"]:
        row["identity_component_id"] = "only_one_group"
    unavailable, _ = bootstrap(data, p, contract)
    assert unavailable["intervals"]["category"]["lower"] is None
    assert unavailable["intervals"]["selection_score"]["upper"] is None


def test_safe_report_cached_bootstrap_and_counts(case, tmp_path, monkeypatch):
    root = prediction_artifact(tmp_path, case)
    out = generate_report(root, tmp_path / "stage", tmp_path / "out")
    verified(out)
    text = (out / "report.html").read_text()
    assert "<script>alert(1)</script>" not in text and "&lt;script&gt;" in text
    assert "private caption" not in text and "private_post_" not in text
    cells = json.loads((out / "breakdowns.json").read_text())
    assert all(c["primary"] is None for c in cells if c["n_eval"] < 30)
    import experiments.output_01.portable.brandbridge_output01.val_reports as module

    monkeypatch.setattr(
        module,
        "bootstrap",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("bootstrap repeated")),
    )
    assert generate_report(root, tmp_path / "stage", tmp_path / "out") == out
    report = json.loads((out / "metrics_val.json").read_text())
    assert report["count_reconciliation"]["prediction_rows"] == 36
    assert (out / "confusion_subcategory_counts.csv").exists() and (
        out / "confusion_subcategory.png"
    ).exists()


def test_paired_comparison_and_immutable_selection(case, tmp_path):
    a = prediction_artifact(tmp_path, case, "lr_fixture")
    b = prediction_artifact(tmp_path, case, "mlp_fixture")
    left = generate_report(a, tmp_path / "stage", tmp_path / "out")
    right = generate_report(b, tmp_path / "stage", tmp_path / "out")
    comparison = compare_reports(left, right, tmp_path / "stage", tmp_path / "out")
    value = json.loads((comparison / "comparison.json").read_text())
    assert value["differences"]["selection_score"]["right_minus_left"] == 0
    assert value["differences"]["category"]["paired_95_interval"]["lower"] == 0
    assert value["near_tie"] and value["interval_includes_zero"]
    selected = freeze_selected(comparison, tmp_path / "stage", tmp_path / "out")
    verified(selected)
    manifest = json.loads((selected / "selection_manifest.json").read_text())
    assert manifest["winner"]["run_id"] == "lr_fixture" and len(manifest["all_contenders"]) == 2
    assert not manifest["test_evaluated"] and not manifest["thresholds_refitted"]


def test_no_aggregate_only_paired_interval_and_mismatch(case, tmp_path):
    a = prediction_artifact(tmp_path, case, "lr_fixture")
    b = prediction_artifact(tmp_path, case, "mlp_fixture")
    contract = json.loads((b / "contract.json").read_text())
    contract["source"]["annotation_contract_sha256"] = "changed"
    (b / "contract.json").write_text(json.dumps(contract))
    seal(b, {"fixture": True})
    left = generate_report(a, tmp_path / "stage", tmp_path / "out")
    right = generate_report(b, tmp_path / "stage", tmp_path / "out")
    with pytest.raises(ValueError, match="annotation"):
        compare_reports(left, right, tmp_path / "stage", tmp_path / "out")
    assert list((tmp_path / "out/events").glob("*.json"))
    with pytest.raises((ValueError, OSError)):
        compare_reports(
            left / "metrics_val.json",
            right / "metrics_val.json",
            tmp_path / "stage",
            tmp_path / "out",
        )


def test_no_test_scoring_and_no_torch_in_saved_report_import(tmp_path):
    portable = ROOT / "experiments/output_01/portable"
    code = (
        "import sys;sys.path.insert(0,"
        + repr(str(portable))
        + ');from brandbridge_output01 import val_reports,val_compare;assert "torch" not in sys.modules;assert "transformers" not in sys.modules'
    )
    subprocess.run(
        [sys.executable, "-I", "-c", code], cwd=tmp_path, check=True, capture_output=True, text=True
    )


@pytest.mark.parametrize("kind", ["lr", "mlp"])
def test_cpu_recovery_from_saved_heads_without_refitting(case, tmp_path, kind, monkeypatch):
    import pyarrow as pa
    import pyarrow.parquet as pq
    import torch
    from backend.tests.unit.test_output01_step5 import write_fixture_sources
    from experiments.output_01.audit import digest
    from experiments.output_01.portable.brandbridge_output01.head_data import load_training_data
    from experiments.output_01.portable.brandbridge_output01.head_training import (
        DEFAULT,
        RunStore,
        build_binding,
        run_lr,
        run_mlp,
    )
    from experiments.output_01.portable.brandbridge_output01.val_predictions import (
        recover_validation,
    )

    base = case[0]
    trainrows = copy.deepcopy(base["rows"])
    for row in trainrows:
        row["split"] = "train"
        for field in ("post_id", "creator_id", "identity_component_id"):
            row[field] = "train_" + row[field]
        for h in base["labels"]:
            row[h + "_train_eligible"] = True
            row[h + "_eval_eligible"] = False
            row[h + "_cleaner_proxy_eligible"] = False
    train = prepare_targets(trainrows, TAX, "train")
    val = copy.deepcopy(base)
    x = np.random.default_rng(42).normal(size=(36, 384)).astype(np.float32)
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    train["x"] = x
    val["x"] = x
    package, caches = write_fixture_sources([train, val], tmp_path)
    for split in ("train", "validation"):
        path = package / (split + ".parquet")
        rows = pq.read_table(path).to_pylist()
        for row in rows:
            row.update(
                raw_caption="Synthetic fixture caption",
                hashtags=["fixture"],
                language_group="english",
            )
        pq.write_table(pa.Table.from_pylist(rows), path)
    manifest = json.loads((package / "manifest.json").read_text())
    for split in ("train", "validation"):
        path = package / (split + ".parquet")
        manifest["files"][path.name] = {"sha256": digest(path), "bytes": path.stat().st_size}
    for name in ("label_availability.json", "preprocessing.json"):
        path = package / name
        path.write_text("{}")
        manifest["files"][name] = {"sha256": digest(path), "bytes": path.stat().st_size}
    (package / "manifest.json").write_text(json.dumps(manifest))
    training, validation, _, refs = load_training_data(
        package, caches["train"], caches["validation"]
    )
    config = copy.deepcopy(DEFAULT)
    config["mlp"].update(max_epochs=1, batch_size=12)
    torch.set_num_threads(1)
    binding = build_binding(config, kind, refs, training["labels"])
    store = RunStore(tmp_path / "model_local", tmp_path / (kind + "_saved_fixture"), binding)
    (store.local / "run_binding.json").write_text(json.dumps(binding))
    (store.local / "taxonomy.json").write_text(json.dumps(TAX))
    if kind == "lr":
        run_lr(training, validation, config, store)
    else:
        run_mlp(training, validation, config, store)
    import experiments.output_01.portable.brandbridge_output01.head_baselines as baselines

    monkeypatch.setattr(
        baselines,
        "fit_baselines",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("refitting forbidden")),
    )
    predictions = recover_validation(
        store.remote, package, caches["validation"], tmp_path / "recovery", tmp_path / "reports"
    )
    recovered = read_predictions(predictions)
    assert len(recovered[0]["rows"]) == 36
    assert recovered[4]["source"]["generation_origin"].startswith("CPU_regenerated")
    assert "raw_caption" not in pq.read_schema(predictions / "predictions_val.parquet").names


def test_probability_calibration_logloss_and_ranking_ties(case, tmp_path):
    path = prediction_artifact(tmp_path, case)
    data, p, _, _, contract, _ = read_predictions(path)
    metrics = compute_metrics(data, p, contract)["heads"]["category"]["metrics"]
    assert metrics["ece10"] == pytest.approx(0.15)
    assert metrics["log_loss"] == pytest.approx(-0.75 * np.log(0.9) - 0.25 * np.log(0.1 / 13))
    rank = ranking(
        np.array([[1, 0]], bool),
        np.array([[0.5, 0.5]]),
        np.ones((1, 2), bool),
        np.ones((1, 2), bool),
        ["a", "b"],
    )
    assert rank["lrap"] == 0.5 and rank["precision_at1"] == 1


def test_incomplete_saved_prediction_population_rejected(case, tmp_path):
    import pyarrow.parquet as pq

    path = prediction_artifact(tmp_path, case)
    table = pq.read_table(path / "predictions_val.parquet")
    pq.write_table(table.slice(0, 35), path / "predictions_val.parquet")
    contract = json.loads((path / "contract.json").read_text())
    contract["rows"] = 35
    (path / "contract.json").write_text(json.dumps(contract))
    seal(path, {"fixture": True})
    with pytest.raises(ValueError, match="frozen Validation"):
        read_predictions(path)


def test_hierarchy_violation_and_missing_head_not_selectable(case, tmp_path):
    copied = copy.deepcopy(case)
    # Positive probability outside the predicted parent is invalid even below threshold.
    from experiments.output_01.portable.brandbridge_output01.head_hierarchy import predictions

    predicted = predictions(copied[1], copied[3], copied[0]["labels"])
    j = int(np.flatnonzero(copied[0]["parents"]["subject_tags"] == 1 - predicted["category"][0])[0])
    copied[1]["subject_tags"][0, j] = 0.1
    bad = prediction_artifact(tmp_path, copied, "lr_invalid")
    report = generate_report(bad, tmp_path / "stage", tmp_path / "out")
    metrics = json.loads((report / "metrics_val.json").read_text())
    assert (
        not metrics["selectable"]
        and "invalid_tag_probability_entries" in metrics["selection_failures"]
    )
    absent = copy.deepcopy(case)
    absent[4]["intent"] = False
    absent[1]["intent"][:] = 0
    missing = prediction_artifact(tmp_path, absent, "mlp_missing")
    other = generate_report(missing, tmp_path / "stage", tmp_path / "out")
    comparison = compare_reports(report, other, tmp_path / "stage", tmp_path / "out")
    with pytest.raises(ValueError, match="no selectable"):
        freeze_selected(comparison, tmp_path / "stage", tmp_path / "out")
