"""Tiny fixtures: one-factor isolation, suppression, epoch recovery and resumable workflow."""

import copy
import json
from pathlib import Path

import numpy as np
import pytest
import torch
from backend.tests.unit.test_output01_v11_training import data as v11_fixture
from backend.tests.unit.test_output01_v11_training import write_sources
from experiments.output_01.portable_v11.brandbridge_output01_v11.head_training import (
    DEFAULT as V11_DEFAULT,
)
from experiments.output_01.portable_v11.brandbridge_output01_v11.head_training import (
    run_heads as v11_run,
)
from experiments.output_01.portable_v12.brandbridge_output01_v12.ablation import (
    BASE,
    CHANGES,
    prepare_variant_train,
    suppression_metadata,
    validate_variant_config,
    variant_config,
)
from experiments.output_01.portable_v12.brandbridge_output01_v12.head_hierarchy import predictions
from experiments.output_01.portable_v12.brandbridge_output01_v12.head_metrics import evaluate
from experiments.output_01.portable_v12.brandbridge_output01_v12.head_mlp import (
    MultiTaskMLP,
    masked_loss,
    tensor_batch,
    training_weights,
)
from experiments.output_01.portable_v12.brandbridge_output01_v12.head_training import DEFAULT
from experiments.output_01.portable_v12.brandbridge_output01_v12.intent_diagnostics import recover


@pytest.fixture
def data():
    result = v11_fixture.__wrapped__()
    for d in result:
        for i, row in enumerate(d["rows"]):
            row["record_provenance"] = "SYNTHETIC" if i % 3 == 0 else "PUBLIC_OBSERVABLE"
            prov = json.loads(row["label_provenance"])
            prov["record_provenance"] = row["record_provenance"]
            row["label_provenance"] = json.dumps(prov)
    return result


def test_only_one_knob_changes_per_factor():
    for role, changes in CHANGES.items():
        c = variant_config(DEFAULT, role)
        validate_variant_config(c)
        assert {k: v for k, v in BASE.items() if c[k] != v} == {k: BASE[k] for k in changes}
    c = variant_config(DEFAULT, "A")
    c["tag_class_balancing"] = False
    with pytest.raises(ValueError, match="one-factor"):
        validate_variant_config(c)


def test_A_weights_B_balance_D_soft_weights_S_train_only(data):
    train, val = data
    before = copy.deepcopy(train["cell_weights"]["subject_tags"])
    a = prepare_variant_train(train, variant_config(DEFAULT, "A"))
    cross = train["parents"]["subject_tags"] < 0
    at = (train["y"]["subject_tags"] == 0) & train["mask"]["subject_tags"] & cross[None, :]
    assert np.all(a["cell_weights"]["subject_tags"][at] == 1)
    assert np.array_equal(train["cell_weights"]["subject_tags"], before)
    assert np.array_equal(a["cell_weights"]["subject_tags"][~at], before[~at])
    w, status = training_weights(train, variant_config(DEFAULT, "B"))
    assert np.all(w["subject_tags"] == 1)
    w, _ = training_weights(train, variant_config(DEFAULT, "D"))
    counts = np.array(status["intent"]["positive_counts"])
    assert np.average(w["intent"], weights=counts) == pytest.approx(1)
    s = prepare_variant_train(train, variant_config(DEFAULT, "S"))
    assert len(s["rows"]) == 8 and len(val["rows"]) == 12
    assert all(r["record_provenance"] == "PUBLIC_OBSERVABLE" for r in s["rows"])
    with pytest.raises(ValueError, match="TRAIN-only"):
        prepare_variant_train(val, variant_config(DEFAULT, "A"))


def test_suppression_keeps_masks_and_counts_false_negatives(data):
    _, val = data
    c = variant_config(DEFAULT, "C")
    sm = suppression_metadata(val, c)
    ids = [r["tag_id"] for r in sm if r["suppressed"]]
    assert len(ids) == 90 and all(
        r["reason"] == "suppressed: insufficient validation support (<20)" for r in sm
    )
    p = {
        h: val["y"][h].copy()
        if h in ("subject_tags", "editorial_format")
        else np.eye(len(val["labels"][h]))[val["y"][h]]
        for h in val["labels"]
    }
    available = {h: True for h in val["labels"]}
    baseline = evaluate(p, val, available, selection_population="all_eligible_reference")
    mask = val["mask"]["subject_tags"].copy()
    out = evaluate(
        p, val, available, {"_suppressed_subject_tag_ids": ids}, "all_eligible_reference"
    )
    assert baseline["primary"]["heads"]["subject_tags"]["micro_f1"] == 1
    assert out["primary"]["heads"]["subject_tags"]["micro_f1"] == 0
    assert out["primary"]["heads"]["subject_tags"]["n_eval"] == 8
    assert np.array_equal(mask, val["mask"]["subject_tags"])
    assert not predictions(p, {"_suppressed_subject_tag_ids": ids}, val["labels"])[
        "subject_tags"
    ].any()


def test_support20_reenables_only_in_new_frozen_metadata():
    d = {
        "split": "validation",
        "eligible": {"subject_tags": np.ones(20, dtype=bool)},
        "y": {"subject_tags": np.ones((20, 1))},
        "mask": {"subject_tags": np.ones((20, 1), dtype=bool)},
        "labels": {"subject_tags": ["x"]},
        "rows": [{"record_provenance": "PUBLIC_OBSERVABLE"}] * 20,
    }
    c = variant_config(DEFAULT, "C")
    first = suppression_metadata(d, c)
    assert first[0]["suppressed"] is False
    d["y"]["subject_tags"][-1] = 0
    second = suppression_metadata(d, c)
    assert second[0]["suppressed"] is True
    assert first[0]["suppressed"] is False


def test_intent_loss2_only_changes_intent_contribution(data):
    train, _ = data
    model = MultiTaskMLP({h: len(v) for h, v in train["labels"].items()})
    b = tensor_batch(train, np.array([0, 1]), "cpu")
    w, _ = training_weights(train, variant_config(DEFAULT, "BASELINE"))
    weights = {h: torch.tensor(v) for h, v in w.items()}
    parents = torch.tensor(train["parents"]["subcategory"])
    logits = model(b["x"])
    loss, _, terms = masked_loss(logits, b, weights, parents)
    doubled, _, _ = masked_loss(
        logits,
        b,
        weights,
        parents,
        {
            "category": 1,
            "subcategory": 1,
            "subject_tags": 0.5,
            "editorial_format": 0.5,
            "intent": 2,
        },
    )
    assert torch.allclose(doubled - loss, terms["intent"])


def make_baseline(data, tmp_path):
    package, caches = write_sources(data, tmp_path)
    c = copy.deepcopy(V11_DEFAULT)
    c["mlp"].update(max_epochs=2, batch_size=4)
    r = v11_run(
        "mlp",
        package,
        caches["train"],
        caches["validation"],
        tmp_path / "base_local",
        tmp_path / "base_saved",
        c,
        execute=True,
        fixture_smoke=True,
        new_run_id="baseline",
    )
    return package, caches, Path(r["save_directory"]), c


def test_epoch_recovery_current_model_and_no_reselection(data, tmp_path):
    package, caches, run, c = make_baseline(data, tmp_path)
    out = tmp_path / "diagnostic"
    r = recover(package, caches["validation"], run, run, out)
    assert r["training"] is False and r["test_accessed"] is False
    assert all(v["recovered_epochs"] == 2 for v in r["coverage"].values())
    assert (out / "epoch_intent_diagnostics.csv").is_file()
    import csv

    rows = list(csv.DictReader((out / "epoch_intent_diagnostics.csv").open()))
    old = [
        r
        for r in rows
        if r["model"] == "historical" and r["population"] == "all_eligible_reference"
    ]
    assert len({r["prediction_sha256"] for r in old}) == 2
    assert all(int(r["n_eval"]) == 8 for r in old)
    assert r["checkpoint_selection_unchanged"] is True


def test_workflow_rejects_missing_diagnostic_before_fitting(tmp_path):
    from experiments.output_01.portable_v12.brandbridge_output01_v12.workflow import execute

    with pytest.raises(ValueError, match="diagnostics before fitting"):
        execute(
            tmp_path,
            tmp_path,
            tmp_path,
            tmp_path,
            tmp_path,
            tmp_path,
            tmp_path,
            device="cpu",
            execute_fitting=True,
        )


def test_complete_epoch_recovery_reuses_verified_outputs(data, tmp_path, monkeypatch):
    package, caches, run, c = make_baseline(data, tmp_path)
    root = tmp_path / "recovered"
    first = recover(package, caches["validation"], run, run, root)
    monkeypatch.setattr(
        "experiments.output_01.portable_v12.brandbridge_output01_v12.intent_diagnostics.mlp_logits",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("recomputed complete diagnostic")),
    )
    assert recover(package, caches["validation"], run, run, root) == first


def test_workflow_tiny_end_to_end_and_resume(data, tmp_path):
    from experiments.output_01.portable_v12.brandbridge_output01_v12.val_io import verified
    from experiments.output_01.portable_v12.brandbridge_output01_v12.workflow import execute

    package, caches, run, c = make_baseline(data, tmp_path)
    diag = tmp_path / "recovered"
    recover(package, caches["validation"], run, run, diag)
    result = execute(
        package,
        caches["train"],
        caches["validation"],
        run,
        run,
        tmp_path / "worklocal",
        tmp_path / "workflow",
        device="cpu",
        execute_fitting=True,
        epoch_diagnostics=diag,
        config=c,
    )
    assert result["test_accessed"] is False
    summary = json.loads((tmp_path / "workflow/workflow_result.json").read_text())
    assert set(("I", "A", "B", "C", "D", "S", "PUBLIC_SELECTION")).issubset(summary["reports"])
    assert summary["reports"]["A"]["public_n_eval"]["intent"] == 5
    assert verified(result["selected_bundle"])["metadata"]["validation_only"]
    again = execute(
        package,
        caches["train"],
        caches["validation"],
        run,
        run,
        tmp_path / "worklocal",
        tmp_path / "workflow",
        device="cpu",
        execute_fitting=True,
        epoch_diagnostics=diag,
        config=c,
    )
    assert again == result


def test_cpu_first_notebook_has_no_automatic_fitting_and_reuses_data():
    from experiments.output_01.annotation_v11.ablation_release import notebook

    nb = notebook("fixture", {})
    config = "".join(nb["cells"][2]["source"])
    stage = "".join(nb["cells"][6]["source"])
    assert "RUN_DIAGNOSTICS = True" in config
    assert "RUN_EXPERIMENTS = False" in config
    assert 'DEVICE = "cpu"' in config
    assert "DATA_ARCHIVE=PROJECT/data_ref" in stage
    assert 'extract_verified(RELEASE/"training_v11.zip"' not in stage
    for c in nb["cells"]:
        if c["cell_type"] == "code":
            compile("".join(c["source"]), "<v12-cell>", "exec")


def test_empty_public_bootstrap_reports_unavailable(data):
    from experiments.output_01.portable_v12.brandbridge_output01_v12.val_bootstrap import bootstrap
    from experiments.output_01.portable_v12.brandbridge_output01_v12.workflow import subset

    _, val = data
    empty = subset(val, np.zeros(12, dtype=bool))
    p = {h: np.empty((0, len(v))) for h, v in val["labels"].items()}
    report, rep = bootstrap(
        empty, p, {"thresholds": {}, "available": {h: True for h in val["labels"]}}
    )
    assert report["intervals"]["selection_score"]["lower"] is None
    assert not np.isfinite(rep["selection_score"]).any()
