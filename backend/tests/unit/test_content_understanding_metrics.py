"""Experiment metrics, thresholds and run folders (synthetic data; no dataset needed)."""

import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import f1_score

from app.ml.training.content_understanding.experiments import metrics as M
from app.ml.training.content_understanding.experiments import runs as R
from app.ml.training.content_understanding.experiments import thresholds as T
from app.ml.training.content_understanding.experiments.labels import DimSpec


def frame(n, seed=0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        {
            "creator_pid": [f"c{i}" for i in rng.integers(0, 30, n)],
            "platform": rng.choice(["INSTAGRAM", "YOUTUBE"], n),
            "sample_weight": rng.choice([1.0, 0.5, 0.25], n),
        }
    )


def single_spec(L=4, measurable=None):
    return DimSpec("category", tuple(f"l{i}" for i in range(L)), tuple(measurable or [True] * L))


def test_single_label_f1_matches_sklearn_weighted():
    rng = np.random.default_rng(1)
    n, L = 600, 4
    f = frame(n)
    spec = single_spec(L)
    f["category"] = [f"l{i}" for i in rng.integers(0, L, n)]
    scores = rng.random((n, L))
    out = M.evaluate(spec, f, scores, n_boot=200)
    gold, pred = spec.gold(f), scores.argmax(1)
    exp_macro = f1_score(gold, pred, average="macro", sample_weight=f.sample_weight)
    exp_micro = f1_score(gold, pred, average="micro", sample_weight=f.sample_weight)
    pooled = out["subsets"]["pooled"]
    assert pooled["macro_f1"]["value"] == pytest.approx(exp_macro)
    assert pooled["micro_f1"]["value"] == pytest.approx(exp_micro)
    lo, hi = pooled["macro_f1"]["ci95"]
    assert lo <= pooled["macro_f1"]["value"] <= hi
    ig = out["subsets"]["instagram"]["macro_f1"]["value"]
    yt = out["subsets"]["youtube"]["macro_f1"]["value"]
    assert out["subsets"]["platform_mean"]["macro_f1"]["value"] == pytest.approx((ig + yt) / 2)


def test_headline_macro_uses_measurable_labels_only():
    rng = np.random.default_rng(2)
    n = 400
    f = frame(n)
    f["category"] = [f"l{i}" for i in rng.integers(0, 3, n)]
    scores = rng.random((n, 3))
    spec = single_spec(3, [True, True, False])
    gold, pred = spec.gold(f), scores.argmax(1)
    exp = f1_score(gold, pred, labels=[0, 1], average="macro", sample_weight=f.sample_weight)
    out = M.evaluate(spec, f, scores, n_boot=50)
    assert out["subsets"]["pooled"]["macro_f1"]["value"] == pytest.approx(exp)
    assert [r["label"] for r in out["low_support_labels"]] == ["l2"]


def test_multi_label_f1_and_top2_rule():
    rng = np.random.default_rng(3)
    n, L = 500, 5
    f = frame(n)
    gold = rng.random((n, L)) > 0.7
    gold[np.arange(n), rng.integers(0, L, n)] = True
    f["editorial_format"] = [[f"l{j}" for j in np.flatnonzero(g)] for g in gold]
    spec = DimSpec("editorial_format", tuple(f"l{i}" for i in range(L)), (True,) * L)
    scores = rng.random((n, L))
    pred = M.predict(spec, scores, np.full(L, 0.2))
    assert pred.sum(1).max() <= 2
    out = M.evaluate(spec, f, scores, np.full(L, 0.2), n_boot=50)
    exp = f1_score(gold, pred, average="micro", sample_weight=f.sample_weight)
    assert out["subsets"]["pooled"]["micro_f1"]["value"] == pytest.approx(exp)
    assert 0 <= out["subsets"]["pooled"]["secondary"]["recall_at_2"] <= 1


def test_paired_difference_of_identical_systems_is_zero():
    rng = np.random.default_rng(4)
    n = 300
    f = frame(n)
    f["category"] = [f"l{i}" for i in rng.integers(0, 4, n)]
    s = rng.random((n, 4))
    out = M.paired_difference(single_spec(), f, s, s, n_boot=100)
    assert out["subsets"]["pooled"]["diff"] == 0 and not out["subsets"]["pooled"]["significant"]
    better = s.copy()
    better[np.arange(n), single_spec().gold(f)] += 5
    out = M.paired_difference(single_spec(), f, better, s, n_boot=100)
    assert out["subsets"]["pooled"]["significant"] and out["subsets"]["pooled"]["diff"] > 0


def test_threshold_cross_fit_uses_the_other_fold():
    rng = np.random.default_rng(5)
    n = 400
    creators = np.array([f"c{i}" for i in rng.integers(0, 40, n)])
    gold = rng.random((n, 2)) > 0.6
    scores = np.clip(gold * 0.6 + rng.random((n, 2)) * 0.5, 0, 1)
    per_post, fitted = T.cross_fit(gold, scores, np.ones(n), creators)
    folds = np.array([T.creator_fold(c) for c in creators])
    assert np.allclose(per_post[folds == 0], fitted["fold_1"]) and np.allclose(
        per_post[folds == 1], fitted["fold_0"]
    )


def test_run_folder_writes_config_first_and_index(tmp_path):
    run = R.Run.start(
        tmp_path,
        phase="p3",
        approach="B0",
        variant="majority",
        dimension="category",
        seed=13,
        config={"x": 1},
        inputs={"dataset": "abc"},
    )
    assert (run.folder / "config.yaml").exists() and (
        run.folder / "status"
    ).read_text() == "running\n"
    rng = np.random.default_rng(6)
    f = frame(100)
    f["category"] = [f"l{i}" for i in rng.integers(0, 4, 100)]
    scores = rng.random((100, 4))
    run.finish(
        M.evaluate(single_spec(), f, scores, n_boot=20),
        range(100),
        scores,
        ["l0", "l1", "l2", "l3"],
    )
    failed = R.Run.start(
        tmp_path,
        phase="p3",
        approach="A",
        variant="x",
        dimension="category",
        seed=13,
        config={"y": 2},
        inputs={},
    )
    failed.fail(ValueError("boom"))
    index = pd.read_parquet(tmp_path / R.INDEX).set_index("run_id")
    assert (
        index.loc[run.run_id, "status"] == "done" and index.loc[failed.run_id, "status"] == "failed"
    )
    assert pd.read_parquet(run.folder / "predictions_val.parquet").shape == (100, 5)
    out = tmp_path / "git_results"
    assert R.export_to_git(tmp_path, out) == 1 and (out / run.run_id / "metrics.json").exists()


# ---------- approach helpers ----------


def test_parent_consistent_picks_a_child_of_the_predicted_category():
    from app.ml.training.content_understanding.experiments import approaches as ap
    from app.ml.training.content_understanding.experiments.labels import spec

    sub, cat = spec("subcategory"), spec("category")
    rng = np.random.default_rng(7)
    scores = rng.random((50, len(sub.labels)))
    cat_scores = rng.random((50, len(cat.labels)))
    out, cats = ap.parent_consistent(scores, cat_scores)
    P = ap._parent_matrix()
    assert (cats == cat_scores.argmax(1)).all()
    assert (P[out.argmax(1), cats] == 1).all()
    assert np.allclose(out.sum(1), 1)


def test_sqrt_class_weights_and_weak_negatives():
    from app.ml.training.content_understanding.experiments import approaches as ap

    y = np.array([0, 0, 0, 0, 1])
    w = ap.sqrt_class_weights(y, np.ones(5), 2)
    assert w[4] == pytest.approx(2 * w[0]) and np.average(w) == pytest.approx(1)
    Y = np.array([[True, False], [False, True]])
    assert ap._multi_weights(Y, np.array([1.0, 0.5]), 0.3).tolist() == [[1.0, 0.3], [0.15, 0.5]]


def test_trial_budget_never_exceeds_20():
    from app.ml.training.content_understanding.experiments.phase3 import grid

    for approach, variant in [
        ("A", "tfidf-lr"),
        ("B", "probe"),
        ("B", "knn"),
        ("B", "mlp"),
        ("B+", "mlp"),
        ("Z", "name"),
        ("B0", "majority"),
    ]:
        for multi in (False, True):
            assert 1 <= len(grid(approach, variant, multi)) <= 20


def test_no_prediction_counts_as_a_miss():
    f = frame(4)
    f["category"] = ["l0", "l0", "l1", "l1"]
    scores = np.array([[0.0, 0, 0, 0], [1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 0]])
    assert M.predict(single_spec(), scores).tolist() == [-1, 0, 1, -1]
    out = M.evaluate(single_spec(), f, scores, n_boot=10)
    assert out["subsets"]["pooled"]["micro_f1"]["value"] == pytest.approx(
        f1_score(
            [0, 0, 1, 1],
            [-1, 0, 1, -1],
            labels=[0, 1, 2, 3],
            average="micro",
            sample_weight=f.sample_weight,
        )
    )


# ---------- production reference mapping ----------


def test_production_decisions_map_to_our_labels():
    from types import SimpleNamespace as NS

    from app.ml.training.content_understanding.experiments.labels import spec
    from app.ml.training.content_understanding.experiments.prod_reference import score_matrix

    lab = lambda i, s: NS(id=i, score=s)  # noqa: E731
    completed = NS(
        status="completed",
        category_top3=[lab("food_and_cooking", 0.7), lab("travel", 0.2)],
        subcategory=lab("food_and_cooking__recipes", 0.6),
        subject_tags=[lab("breakfast", 0.8)],
        editorial_format=[],
        intent=lab("unclear", 0.9),
    )
    gated = NS(
        status="gated",
        category_top3=[],
        subcategory=None,
        subject_tags=[],
        editorial_format=[],
        intent=None,
    )
    preds = {
        "01": [completed, gated],
        "02": [
            NS(
                commercial_intent="brand_sponsored",
                probabilities={"organic": 0.6, "brand_sponsored": 0.3},
            ),
            NS(commercial_intent=None, probabilities={}),
        ],
        "03": [NS(language_group="hinglish", score=0.7), NS(language_group=None, score=None)],
    }
    cat = score_matrix("category", preds)
    assert spec("category").labels[cat[0].argmax()] == "food_and_cooking" and cat[1].max() == 0
    assert score_matrix("intent", preds).max() == 0  # `unclear` is not a head class: no prediction
    com = score_matrix("commercial_intent", preds)
    assert (
        spec("commercial_intent").labels[com[0].argmax()] == "brand_sponsored"
    )  # final decision wins
    tags = score_matrix("subject_tags", preds)
    assert (
        tags[0, spec("subject_tags").index["breakfast"]] == pytest.approx(0.8)
        and tags[1].max() == 0
    )
    assert spec("language").labels[score_matrix("language", preds)[0].argmax()] == "hinglish"


# ---------- approach A on Colab: parallel == serial, merging runs ----------


def test_parallel_fits_equal_serial_fits_exactly():
    import scipy.sparse as sp
    from joblib import Parallel, delayed

    from app.ml.training.content_understanding.experiments import approaches as ap

    rng = np.random.default_rng(11)
    X = sp.random(300, 400, density=0.05, random_state=11, format="csr", dtype=np.float32)
    y = rng.integers(0, 4, 300)
    w = rng.choice([1.0, 0.5], 300)
    serial = [ap.fit_single(X[:200], y[:200], w[:200], X[200:], C, 300, 13, 4) for C in (0.5, 2.0)]
    from app.ml.training.content_understanding.experiments import phase3

    # as run_A: results arrive in any order, tagged with their position (D100)
    par = dict(
        Parallel(n_jobs=2, backend="loky", max_nbytes="1K", return_as="generator_unordered")(
            delayed(phase3._indexed)(
                i, ap.fit_single, X[:200], y[:200], w[:200], X[200:], C, 300, 13, 4
            )
            for i, C in enumerate((0.5, 2.0))
        )
    )
    assert sorted(par) == [0, 1]
    assert all(np.array_equal(serial[i], par[i]) for i in (0, 1))
    yb = (y == 1).astype(int)
    s1 = ap.fit_binary(X[:200], yb[:200], w[:200], X[200:], 1.0, 300, 13)
    (s2,) = Parallel(n_jobs=2, backend="loky", max_nbytes="1K")(
        [delayed(ap.fit_binary)(X[:200], yb[:200], w[:200], X[200:], 1.0, 300, 13)]
    )
    assert np.array_equal(s1, s2)


def test_merge_runs_copies_missing_and_keeps_finished_rows(tmp_path):
    src, dst = tmp_path / "colab", tmp_path / "local"
    for root, status in ((src, "done"), (dst, "running")):
        root.mkdir()
        (root / "r1").mkdir()
        (root / "r1" / "status").write_text(status + "\n")
        pd.DataFrame([{"run_id": "r1", "status": status}]).to_parquet(root / R.INDEX, index=False)
    (src / "r2").mkdir()
    pd.DataFrame(
        [{"run_id": "r1", "status": "done"}, {"run_id": "r2", "status": "done"}]
    ).to_parquet(src / R.INDEX, index=False)
    out = R.merge_runs(src, dst)
    merged = pd.read_parquet(dst / R.INDEX).set_index("run_id")
    assert out["copied_folders"] == 1 and (dst / "r2").exists()
    assert merged.loc["r1", "status"] == "done" and len(merged) == 2


def test_safe_jobs_respects_memory_and_cores(monkeypatch):
    import psutil

    from app.ml.training.content_understanding.experiments import phase3

    monkeypatch.setattr(psutil, "virtual_memory", lambda: type("M", (), {"available": 46e9})())
    monkeypatch.setattr("os.cpu_count", lambda: 8)
    assert phase3.safe_jobs(-1, 7.6) == 5  # (46 - 8) // 7.6
    assert phase3.safe_jobs(-1, 9.5) == 4  # a subcategory fit
    assert phase3.safe_jobs(-1, 1.0) == 8  # capped by cores
    assert phase3.safe_jobs(2, 1.0) == 2
    assert phase3.safe_jobs(-1, 100.0) == 1  # never below one worker


def test_structured_verdict_needs_a_significant_pooled_change():
    from app.ml.training.content_understanding.experiments.leaderboard import structured_verdict

    def row(diff, sig):
        return {"subsets": {"pooled": {"diff": diff, "significant": sig}}}

    assert structured_verdict([]) == "no clear effect"
    assert structured_verdict([row(0.02, False), row(-0.01, False)]) == "no clear effect"
    assert structured_verdict([row(0.02, True), row(-0.01, False)]) == "helps"
    assert structured_verdict([row(-0.02, True), row(0.0, False)]) == "hurts"
    assert structured_verdict([row(0.02, True), row(-0.02, True)]) == "mixed"
    knn = {**row(-0.3, True), "head": "knn"}
    assert structured_verdict([row(0.02, True), knn]) == "helps"  # kNN is not counted


def test_snapshot_examples_quote_synthetic_posts_only():
    from types import SimpleNamespace

    from app.ml.training.content_understanding.experiments import leaderboard as lb

    dims = ("category", "subcategory", "intent", "commercial_intent", "language")
    rows = []
    for i in range(6):
        prov = "SYNTHETIC" if i % 2 else "PUBLIC_OBSERVABLE"
        rows.append(
            {
                "post_id": f"p{i}",
                "platform": "INSTAGRAM" if i % 2 else "YOUTUBE",
                "data_provenance": prov,
                "body_clean": f"post {i} by SomeChannelName with enough words to be quoted here",
                **{d: None for d in dims},
                **{f"{d}_state": "not_annotated" for d in dims},
            }
        )
    frame = pd.DataFrame(rows)
    data = SimpleNamespace(frame=frame, validation=np.ones(len(frame), bool))
    board = {"dimensions": {d: {"rows": []} for d in dims}}
    ex = lb.examples(data, board, n=8)
    assert len(ex) == 3
    assert {e["provenance"] for e in ex} == {"SYNTHETIC"}


def test_best_candidate_skips_the_production_reference():
    from app.ml.training.content_understanding.experiments.leaderboard import best_candidate

    rows = [{"approach": "REF", "system": "ref"}, {"approach": "A", "system": "a"}]
    assert best_candidate(rows)["system"] == "a"
    assert best_candidate(rows[:1]) is None


def test_reference_threshold_matches_the_production_reference():
    from app.ml.training.content_understanding.experiments import leaderboard, prod_reference

    assert leaderboard.REF_THRESHOLD == prod_reference.EPS


def test_bootstrap_p_and_multiple_comparison_adjustments():
    from app.ml.training.content_understanding.experiments import metrics as M

    assert M.bootstrap_p(np.full(999, 0.1)) == pytest.approx(2 / 1000)
    assert M.bootstrap_p(np.array([-1.0, 1.0] * 500)) == 1.0
    p = [0.01, 0.04, 0.03, 0.005]
    assert M.holm(p) == pytest.approx([0.03, 0.06, 0.06, 0.02])
    assert M.benjamini_hochberg(p) == pytest.approx([0.02, 0.04, 0.04, 0.02])
