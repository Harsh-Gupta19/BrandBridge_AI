"""The A components of bundles v1.1 (plain arrays, ported unchanged): commercial intent (word +
char TF-IDF of the model input + structured features with the hashtag prior) and language (char
TF-IDF of the language input + romanised-Hindi ratio, language hashtag and script shares)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import regex
import scipy.sparse as sp

from app.ml.inference.content_bundles.bundle import BundleError, sha256
from app.ml.inference.content_bundles.components import LinearPart, Scaler, TfidfPart
from app.ml.inference.content_bundles.features import (
    SCRIPTS,
    STRUCTURED,
    romanised_hindi_ratio,
    script_shares,
)


def structured_rows(feats: pd.DataFrame, prior: np.ndarray) -> np.ndarray:
    f = feats.copy()
    shares = np.array([script_shares(t) for t in f.body_clean]).reshape(len(f), 3)
    for i, k in enumerate(SCRIPTS):
        f[f"script_{k}"] = shares[:, i]
    cols = []
    for c in STRUCTURED:
        x = f[c].to_numpy(dtype=np.float32)
        cols.append(np.log1p(x) if c.startswith(("n_", "mention", "body_tokens", "chars")) else x)
    return np.hstack([np.column_stack(cols), prior]).astype(np.float32)


@dataclass
class APart:
    dim: str
    labels: list[str]
    word: TfidfPart
    char: TfidfPart
    scaler: Scaler
    linear: LinearPart

    @classmethod
    def load(cls, folder: Path) -> APart:
        meta = json.loads((folder / "component.json").read_text())
        return cls(meta["dimension"], meta["labels"], TfidfPart.load(folder, "tfidf_word"),
                   TfidfPart.load(folder, "tfidf_char"), Scaler.load(folder, "structured_scaler"),
                   LinearPart.load(folder, "linear"))

    def proba(self, feats: pd.DataFrame, prior: np.ndarray) -> np.ndarray:
        texts = feats.model_input_256.to_numpy()
        S = structured_rows(feats, prior)
        X = sp.hstack([self.word.transform(texts), self.char.transform(texts),
                       sp.csr_matrix(self.scaler.apply(S))], format="csr", dtype=np.float32)
        return self.linear.proba(X)


@dataclass
class LanguagePart:
    labels: list[str]
    char: TfidfPart
    scaler: Scaler
    linear: LinearPart
    lexicon: dict[str, float]

    @classmethod
    def load(cls, folder: Path) -> LanguagePart:
        meta = json.loads((folder / "component.json").read_text())
        lex_file = folder / "romanised_hindi_v1.json"
        if sha256(lex_file) != meta["lexicon_sha256"]:
            raise BundleError("romanised-Hindi word list differs from its recorded hash")
        lex = json.loads(lex_file.read_text(encoding="utf-8"))["words"]
        return cls(meta["labels"], TfidfPart.load(folder, "tfidf_char"),
                   Scaler.load(folder, "extras_scaler"), LinearPart.load(folder, "linear"), lex)

    def extras(self, feats: pd.DataFrame) -> np.ndarray:
        texts = feats.language_input.fillna("")
        sh = np.array([script_shares(t) for t in texts]).reshape(len(texts), 3)
        no_letters = np.array([not regex.search(r"\p{L}", t) for t in texts], dtype=float)
        ratio = np.array([romanised_hindi_ratio(t, self.lexicon) for t in texts])
        return np.column_stack([ratio, feats.has_language_hashtag.to_numpy(float), sh,
                                no_letters]).astype(np.float32)

    def proba(self, feats: pd.DataFrame) -> np.ndarray:
        texts = feats.language_input.fillna("").to_numpy()
        X = sp.hstack([self.char.transform(texts), sp.csr_matrix(self.scaler.apply(self.extras(feats)))],
                      format="csr", dtype=np.float32)
        return self.linear.proba(X)
