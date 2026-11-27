"""Phase 9 (D166): finalists config and the one-platform refit runner (no data needed)."""

import ast
import json
from pathlib import Path

import pytest

from app.ml.training.content_understanding.experiments.labels import DIMENSIONS
from app.ml.training.content_understanding.experiments.phase9 import refit as R
from app.ml.training.content_understanding.experiments.phase9.finalists import C1_SEEDS, CONFIG


def test_finalists_cover_every_dimension_and_family():
    fin = json.loads(CONFIG.read_text())
    assert set(fin["dimensions"]) == set(DIMENSIONS)
    for dim, fams in fin["dimensions"].items():
        assert set(fams) == {"A", "B", "B+"}, dim
        for fam, f in fams.items():
            assert f["approach"] == fam and "_p3_" in f["run_id"]
            assert 0 < f["validation_primary"] < 1
            assert f["variant"] in {"tfidf-lr", "probe", "mlp"}
    lang = fin["language_model"]
    assert lang["variant"] == "char_lr" and {"C", "class_weight"} <= set(lang["params"])
    assert fin["c1"]["deployed_seed"] == 13
    assert fin["c1"]["seeds"]["13"] == C1_SEEDS[13] and fin["c1"]["bundle"].endswith(C1_SEEDS[13])
    assert len(fin["romanised_hindi_sha256"]) == 64


def test_platform_record_lists_threads_solver_and_versions():
    rec = R.platform_record()
    assert {"cpu_model", "cpu_count", "ram_gb", "thread_env", "solver", "packages"} <= set(rec)
    assert set(rec["thread_env"]) == set(R.THREAD_ENV)
    assert "scikit-learn" in rec["packages"] and rec["solver"]["seed"] == R.SEED


def test_set_threads_sets_every_blas_variable(monkeypatch):
    for v in R.THREAD_ENV:
        monkeypatch.delenv(v, raising=False)
    R.set_threads(3)
    import os

    assert all(os.environ[v] == "3" for v in R.THREAD_ENV)


def test_throughput_budget_and_sample_size_match_d166():
    assert R.THROUGHPUT_THREADS == 6 and R.THROUGHPUT_POSTS == 512
    assert R.STEPS == ("A", "B", "language", "C1", "throughput")


def test_refit_never_reads_the_test_file_or_writes_runs_p4():
    src = Path(R.__file__).read_text()
    assert "allow_test" not in src and "dataset_v1_test" not in src
    tree = ast.parse(src)
    strings = [
        n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]
    assert "runs_p9" in strings
    assert not any(
        s.startswith("runs_p4") for s in strings
    )  # runs_p4 only via the bundle path in the config


def test_run_stages_and_checks_inputs_before_fitting_anything(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(
        "app.ml.training.content_understanding.colab.stage_inputs",
        lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(RuntimeError("staging")),
    )
    with pytest.raises(RuntimeError, match="staging"):
        R.run(tmp_path, tmp_path, steps=("A",))
    assert calls  # staging is the first thing run() does; nothing else ran before it
