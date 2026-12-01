"""RQ1 agreement metrics and Gate 1 (Matching v2 P1-B)."""

import pytest

from app.ml.training.campaign_annotation import rq1 as rq
from app.ml.training.campaign_annotation.config import DIMENSIONS


def test_set_counts_and_micro_f1_treat_not_stated_as_empty():
    assert rq.set_counts(["a", "b"], ["b", "c"]) == rq.Counts(1, 1, 1)
    counts = [rq.set_counts([], []), rq.set_counts(["a"], ["a"]), rq.set_counts(["a"], [])]
    assert rq.micro_f1(counts) == pytest.approx(2 / 3)  # tp 1, fp 1, fn 0
    assert rq.micro_f1([rq.Counts()]) is None


def test_values_read_both_formats():
    assert rq.claude_values({"intent": [{"id": "x", "confidence": 1}]}, "intent") == ["x"]
    assert rq.claude_values({"intent": "not_stated"}, "intent") == []
    assert rq.gold_values({"intent": "not_stated"}, "intent") == []
    assert rq.gold_values({"intent": ["y"]}, "intent") == ["y"]
    with pytest.raises(ValueError):
        rq.gold_values({}, "intent")


def test_agreement_top1_and_ci():
    pairs = [(["a", "b"], ["a"]), (["b"], ["a", "b"]), ([], []), (["c"], [])]
    out = rq.agreement(pairs, ranked=True, resamples=200)
    assert (out["tp"], out["fp"], out["fn"]) == (2, 2, 1)
    assert out["f1"] == pytest.approx(round(4 / 7, 3))
    assert out["top1"] == 0.5  # a=a, b!=a, not_stated=not_stated, c!=not_stated
    lo, hi = out["f1_ci95"]
    assert 0 <= lo <= out["f1"] <= hi <= 1
    assert out["both_not_stated"] == 1


def test_bootstrap_is_seeded():
    counts = [rq.Counts(1, 0, 1), rq.Counts(0, 1, 0), rq.Counts(2, 0, 0)]
    assert rq.bootstrap_f1(counts, resamples=100) == rq.bootstrap_f1(counts, resamples=100)


def test_disagreements_are_aggregates():
    pairs = [(["a"], ["b"]), (["a"], ["b"]), ([], ["c"])]
    out = rq.disagreements(pairs, ranked=True)
    assert out["missed_by_claude"][0] == ("b", 2)
    assert ("not_stated (claude)", 1) in out["added_by_claude"]
    assert out["top1_swaps_gold_to_claude"][0] == ("b -> a", 2)


def _records(n):
    claude, gold, strata = {}, {}, {}
    for i in range(n):
        ref = f"c{i}"
        claude[ref] = {d: [{"id": f"{d}_x"}] for d in DIMENSIONS}
        gold[ref] = {d: [f"{d}_x"] for d in DIMENSIONS}
        gold[ref]["intent"] = ["other"] if i % 2 else ["intent_x"]
        strata[ref] = {"split": "train" if i < 3 else "test", "style": "formal"}
    return claude, gold, strata


def test_rq1_report_and_gate():
    claude, gold, strata = _records(6)
    report = rq.rq1(claude, gold, strata, resamples=50)
    assert report["dimensions"]["subcategories"]["f1"] == 1.0
    assert report["dimensions"]["intent"]["f1"] == 0.5
    assert set(report["by_split"]["intent"]) == {"train", "test"}
    assert report["group_sizes"]["by_split"] == {"test": 3, "train": 3}
    gate = rq.gate_1(report)
    assert gate["dropped"] == ["intent"]
    assert "subcategories" in gate["passed"]


def test_rq1_refuses_missing_claude_record():
    claude, gold, strata = _records(2)
    del claude["c0"]
    with pytest.raises(ValueError):
        rq.rq1(claude, gold, strata, resamples=10)
