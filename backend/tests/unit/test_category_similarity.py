"""Category prediction from embeddings: centroids, kNN votes, leave-one-out.

pytest tests/unit/test_category_similarity.py   (toy vectors, no model, no database)
"""

from __future__ import annotations

import numpy as np
import pytest

from app.ml.inference.category_similarity import CategoryIndex, parse_vector


def axis(i: int, dims: int = 6, noise: float = 0.0, seed: int = 0) -> list[float]:
    rng = np.random.default_rng(seed)
    v = np.zeros(dims)
    v[i] = 1.0
    v = v + noise * rng.normal(size=dims)
    return (v / np.linalg.norm(v)).tolist()


def toy_index() -> CategoryIndex:
    rows = []
    for n in range(5):  # five food creators near axis 0, five tech creators near axis 1
        rows.append((f"food{n}", f"Food {n}", ["food"], axis(0, noise=0.15, seed=n)))
        rows.append((f"tech{n}", f"Tech {n}", ["Tech"], axis(1, noise=0.15, seed=10 + n)))
    rows.append(("both", "Both", ["food", "tech"], axis(0, noise=0.0)))  # a food+tech creator
    rows.append(("blank", "Blank", [], axis(2)))  # no declared category: never counted
    return CategoryIndex.from_rows(rows)


def test_index_normalises_labels_and_builds_one_centroid_per_category() -> None:
    index = toy_index()
    assert index.categories == ["food", "tech"]  # most common first, lower-cased
    assert index.centroids.shape == (2, 6)
    assert np.allclose(np.linalg.norm(index.centroids, axis=1), 1.0)
    assert np.allclose(np.linalg.norm(index.vectors, axis=1), 1.0)


def test_predict_ranks_the_right_category_first_with_both_methods() -> None:
    index = toy_index()
    pred = index.predict(axis(1, noise=0.1, seed=99), k=5)
    assert pred.centroid[0][0] == "tech"
    assert pred.knn[0][0] == "tech"
    assert pytest.approx(sum(w for _, w in pred.knn)) == 1.0
    assert len(pred.neighbours) == 5
    assert all(index.labels[row] in (["tech"], ["food", "tech"]) for row, _ in pred.neighbours)


def test_knn_votes_are_split_across_a_voter_categories() -> None:
    index = toy_index()
    # The nearest to axis 0 exactly is "both" (food + tech): it casts half a vote each.
    pred = index.predict(axis(0), k=1)
    assert pred.neighbours[0][0] == index.ids.index("both")
    assert dict(pred.knn) == pytest.approx({"food": 0.5, "tech": 0.5})


def test_predict_row_scores_a_creator_without_itself() -> None:
    index = toy_index()
    row = index.ids.index("both")
    pred = index.predict_row(row, k=3)
    assert row not in [r for r, _ in pred.neighbours]
    assert len(pred.neighbours) == 3
    # The uncentred toy index: the stored vector fed back as a raw query finds itself first.
    raw = CategoryIndex.from_rows(
        [
            (i, n, c, v.tolist())
            for i, n, c, v in zip(index.ids, index.names, index.labels, index.vectors, strict=True)
        ],
        center=False,
    )
    assert raw.predict(raw.vectors[row], k=1).neighbours[0][0] == row


def test_leave_one_out_scores_only_labelled_creators_and_beats_the_majority_baseline() -> None:
    report = toy_index().leave_one_out(k=3, top=2)
    assert report["creators"] == 11  # "blank" is left out
    assert report["baseline_majority"]["category"] == "food"
    assert report["centroid"]["p_at_1"] >= 0.9
    assert report["knn"]["p_at_1"] >= 0.9
    assert report["knn"]["recall_at_2"] >= 0.9
    assert set(report["per_category"]) == {"food", "tech"}
    assert report["per_category"]["tech"]["creators"] == 6


def test_parse_vector_reads_pgvector_text() -> None:
    assert parse_vector("[0.5,-0.25,1]") == [0.5, -0.25, 1.0]
    assert parse_vector("[]") == []


def test_centering_removes_a_shared_component_and_keeps_predictions() -> None:
    # Every creator shares a big common direction (axis 5), as e5 vectors do.
    rows = []
    for n in range(4):
        rows.append(
            (
                f"food{n}",
                f"Food {n}",
                ["food"],
                (np.eye(6)[0] * 0.3 + np.eye(6)[5] * 3).tolist(),
            )
        )
        rows.append(
            (f"tech{n}", f"Tech {n}", ["tech"], (np.eye(6)[1] * 0.3 + np.eye(6)[5] * 3).tolist())
        )
    raw = CategoryIndex.from_rows(rows, center=False)
    centred = CategoryIndex.from_rows(rows, center=True)
    query = (np.eye(6)[0] * 0.3 + np.eye(6)[5] * 3).tolist()  # a food-like text
    # Raw cosines crowd near 1 for every creator; centred ones separate the two groups.
    raw_sims = [s for _, s in raw.predict(query, k=8).neighbours]
    centred_sims = [s for _, s in centred.predict(query, k=8).neighbours]
    assert min(raw_sims) > 0.98
    assert max(centred_sims) > 0.99 and min(centred_sims) < -0.9
    assert centred.predict(query, k=4).knn[0][0] == "food"
    assert centred.predict(query, k=4).centroid[0][0] == "food"
    assert centred.center and np.allclose(np.linalg.norm(centred.vectors, axis=1), 1.0)
