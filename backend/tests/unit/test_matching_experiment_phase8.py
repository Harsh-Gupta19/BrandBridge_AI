"""Phase 8 (M59) on synthetic data: the record's locks (approved hash, file hashes, one test run, labels read
only after the checks), weight and model files, training-data hashes and the single-rater scale."""

from __future__ import annotations

import hashlib
import json

import numpy as np
import pytest

from app.ml.training.matching_experiment import metrics as mx
from app.ml.training.matching_experiment import phase8 as p8
from app.ml.training.matching_experiment import scoring as sc
from app.ml.training.matching_experiment.config import RebuildConfig


def _record(tmp_path, runs):
    """A minimal record whose entry and input files exist under `runs`."""
    folder = runs / "phase8_record_x"
    folder.mkdir(parents=True)
    ref = p8.write_weights(folder / "selected_weights.json", sc.Weights({"AWARENESS": {"category_fit": 1.0}}, {"pay_fit": 1.0}))
    (runs / "cache_run").mkdir()
    (runs / "cache_run" / "features_off.parquet").write_bytes(b"cache")
    (tmp_path / "scoring.yaml").write_text("weights: 1\n")
    record = {"record_run": folder.name, "selected": {"name": p8.SELECTED, "kind": "weights", "file": ref},
              "candidates": [],
              "inputs": {"features_cache": {"run": "cache_run", "name": "features_off.parquet",
                                            "sha256": hashlib.sha256(b"cache").hexdigest()},
                         "labels": {"name": "labels.csv", "sha256": "x"},
                         "scoring_config": {"path": "scoring.yaml", "sha256": p8.file_sha(tmp_path / "scoring.yaml")}}}
    path = tmp_path / "record.json"
    path.write_text(json.dumps(record, sort_keys=True))
    return path, record


def _never():
    raise AssertionError("test labels must not be read before the checks pass")


def test_load_record_refuses_any_other_hash(tmp_path):
    path = tmp_path / "r.json"
    path.write_text('{"a": 1}')
    assert p8.load_record(path, p8.file_sha(path)) == {"a": 1}
    with pytest.raises(p8.RecordError):
        p8.load_record(path, "0" * 64)


def test_verify_files_refuses_a_changed_file(tmp_path):
    runs = tmp_path / "runs"
    _, record = _record(tmp_path, runs)
    p8.verify_files(record, runs, tmp_path)
    (runs / "phase8_record_x" / "selected_weights.json").write_text("{}")
    with pytest.raises(p8.RecordError):
        p8.verify_files(record, runs, tmp_path)


def test_verify_files_refuses_a_changed_scoring_config(tmp_path):
    runs = tmp_path / "runs"
    _, record = _record(tmp_path, runs)
    (tmp_path / "scoring.yaml").write_text("weights: 2\n")
    with pytest.raises(p8.RecordError):
        p8.verify_files(record, runs, tmp_path)


def test_refuse_second_test(tmp_path):
    p8.refuse_second_test(tmp_path, "phase8_test")
    (tmp_path / "phase8_test_20261201T000000Z_abcd1234").mkdir()
    with pytest.raises(p8.RecordError):
        p8.refuse_second_test(tmp_path, "phase8_test")


def test_run_test_reads_no_labels_when_the_hash_or_the_lock_fails(tmp_path):
    runs = tmp_path / "runs"
    path, _ = _record(tmp_path, runs)
    common = {"runs_root": runs, "repo_root": tmp_path, "config": RebuildConfig(), "load_rows": _never,
              "load_test_labels": _never, "pid": str, "gate": 0.5}
    with pytest.raises(p8.RecordError):
        p8.run_test(path, "0" * 64, **common)
    (runs / "phase8_test_20261201T000000Z_abcd1234").mkdir()
    with pytest.raises(p8.RecordError):
        p8.run_test(path, p8.file_sha(path), **common)
    assert len(list(runs.glob("phase8_test_*"))) == 1


def test_weights_round_trip_and_unknown_kind(tmp_path):
    w = sc.Weights({"SALES": {"budget_fit": 0.6, "category_fit": 0.4}}, {"pay_fit": 0.3, "deal_model_fit": 0.7})
    ref = p8.write_weights(tmp_path / "w.json", w)
    assert ref["sha256"] == p8.file_sha(tmp_path / "w.json")
    back = p8.read_weights(tmp_path / "w.json")
    assert back.brand == w.brand and back.creator == w.creator
    with pytest.raises(p8.RecordError):
        p8.entry_rows({"kind": "other", "file": ref}, [], [], tmp_path, 0.5)


def test_arrays_sha_changes_with_values_and_shape():
    x, y = np.zeros((2, 3)), np.array([1.0, 2.0])
    base = p8.arrays_sha(x, y)
    assert base == p8.arrays_sha(x.copy(), y.copy())
    assert base != p8.arrays_sha(x, np.array([1.0, 3.0]))
    assert base != p8.arrays_sha(x.reshape(3, 2), y)


MODEL_ROUND_TRIP = """
import json, sys, tempfile
from pathlib import Path
import numpy as np
from xgboost import XGBRanker
from app.ml.training.matching_experiment import phase8 as p8

rng = np.random.default_rng(0)
x, y, qid = rng.random((20, 3)), rng.integers(0, 4, 20).astype(float), np.repeat(np.arange(4), 5)
model = XGBRanker(objective="rank:ndcg", n_estimators=5, max_depth=2, tree_method="exact", n_jobs=1, random_state=1)
model.fit(x, y, qid=qid)
folder = Path(tempfile.mkdtemp())
ref = p8.save_model(folder / "m.json", model)
print(json.dumps({"hash": ref["sha256"] == p8.file_sha(folder / "m.json"),
                  "same": bool(np.array_equal(model.predict(x), p8.load_model(folder / "m.json").predict(x)))}))
"""


def test_saved_model_predicts_the_same_after_reloading():
    """In a fresh process with one OpenMP thread: XGBoost and torch (loaded by other tests) crash otherwise."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    pytest.importorskip("xgboost")
    backend = Path(__file__).resolve().parents[2]
    out = subprocess.run([sys.executable, "-c", MODEL_ROUND_TRIP], cwd=backend, capture_output=True, text=True,
                         timeout=300, env={**os.environ, "OMP_NUM_THREADS": "1"})
    assert out.returncode == 0, out.stderr[-2000:]
    assert json.loads(out.stdout.strip().splitlines()[-1]) == {"hash": True, "same": True}


def _test_row(campaign, pid, sr, *, scored=True, view="clean"):
    return {"campaign_id": campaign, "creator_pid": pid, "sr": sr, "scored": scored, "gate_pass": True,
            "tie_order": 0, "view": view}


def test_single_rater_scale_averages_the_two_raters_and_ranks_excluded_last():
    rows = [_test_row("c", "a", 0.9), _test_row("c", "b", 0.5), _test_row("c", "x", 0.99, scored=False)]
    pairs = {"c": [("a", mx.Rating(3, 3), mx.Rating(0, 0)),
                   ("b", mx.Rating(0, 0), mx.Rating(3, 3)),
                   ("x", mx.Rating(0, 0), mx.Rating(0, 0))]}
    out = p8.single_rater_campaigns(rows, pairs, str, "all", 5)["c"]
    first, second = 1.0, 1 / np.log2(3)  # rater 1: positive at rank 1; rater 2: positive at rank 2
    assert out["ndcg_mutual"] == pytest.approx((first + second) / 2)
    assert out["mismatch"] == 0.0
    assert p8.single_rater_campaigns(rows, pairs, str, "in_sample", 5) == {}


def test_summarise_and_paired_targets_cover_every_target():
    a = {"c1": {t: 0.5 for t in mx.TARGETS}, "c2": {t: 0.7 for t in mx.TARGETS}}
    b = {"c1": {t: 0.6 for t in mx.TARGETS}, "c2": {t: 0.7 for t in mx.TARGETS}}
    s = p8.summarise_targets(a, 50)
    assert s["campaigns"] == 2 and all(s[f"{t}_undefined"] == 0 for t in mx.TARGETS)
    d = p8.paired_targets(a, b, 50)
    assert set(d) == set(mx.TARGETS) and d["ndcg_mutual"]["mean"] == pytest.approx(0.05)


def test_check_against_m38_refuses_a_different_setup():
    same = {"mean": 0.654}
    report = {p8.SELECTED: {"all": {"averaged": {"x": 1},
                                    "single_rater": {t: same for t in ("ndcg_brand", "ndcg_creator", "ndcg_mutual")}}}}
    m38 = {"test": {"E5b-brand": {"x": 1}},
           "single_rater": {"E5b-brand": {t: same for t in ("ndcg_brand", "ndcg_creator", "ndcg_mutual")}},
           "noise_ceiling": {t: same for t in ("ndcg_brand", "ndcg_creator", "ndcg_mutual")}}
    assert all(p8.check_against_m38(report, p8.SELECTED, m38["noise_ceiling"], m38).values())
    with pytest.raises(p8.RecordError):
        p8.check_against_m38(report, p8.SELECTED, {**m38["noise_ceiling"], "ndcg_mutual": {"mean": 0.5}}, m38)
