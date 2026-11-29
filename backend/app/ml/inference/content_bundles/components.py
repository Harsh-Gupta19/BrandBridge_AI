"""A's fitted parts as plain arrays, applied with NumPy (no pickles, no fitted sklearn objects).

TfidfPart reproduces sklearn's TfidfVectorizer.transform for a fixed vocabulary: counts from a
CountVectorizer with the same analyzer (no fitting), then sublinear tf (1 + log tf), idf, row L2
norm, in float32 as the fitted vectorizer did. LinearPart reproduces LogisticRegression
.predict_proba (softmax of X·coefᵀ + intercept) and places the fitted classes in the full label
space (labels never seen in training get probability 0, as `_proba_full` did).
"""

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import scipy.sparse as sp


@dataclass
class TfidfPart:
    analyzer: str  # "word" or "char_wb"
    ngram_range: tuple[int, int]
    vocabulary: list[str]  # term at each column
    idf: np.ndarray  # float32 (n_terms,)

    @classmethod
    def from_vectorizer(cls, vec) -> "TfidfPart":
        vocab = [None] * len(vec.vocabulary_)
        for term, j in vec.vocabulary_.items():
            vocab[j] = term
        return cls(vec.analyzer, tuple(vec.ngram_range), vocab, np.asarray(vec.idf_, np.float32))

    def transform(self, texts) -> sp.csr_matrix:
        from sklearn.feature_extraction.text import CountVectorizer

        cv = CountVectorizer(
            analyzer=self.analyzer,
            ngram_range=self.ngram_range,
            vocabulary={t: j for j, t in enumerate(self.vocabulary)},
            dtype=np.float32,
        )
        X = cv.transform(list(texts)).tocsr().astype(np.float32)
        np.log(X.data, X.data)
        X.data += 1
        X = X @ sp.diags(self.idf.astype(np.float32))
        X = sp.csr_matrix(X, dtype=np.float32)
        norms = np.sqrt(np.asarray(X.multiply(X).sum(1)).ravel()).astype(np.float32)
        norms[norms == 0] = 1
        return sp.csr_matrix(sp.diags(1 / norms) @ X, dtype=np.float32)

    def save(self, folder: Path, name: str) -> list[Path]:
        meta = {"analyzer": self.analyzer, "ngram_range": list(self.ngram_range),
                "vocabulary": self.vocabulary}  # fmt: skip
        j = folder / f"{name}.json"
        j.write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")
        n = folder / f"{name}_idf.npy"
        np.save(n, self.idf)
        return [j, n]

    @classmethod
    def load(cls, folder: Path, name: str) -> "TfidfPart":
        meta = json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
        return cls(meta["analyzer"], tuple(meta["ngram_range"]), meta["vocabulary"],
                   np.load(folder / f"{name}_idf.npy"))  # fmt: skip


@dataclass
class LinearPart:
    coef: np.ndarray  # (n_classes_fitted, n_features), the fitted dtype (float32 for float32 X)
    intercept: np.ndarray  # (n_classes_fitted,)
    classes: np.ndarray  # fitted class indices into the full label space
    n_labels: int

    @classmethod
    def from_classifier(cls, clf, n_labels: int) -> "LinearPart":
        return cls(np.asarray(clf.coef_), np.asarray(clf.intercept_),
                   np.asarray(clf.classes_, np.int64), n_labels)  # fmt: skip

    def proba(self, X) -> np.ndarray:
        """As sklearn: decision in the coefficients' dtype; binary = expit, else softmax."""
        z = np.asarray(X @ self.coef.T, dtype=self.coef.dtype) + self.intercept
        if self.coef.shape[0] == 1:
            p1 = 1 / (1 + np.exp(-z[:, 0]))
            p = np.column_stack([1 - p1, p1])
        else:
            z = z - z.max(1, keepdims=True)
            np.exp(z, z)
            p = z / z.sum(1, keepdims=True)
        out = np.zeros((p.shape[0], self.n_labels))
        out[:, self.classes] = p
        return out

    def save(self, folder: Path, name: str) -> list[Path]:
        f = folder / f"{name}.npz"
        np.savez(f, coef=self.coef, intercept=self.intercept, classes=self.classes,
                 n_labels=np.array(self.n_labels))  # fmt: skip
        return [f]

    @classmethod
    def load(cls, folder: Path, name: str) -> "LinearPart":
        z = np.load(folder / f"{name}.npz")
        return cls(z["coef"], z["intercept"], z["classes"], int(z["n_labels"]))


@dataclass
class Scaler:
    mean: np.ndarray
    sd: np.ndarray  # already + 1e-6, as in training

    def apply(self, S: np.ndarray) -> np.ndarray:
        return ((S - self.mean) / self.sd).astype(np.float32)

    def save(self, folder: Path, name: str) -> list[Path]:
        f = folder / f"{name}.npz"
        np.savez(f, mean=self.mean, sd=self.sd)
        return [f]

    @classmethod
    def load(cls, folder: Path, name: str) -> "Scaler":
        z = np.load(folder / f"{name}.npz")
        return cls(z["mean"], z["sd"])
