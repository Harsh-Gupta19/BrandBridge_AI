"""Sparse features: fitted exclusively on eligible classifier Train records."""

import numpy as np
from scipy import sparse
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import StandardScaler

from .config import NUMERIC


def numeric(rows, order=NUMERIC):
    return np.array(
        [
            [
                r["script_shares"][name]
                if name in ("Latin", "Devanagari", "other_indic")
                else r[name]
                for name in order
            ]
            for r in rows
        ],
        dtype=np.float64,
    ).reshape(-1, len(order))


class Features:
    def __init__(self, feature_order=None):
        self.feature_order = list(feature_order or NUMERIC)
        self.vectorizer = TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=(1, 4),
            min_df=3,
            sublinear_tf=True,
            lowercase=True,
        )
        self.scaler = StandardScaler()

    def fit(self, rows):
        if not rows or any(r["split"] != "train" or not r["train"] for r in rows):
            raise ValueError("Feature fit requires eligible Train only")
        self.vectorizer.fit([r["lang_text"] for r in rows])
        self.scaler.fit(numeric(rows, self.feature_order))
        return self

    def transform(self, rows):
        if not rows:
            return sparse.csr_matrix(
                (
                    0,
                    len(self.vectorizer.vocabulary_)
                    + len(getattr(self, "feature_order", NUMERIC)),
                )
            )
        chars = self.vectorizer.transform([r["lang_text"] for r in rows])
        return sparse.hstack(
            [
                chars,
                sparse.csr_matrix(
                    self.scaler.transform(
                        numeric(rows, getattr(self, "feature_order", NUMERIC))
                    )
                ),
            ],
            format="csr",
        )
