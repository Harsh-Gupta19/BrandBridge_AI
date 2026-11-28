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


def test_test_run_is_locked_to_the_approved_record(monkeypatch, tmp_path):
    from app.ml.training.content_understanding.experiments.phase9 import test_run as TR

    assert TR.locked_record()["version"] == "phase9_selection_record_v1"
    bad = tmp_path / "phase9_selection_record_v1.json"
    bad.write_text(TR.RECORD.read_text().replace("A + C", "A + B"))
    (tmp_path / "phase9_selection_record_v1.json.sha256").write_text(f"{TR.RECORD_SHA256}  x\n")
    bad.write_text(bad.read_text() + " ")
    monkeypatch.setattr(TR, "RECORD", bad)
    with pytest.raises(SystemExit, match="selection record changed"):
        TR.locked_record()


def test_test_run_markers_allow_resume_and_exactly_one_rerun(tmp_path):
    from app.ml.training.content_understanding.experiments.phase9 import test_run as TR

    with pytest.raises(SystemExit, match="has not finished"):
        TR.start(tmp_path, "bug")
    out = TR.start(tmp_path, None)
    assert (out / "TEST_RUN_STARTED.json").exists() and out.name == "runs_test"
    assert TR.start(tmp_path, None) == out and (out / "resumes.log").exists()  # resume before DONE
    (out / "TEST_RUN_DONE.json").write_text("{}")
    with pytest.raises(SystemExit, match="allows one re-run"):
        TR.start(tmp_path, None)
    rr = TR.start(tmp_path, "wrong file staged")
    assert rr.name == "runs_test_rerun"
    (rr / "TEST_RUN_DONE.json").write_text("{}")
    with pytest.raises(SystemExit, match="no further test runs"):
        TR.start(tmp_path, "again")


def test_unclear_gate_precision_and_recall():
    from types import SimpleNamespace

    import pandas as pd

    from app.ml.training.content_understanding.experiments.phase9 import test_run as TR

    f = pd.DataFrame({"true_split": ["test"] * 5 + ["train"], "gate_unclear": [1, 1, 0, 0, 1, 1],
                      "category": ["unclear", "beauty", "unclear", "beauty", "unclear", "unclear"],
                      "category_state": ["labeled"] * 6, "platform": ["INSTAGRAM"] * 3 + ["YOUTUBE"] * 3})  # fmt: skip
    g = TR.gate(SimpleNamespace(frame=f))
    assert (g["test_posts"], g["gold_unclear"], g["fired"], g["true_positives"]) == (5, 3, 3, 2)
    assert g["precision"] == pytest.approx(2 / 3) and g["recall"] == pytest.approx(2 / 3)


def test_diagnostics_slices_batches_and_abstain(tmp_path):
    """D174: the 26 Nov batch comes from the T001-T005 input files; slices and abstain counts."""
    import numpy as np
    import pandas as pd

    from app.ml.training.content_understanding.experiments.phase9 import diagnostics as DG

    for i, f in enumerate(DG.BATCH_FILES):
        (tmp_path / f).write_text(json.dumps([{"post_id": f"p{i}"}]))
    assert DG.batch_ids(tmp_path) == {"p0", "p1", "p2", "p3", "p4"}
    (tmp_path / DG.BATCH_ID_FILE).write_text("p1\np0\n")
    assert DG.batch_ids(tmp_path / DG.BATCH_ID_FILE) == {"p0", "p1"}
    assert DG.batch_record({"p0", "p1"})["posts"] == 2
    frame = pd.DataFrame({
        "post_id": ["p0", "p9", "p8", "p7"],
        "platform": ["YOUTUBE", "INSTAGRAM", "INSTAGRAM", "YOUTUBE"],
        "data_provenance": ["PUBLIC_OBSERVABLE", "SYNTHETIC", "PUBLIC_OBSERVABLE", "PUBLIC_OBSERVABLE"],
        "label_source": ["ai", "ai", "imported", "ai"],
    })  # fmt: skip
    s = DG.add_slices(frame, {"p0"})
    assert s.sl_label_batch.tolist() == ["ai_26nov", "ai_earlier", "imported", "ai_earlier"]
    assert s.sl_platform_provenance.tolist() == [
        "youtube public", "instagram synthetic", "instagram public", "youtube public"]  # fmt: skip
    assert "sl_label_batch" not in DG.add_slices(frame, None)
    res = DG.unclear_abstain(np.array([0.2, 0.9, 0.5]), 0.6, {"other": np.array([0.7, 0.1])})
    assert res["abstain"] == 2 and res["posts"] == 3
    assert res["comparison_abstain_rate"]["other"] == {"posts": 2, "abstain_rate": 0.5}
    val = {"all": {"A": 0.9, "C1": 0.8}, "sl_platform": {"youtube": {"A": 0.8, "C1": 0.7}}}
    test = {"all": {"A": 0.7, "C1": 0.75}, "sl_platform": {"youtube": {"A": 0.6, "C1": 0.7}},
            "sl_label_batch": {"ai_26nov": {"A": 0.5, "C1": 0.6}}}  # fmt: skip
    d = DG.drops(val, test)
    assert d["all"]["A"] == pytest.approx(-0.2) and d["sl_platform"]["youtube"]["C1"] == 0
    assert "sl_label_batch" not in d  # no batch on validation


def test_diagnostics_never_write_runs_test():
    from app.ml.training.content_understanding.experiments.phase9 import diagnostics as DG

    writes = {"write_text", "write_bytes", "to_parquet", "mkdir", "copy2", "save"}
    tree = ast.parse(Path(DG.__file__).read_text())
    for node in ast.walk(tree):  # no write call targets a path built from runs_test
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in writes:
                assert "runs_test" not in ast.unparse(node.func.value), ast.unparse(node)
    assert str(DG.OUT).endswith("runs_test_diagnostics")
