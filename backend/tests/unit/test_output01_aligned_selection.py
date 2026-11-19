"""Public post-threshold selection and isolated A/C, using tiny fixtures only."""

import copy
import json
from pathlib import Path

import numpy as np
import pytest
from backend.tests.unit.test_output01_v12_ablations import data as source_fixture
from backend.tests.unit.test_output01_v12_ablations import make_baseline
from experiments.output_01.portable_v13.brandbridge_output01_v13 import per_head as ph
from experiments.output_01.portable_v13.brandbridge_output01_v13.aligned_workflow import (
    aligned_config,
    execute,
)
from experiments.output_01.portable_v13.brandbridge_output01_v13.head_training import run_heads


@pytest.fixture
def data():
    return source_fixture.__wrapped__()


def test_aligned_config_one_factor_and_explicit_execution(tmp_path):
    baseline = aligned_config(device="cpu")
    a = aligned_config(cross_negative_weight=1.0, device="cpu")
    assert {k for k in a if a[k] != baseline[k]} == {"cross_negative_weight"}
    assert baseline["selection_population"] == "public_observable_reference"
    assert baseline["checkpoint_selection"] == "post_threshold_public"
    with pytest.raises(ValueError, match="explicit training"):
        execute(*([tmp_path] * 6))


def test_public_masks_thresholds_ties_and_parent_alignment(data, monkeypatch):
    _, v = data
    raw = {
        e: {
            h: np.zeros((len(v["rows"]), len(ids)), dtype=np.float32)
            for h, ids in v["labels"].items()
        }
        for e in (0, 1)
    }
    calls = []
    original = ph.tune_thresholds

    def capture(p, d, av, pop):
        calls.append(pop)
        assert pop == "public_observable_reference"
        return original(p, d, av, pop)

    monkeypatch.setattr(ph, "tune_thresholds", capture)
    best, p, curves = ph.choose_epochs(raw, v, {h: True for h in v["labels"]})
    assert len(calls) == 4
    assert all(b["epoch"] == 0 for b in best.values())
    assert all(
        c["category_epoch_zero_based"] == 0
        for c in curves
        if c["head"] in ("subcategory", "subject_tags")
    )
    assert all(c["post_threshold_score"] is not None for c in curves)
    v = copy.deepcopy(v)
    for r in v["rows"]:
        r["record_provenance"] = "SYNTHETIC"
    with pytest.raises(ValueError, match="empty"):
        ph.choose_epochs(raw, v, {h: True for h in v["labels"]})


def test_public_bundle_C_suppression_source_preservation_resume(data, tmp_path, monkeypatch):
    package, caches, run, _ = make_baseline(data, tmp_path)
    before = {p: ph.digest(p) for p in run.rglob("*") if p.is_file()}
    real = ph.bootstrap
    monkeypatch.setattr(ph, "bootstrap", lambda *args, **kw: real(*args, **{**kw, "resamples": 4}))
    public = ph.select(
        package, caches["validation"], run, tmp_path / "local", tmp_path / "out", mode="PUBLIC"
    )
    c = ph.select(
        package, caches["validation"], run, tmp_path / "local_c", tmp_path / "out", mode="C"
    )
    pb, cb = (ph.PerHeadBundle(x["bundle"]) for x in (public, c))
    assert pb.config["heads"] == cb.config["heads"]
    assert cb.config["thresholds"]["subject_tags"] == pb.config["thresholds"]["subject_tags"]
    assert len(cb.config["thresholds"]["_suppressed_subject_tag_ids"]) == 90
    assert all(ph.digest(p) == sha for p, sha in before.items())
    assert (
        ph.select(
            package, caches["validation"], run, tmp_path / "local", tmp_path / "out", mode="PUBLIC"
        )
        == public
    )
    assert Path(c["output"], "report.html").is_file()
    assert c["test_accessed"] is False


def test_aligned_training_retains_every_epoch_and_post_threshold_history(data, tmp_path):
    from backend.tests.unit.test_output01_v11_training import write_sources

    package, caches = write_sources(data, tmp_path)
    cfg = aligned_config(device="cpu")
    cfg["mlp"].update(max_epochs=2, batch_size=4)
    result = run_heads(
        "mlp",
        package,
        caches["train"],
        caches["validation"],
        tmp_path / "local",
        tmp_path / "remote",
        cfg,
        execute=True,
        fixture_smoke=True,
        new_run_id="aligned_fixture",
    )
    from experiments.output_01.portable_v13.brandbridge_output01_v13.val_io import committed_run

    _, files = committed_run(result["save_directory"])
    history = json.loads(files["history.json"].read_text())
    assert len(history) == 2
    assert all(h["selection_population"] == "public_observable_reference" for h in history)
    assert len(list(Path(result["save_directory"], "generations").glob("*/mlp_checkpoint.pt"))) == 3


def test_hybrid_uses_two_matching_trunks_and_keeps_other_probabilities(data):
    _, v = data
    rng = np.random.default_rng(42)
    raw = {
        e: {
            h: rng.normal(size=(len(v["rows"]), len(ids))).astype(np.float32)
            for h, ids in v["labels"].items()
        }
        for e in (5, 9)
    }
    av = {h: True for h in v["labels"]}
    best, p = ph.hybrid_assembly(raw, 9, v, av)
    original = ph.constrain(raw[9], v["labels"], v["parents"], av, logits=True)
    intent = ph.constrain(raw[5], v["labels"], v["parents"], av, logits=True)
    for h in av:
        assert np.array_equal(p[h], intent[h] if h == "intent" else original[h])
        assert best[h]["epoch"] == (5 if h == "intent" else 9)
    with pytest.raises(ValueError, match="requires"):
        ph.hybrid_assembly(raw, 5, v, av)


def test_complete_workflow_fixture_resume_and_frozen_sources(data, tmp_path, monkeypatch):
    from experiments.output_01.portable_v13.brandbridge_output01_v13 import aligned_workflow as wf

    package, caches, run, cfg = make_baseline(data, tmp_path)
    original = ph.select

    # Two-epoch fixture cannot contain historical epochs6/10; hybrid assembly is
    # tested separately above. This substitutes only that stage for orchestration.
    def fixture_selection(*args, mode):
        return original(*args, mode="PUBLIC" if mode == "HYBRID" else mode)

    monkeypatch.setattr(wf, "select", fixture_selection)
    real = ph.bootstrap
    monkeypatch.setattr(ph, "bootstrap", lambda *a, **kw: real(*a, **{**kw, "resamples": 4}))
    result = wf.execute(
        package,
        caches["train"],
        caches["validation"],
        run,
        tmp_path / "work",
        tmp_path / "saved",
        device="cpu",
        execute_training=True,
        fixture_smoke=True,
        base_config=cfg,
    )
    assert {"HYBRID", "PUBLIC", "A", "C"} <= result["results"].keys()
    assert result["test_accessed"] is False and result["real_head_training"] is False
    assert result["historical_selections_preserved"] is True
    assert Path(result["output"], "paired_vs_aligned_baseline.json").is_file()
    monkeypatch.setattr(
        wf, "run_heads", lambda *a, **kw: pytest.fail("completed workflow refitted")
    )
    assert (
        wf.execute(
            package,
            caches["train"],
            caches["validation"],
            run,
            tmp_path / "work",
            tmp_path / "saved",
            device="cpu",
            execute_training=True,
            fixture_smoke=True,
            base_config=cfg,
        )
        == result
    )


def test_tag_epoch_selected_after_threshold_fitting_not_fixed_half(data):
    _, source = data
    v = copy.deepcopy(source)
    for field in ("y", "mask", "eligible", "human", "cleaner", "weak", "cell_weights"):
        v[field] = {h: np.concatenate([a] * 10, axis=0) for h, a in source[field].items()}
    v["rows"] = [
        {**r, "record_provenance": "PUBLIC_OBSERVABLE"} for _ in range(10) for r in source["rows"]
    ]
    n = len(v["rows"])
    v["x"] = np.concatenate([source["x"]] * 10, axis=0)
    j = int(np.flatnonzero(v["parents"]["subject_tags"] < 0)[0])
    v["y"]["subject_tags"][:] = 0
    v["y"]["subject_tags"][: n // 2, j] = 1
    v["mask"]["subject_tags"][:] = False
    v["mask"]["subject_tags"][:, j] = True
    v["eligible"]["subject_tags"][:] = True
    raw = {
        e: {h: np.zeros((n, len(ids)), dtype=np.float32) for h, ids in v["labels"].items()}
        for e in (0, 1)
    }
    # epoch0 separates positives at .40 from negatives at .30; epoch1 gives .80 to all.
    raw[0]["subject_tags"][:, j] = np.log(0.3 / 0.7)
    raw[0]["subject_tags"][: n // 2, j] = np.log(0.4 / 0.6)
    raw[1]["subject_tags"][:, j] = np.log(0.8 / 0.2)
    available = {h: True for h in v["labels"]}
    fixed = [
        ph.score_head(
            "subject_tags",
            ph.constrain(raw[e], v["labels"], v["parents"], available, logits=True),
            v,
        )
        for e in (0, 1)
    ]
    assert fixed[1] > fixed[0]
    best, _, _ = ph.choose_epochs(raw, v, available)
    assert best["subject_tags"]["epoch"] == 0
    assert best["subject_tags"]["score"] == pytest.approx(1)
    assert best["subject_tags"]["thresholds"][j] == pytest.approx(0.4)
