"""Phase 8: hiding labels, few-shot sampling, add-back and the few-shot metrics."""

import numpy as np
import pandas as pd
import pytest

from app.ml.training.content_understanding.experiments.phase8 import fewshot as FS
from app.ml.training.content_understanding.experiments.phase8 import hidden as HD

R, OTHER = HD.HIDDEN["subcategory"], HD.OTHER


def _frame():
    n = 12
    return pd.DataFrame({
        "post_id": [f"p{i}" for i in range(n)],
        "creator_pid": [f"c{i // 2}" for i in range(n)],
        "split": ["train"] * 10 + ["validation"] * 2,
        "subcategory": [R, "food_and_cooking__recipes"] * 6,
        "subcategory_state": "labeled",
        "subject_tags": [["street_food", "chaat"], ["street_food"]] * 6,
        "subject_tags_state": "labeled",
        "editorial_format": [["comparison"], ["review"]] * 6,
        "editorial_format_state": "labeled",
    })  # fmt: skip


def test_hide_changes_train_only():
    f = _frame()
    h = HD.hide(f)
    tr, va = (f.split == "train").to_numpy(), (f.split == "validation").to_numpy()
    assert (h.subcategory[tr] != R).all() and (
        h.subcategory[tr & (f.subcategory == R)] == OTHER
    ).all()
    assert all("street_food" not in t for t in h.subject_tags[tr])
    assert all("comparison" not in t for t in h.editorial_format[tr])
    assert h.loc[va].equals(f.loc[va])  # validation keeps its gold


def test_examples_are_distinct_creators_and_deterministic():
    f = _frame()
    a = HD.examples(f, "subject_tags", 3, 0)
    assert len(a) == 3 and len(set(f.creator_pid.iloc[a])) == 3
    assert np.array_equal(a, HD.examples(f, "subject_tags", 3, 0))
    assert (f.split.iloc[a] == "train").all() and len(HD.examples(f, "subject_tags", 0, 0)) == 0


def test_add_back_restores_only_the_examples():
    f = _frame()
    h = HD.hide(f)
    rows = np.array([0, 2])
    back = HD.add_back(h, f, "subcategory", rows)
    assert (back.subcategory.iloc[rows] == R).all() and (back.subcategory.iloc[4] == OTHER)
    back_t = HD.add_back(h, f, "subject_tags", np.array([1]))
    assert back_t.subject_tags.iloc[1] == ["street_food"] and back_t.subject_tags.iloc[3] == []


def test_ap_and_f1_report_how_they_decided():
    val = pd.DataFrame({
        "editorial_format": [["comparison"], ["review"], ["comparison"], ["review"]],
        "editorial_format_state": "labeled", "sample_weight": 1.0,
        "creator_pid": ["a", "b", "c", "d"],
    })  # fmt: skip
    score = np.array([0.9, 0.1, 0.8, 0.2])
    out = FS.ap_and_f1("editorial_format", val, score, np.array([True, False, True, False]))
    assert out["ap"] == pytest.approx(1.0) and out["f1"] == pytest.approx(1.0)
    assert out["f1_decision"] == "own decision"
    assert "cross-fitted" in FS.ap_and_f1("editorial_format", val, score, None)["f1_decision"]


def test_discovery_cluster_matching_and_keywords():
    from app.ml.training.content_understanding.experiments.phase8 import discovery as DS

    labels = np.array([0, 0, 0, 1, 1, -1])
    pos = np.array([True, True, False, False, False, True])
    b = DS.best_cluster(labels, pos)
    assert (
        b["cluster"] == 0
        and b["purity"] == pytest.approx(2 / 3)
        and b["recall"] == pytest.approx(2 / 3)
    )
    clusters = [
        {"cluster": 0, "keywords": ["street", "food", "chaat"]},
        {"cluster": 1, "keywords": ["gym"]},
    ]
    r = DS.rediscovered(clusters, ["street_food", "yoga_poses"])
    assert r == {"candidates": 2, "rediscovered": 1, "matches": {"street_food": 0}}
    texts = pd.Series(["chaat stall"] * 6 + ["secretname stall"])
    creators = np.array([f"c{i}" for i in range(6)] + ["c0"])
    kw = DS.keywords(texts, creators, np.zeros(7, int))
    assert "chaat" in kw[0] and "secretname" not in kw[0]  # used by fewer than 5 creators


def test_balanced_head_update_gives_the_new_class_the_average_class_mass():
    from app.ml.training.content_understanding.experiments.phase8.balanced import balance_new_class

    y = np.array([0, 0, 0, 0, 1, 1, 2])  # class 2 = the new class with k = 1
    w = np.array([1.0, 1.0, 1.0, 1.0, 2.0, 2.0, 0.5])
    out = balance_new_class(y, w, 2)
    assert out[y == 2].sum() == pytest.approx(4.0)  # mean of the other classes' mass (4, 4)
    assert np.array_equal(out[y != 2], w[y != 2])  # other classes unchanged
    assert np.array_equal(balance_new_class(y, w, 5), w)  # absent class: nothing to rescale
