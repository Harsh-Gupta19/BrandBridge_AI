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


def _c(fam, primary, ig, yt, ece=0.01):
    return {"family": fam, "name": fam, "primary": primary, "platform": {"instagram": ig, "youtube": yt},
            "ece": ece, "scores": None, "_thr": None}  # fmt: skip


def _paired(significant):
    def f(*a, **k):
        return {"subsets": {"pooled": {"diff": 0.01, "ci95": [-0.01, 0.03] if not significant else [0.01, 0.03],
                                       "significant": significant}}}  # fmt: skip

    return f


def test_selection_applies_budget_ece_platform_and_ties(monkeypatch):
    from app.ml.training.content_understanding.experiments.phase9 import select as S

    monkeypatch.setattr(S, "spec", lambda d: None)
    tput = {"A": 100, "B": 20, "C": 13}
    fams = {
        "A": _c("A", 0.70, 0.75, 0.65),
        "B": _c("B", 0.72, 0.77, 0.67),
        "C": _c("C", 0.75, 0.80, 0.70),
    }
    monkeypatch.setattr(S.M, "paired_difference", _paired(True))
    assert S.select_dim("x", fams, set("ABC"), tput, 25, None)["family"] == "A"  # budget
    assert S.select_dim("x", fams, set("ABC"), tput, 11, None)["family"] == "C"
    monkeypatch.setattr(S.M, "paired_difference", _paired(False))
    assert S.select_dim("x", fams, set("ABC"), tput, 11, None)["family"] == "A"  # tie -> simplest
    hot = {**fams, "C": _c("C", 0.75, 0.80, 0.70, ece=0.08)}
    monkeypatch.setattr(S.M, "paired_difference", _paired(True))
    assert S.select_dim("x", hot, set("ABC"), tput, 11, None)["family"] == "B"  # ECE
    reg = {**fams, "C": _c("C", 0.75, 0.73, 0.75)}  # 4 points below B on Instagram
    out = S.select_dim("x", reg, set("ABC"), tput, 11, None)
    assert out["family"] == "B" and "platform regression" in out["log"][0]


def test_two_family_rule_picks_the_smallest_loss_and_flags_dropped_runner_ups(monkeypatch):
    from app.ml.training.content_understanding.experiments.phase9 import select as S

    monkeypatch.setattr(S, "spec", lambda d: None)
    monkeypatch.setattr(S.M, "paired_difference", _paired(True))
    tput = {"A": 100, "B": 20, "C": 13}
    per_dim = {
        "d1": {
            "A": _c("A", 0.80, 0.8, 0.8),
            "B": _c("B", 0.70, 0.7, 0.7),
            "C": _c("C", 0.75, 0.75, 0.75),
        },
        "d2": {
            "A": _c("A", 0.60, 0.6, 0.6),
            "B": _c("B", 0.62, 0.62, 0.62),
            "C": _c("C", 0.70, 0.7, 0.7),
        },
        "d3": {
            "A": _c("A", 0.74, 0.70, 0.78),
            "B": _c("B", 0.70, 0.80, 0.60),
        },  # A fails on Instagram vs B
    }
    res = S.select_all(per_dim, tput, 11, lambda d: None)
    assert res["families_used"] == ["A", "B", "C"]
    assert res["two_family_resolution"][0]["families"] == ["A", "C"]
    assert {d: v["family"] for d, v in res["final"].items()} == {"d1": "A", "d2": "C", "d3": "A"}
    assert len(res["flags"]) == 1 and res["flags"][0].startswith("d3:")
