"""Categories from embeddings, with no trained model: how close is a text to each category?

Two label-free predictors over the current creator vectors (``creator_representations``):

- **centroid**: one unit vector per category, the mean of the vectors of creators who declare
  it; a text's score for a category is the cosine to that centroid.
- **kNN vote**: the k nearest creators vote for their declared categories, weighted by
  similarity and split across each voter's categories (a 4-category creator casts a quarter
  vote each); scores are shares that sum to 1.

``leave_one_out`` measures both against the declared categories of the 1,600+ creators we
have, each creator scored with itself removed from the index, so the number is honest.

**Centering (off by default).** e5 vectors share a large common component, so raw cosines
crowd into a narrow band (0.86-0.97). ``center=True`` subtracts the mean creator vector from
every creator vector *and* from each query, then renormalises, which spreads the band. Measured
on real captions it did **not** help (kNN P@1 72.5% -> 66.7% from one caption, 84.8% -> 83.3%
from five; the "lifestyle" catch-all suffers most), so it stays an option for experiments.

Pure NumPy over plain rows: no database, no encoder, no SQLAlchemy here. The caller (a script
today, a service later) loads the rows and encodes the text. Build Manual §3.1: routes never
import this directly.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

DEFAULT_K = 15


@dataclass(frozen=True)
class Prediction:
    centroid: list[tuple[str, float]]  # (category, cosine), best first
    knn: list[tuple[str, float]]  # (category, vote share), best first
    neighbours: list[tuple[int, float]]  # (row index in the index, cosine), nearest first


@dataclass
class CategoryIndex:
    ids: list[Any]
    names: list[str]
    labels: list[list[str]]
    vectors: np.ndarray  # (n, d), unit length
    center: bool = False
    mean: np.ndarray = field(default_factory=lambda: np.zeros(0))  # the raw mean vector
    categories: list[str] = field(default_factory=list)
    centroids: np.ndarray = field(default_factory=lambda: np.zeros((0, 0)))
    _sums: np.ndarray = field(default_factory=lambda: np.zeros((0, 0)), repr=False)
    _counts: np.ndarray = field(default_factory=lambda: np.zeros(0), repr=False)
    _membership: np.ndarray = field(default_factory=lambda: np.zeros((0, 0), bool), repr=False)

    @classmethod
    def from_rows(
        cls,
        rows: Iterable[tuple[Any, str, Sequence[str], Sequence[float]]],
        *,
        center: bool = False,
    ) -> CategoryIndex:
        """rows: (creator id, display name, declared categories, vector)."""
        ids, names, labels, vectors = [], [], [], []
        for creator_id, name, categories, vector in rows:
            ids.append(creator_id)
            names.append(name)
            labels.append(sorted({str(c).strip().lower() for c in categories if c}))
            vectors.append(np.asarray(vector, dtype=np.float32))
        if not vectors:
            raise ValueError("no creators to index")
        matrix = _unit(np.vstack(vectors))
        mean = matrix.mean(axis=0) if center else np.zeros(matrix.shape[1], dtype=np.float32)
        if center:
            matrix = _unit(matrix - mean)
        index = cls(ids, names, labels, matrix, center=center, mean=mean.astype(np.float32))
        index._build()
        return index

    def _build(self) -> None:
        counts = Counter(c for cats in self.labels for c in cats)
        self.categories = [c for c, _ in counts.most_common()]
        position = {c: i for i, c in enumerate(self.categories)}
        membership = np.zeros((len(self.labels), len(self.categories)), dtype=bool)
        for row, cats in enumerate(self.labels):
            for c in cats:
                membership[row, position[c]] = True
        self._membership = membership
        self._sums = membership.T.astype(np.float32) @ self.vectors  # (c, d)
        self._counts = membership.sum(axis=0).astype(np.float32)
        self.centroids = _unit(self._sums / self._counts[:, None])

    @property
    def size(self) -> int:
        return len(self.ids)

    def predict(self, vector: Sequence[float], *, k: int = DEFAULT_K) -> Prediction:
        """Scores for a RAW encoder vector (a new text): centred here like the index was."""
        v = _unit(np.asarray(vector, dtype=np.float32)[None, :])[0]
        if self.center:
            v = _unit((v - self.mean)[None, :])[0]
        return self._predict_centred(v, k=k, exclude=None)

    def predict_row(self, row: int, *, k: int = DEFAULT_K) -> Prediction:
        """Scores for a creator already in the index, scored without itself."""
        return self._predict_centred(self.vectors[row], k=k, exclude=row)

    def _predict_centred(self, v: np.ndarray, *, k: int, exclude: int | None) -> Prediction:
        centroids = self.centroids
        if exclude is not None:
            # Remove the excluded creator from the centroids of its own categories.
            sums = self._sums - np.outer(self._membership[exclude], self.vectors[exclude])
            counts = self._counts - self._membership[exclude]
            with np.errstate(invalid="ignore", divide="ignore"):
                centroids = _unit(sums / np.where(counts > 0, counts, 1)[:, None])
            centroids[counts == 0] = 0
        centroid_scores = centroids @ v
        centroid = sorted(
            zip(self.categories, centroid_scores.tolist(), strict=True), key=lambda x: -x[1]
        )

        sims = self.vectors @ v
        if exclude is not None:
            sims[exclude] = -np.inf
        k = min(k, self.size - (1 if exclude is not None else 0))
        nearest = np.argpartition(-sims, k - 1)[:k]
        nearest = nearest[np.argsort(-sims[nearest])]
        votes: Counter[str] = Counter()
        for row in nearest:
            cats = self.labels[row]
            if not cats:
                continue
            weight = max(float(sims[row]), 0.0) / len(cats)
            for c in cats:
                votes[c] += weight
        total = sum(votes.values()) or 1.0
        knn = [(c, w / total) for c, w in votes.most_common()]
        neighbours = [(int(row), float(sims[row])) for row in nearest]
        return Prediction(centroid, knn, neighbours)

    def leave_one_out(self, *, k: int = DEFAULT_K, top: int = 3) -> dict[str, Any]:
        """P@1 and Recall@top of both predictors against the declared categories, each
        creator scored with itself removed, plus a majority-class baseline and per-category
        hit rates (share of a category's creators that get it in their top ``top``)."""
        labelled = [i for i, cats in enumerate(self.labels) if cats]
        hits = {"centroid": [0, 0.0], "knn": [0, 0.0]}
        per_category = {m: Counter() for m in hits}
        declared = Counter(c for i in labelled for c in self.labels[i])
        majority = self.categories[0]
        baseline_p1 = sum(1 for i in labelled if majority in self.labels[i])
        for i in labelled:
            truth = set(self.labels[i])
            pred = self.predict_row(i, k=k)
            for method, ranking in (("centroid", pred.centroid), ("knn", pred.knn)):
                ranked = [c for c, _ in ranking]
                if ranked and ranked[0] in truth:
                    hits[method][0] += 1
                found = truth & set(ranked[:top])
                hits[method][1] += len(found) / len(truth)
                for c in found:
                    per_category[method][c] += 1
        n = len(labelled)
        return {
            "creators": n,
            "k": k,
            "top": top,
            "baseline_majority": {"category": majority, "p_at_1": baseline_p1 / n},
            "centroid": {
                "p_at_1": hits["centroid"][0] / n,
                f"recall_at_{top}": hits["centroid"][1] / n,
            },
            "knn": {"p_at_1": hits["knn"][0] / n, f"recall_at_{top}": hits["knn"][1] / n},
            "per_category": {
                c: {
                    "creators": declared[c],
                    f"centroid_hit_at_{top}": per_category["centroid"][c] / declared[c],
                    f"knn_hit_at_{top}": per_category["knn"][c] / declared[c],
                }
                for c in self.categories
            },
        }


def _unit(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms == 0, 1, norms)


def parse_vector(text: str) -> list[float]:
    """pgvector's text form '[0.1,0.2,...]' -> floats."""
    return [float(x) for x in text.strip("[] \n").split(",") if x]
