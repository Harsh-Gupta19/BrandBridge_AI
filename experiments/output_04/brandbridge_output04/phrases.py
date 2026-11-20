"""Offline phrase-vector cache, c-TF-IDF labels and KeyBERT-style MMR."""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

import numpy as np
from scipy import sparse
from sklearn.feature_extraction.text import CountVectorizer
from sklearn.preprocessing import normalize as l1_normalize

from experiments.output_01.portable.brandbridge_output01.embedding_cache import (
    atomic_json,
)
from experiments.output_01.portable.brandbridge_output01.embedding_runtime import (
    FrozenE5,
)
from experiments.output_01.portable.brandbridge_output01.reader import digest

from .config import REVISION
from .text import phrases


def token_ngrams(words):
    return [
        phrase
        for n in [1, 2]
        for phrase in [" ".join(words[i : i + n]) for i in range(len(words) - n + 1)]
    ]


def ctfidf(topics, token_rows):
    if not topics:
        return []
    vectorizer = CountVectorizer(analyzer=token_ngrams, min_df=3, lowercase=False)
    try:
        matrix = vectorizer.fit_transform(token_rows)
    except ValueError as exc:
        if "empty vocabulary" not in str(exc) and "After pruning" not in str(exc):
            raise
        return [[] for _ in topics]
    names = vectorizer.get_feature_names_out()
    counts = sparse.vstack(
        [sparse.csr_matrix(matrix[t["member_indices"]].sum(axis=0)) for t in topics],
        format="csr",
    )
    average = float(np.asarray(counts.sum(axis=1)).mean())
    total = np.asarray(counts.sum(axis=0)).ravel()
    idf = np.log1p(
        np.divide(
            average, total, out=np.zeros_like(total, dtype=float), where=total > 0
        )
    )
    tf = l1_normalize(counts, norm="l1", axis=1).multiply(idf).tocsr()
    result = []
    for i in range(len(topics)):
        row = tf.getrow(i)
        entries = sorted(
            zip(row.indices, row.data, strict=True), key=lambda x: (-x[1], names[x[0]])
        )[:10]
        result.append(
            [{"phrase": str(names[j]), "score": float(value)} for j, value in entries]
        )
    return result


def mmr(candidates, vectors, document, top_n=10, diversity=0.5, floor=-1.0):
    if not candidates:
        return []
    if len(candidates) != len(set(candidates)):
        raise ValueError("MMR candidates must be distinct")
    x = np.asarray(vectors, dtype=np.float32)
    similarity = x @ document
    available = {i for i, value in enumerate(similarity) if value >= floor}
    chosen = []
    scores = []
    redundancy = None
    while available and len(chosen) < top_n:
        objective = (
            similarity
            if redundancy is None
            else (1 - diversity) * similarity - diversity * redundancy
        )
        best = min(available, key=lambda i: (-float(objective[i]), candidates[i]))
        scores.append(float(objective[best]))
        chosen.append(best)
        available.remove(best)
        pairwise = x @ x[best]
        redundancy = (
            pairwise if redundancy is None else np.maximum(redundancy, pairwise)
        )
    return [
        {
            "phrase": candidates[i],
            "score": float(similarity[i]),
            "mmr_score": float(score),
        }
        for i, score in zip(chosen, scores, strict=True)
    ]


class PhraseCache:
    def __init__(self, root, config, encoder=None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.config = config
        self.encoder = encoder
        self.values = {}
        self.encoded = 0
        self.seconds = 0.0
        self.lengths = []
        contract = {
            "encoder_revision": REVISION,
            "prefix": "query: ",
            "max_length": 128,
            "dimension": 384,
            "dtype": "float32",
            "pool": "attention_mask_mean_L2",
        }
        meta = self.root / "contract.json"
        if meta.exists() and json.loads(meta.read_text()) != contract:
            raise ValueError("Phrase cache identity mismatch")
        if not meta.exists():
            atomic_json(meta, contract)
        for path in sorted(self.root.glob("chunk_*.json")):
            info = json.loads(path.read_text())
            array = self.root / info["file"]
            if (
                array.resolve().parent != self.root.resolve()
                or digest(array) != info["sha256"]
            ):
                raise ValueError("Corrupt phrase cache chunk")
            vectors = np.load(array, allow_pickle=False)
            if (
                vectors.shape != (len(info["phrases"]), 384)
                or not np.isfinite(vectors).all()
                or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-4)
            ):
                raise ValueError("Invalid phrase cache vectors")
            for phrase, vector in zip(info["phrases"], vectors, strict=True):
                if phrase in self.values:
                    raise ValueError("Duplicate phrase cache identity")
                self.values[phrase] = vector

    def ensure(self, phrases_needed):
        missing = sorted(set(phrases_needed) - set(self.values))
        if missing and self.encoder is None:
            raise ValueError("Offline phrase encoder required for uncached candidates")
        for offset in range(0, len(missing), self.config["encoder_batch_size"]):
            chunk = missing[offset : offset + self.config["encoder_batch_size"]]
            text = ["query: " + phrase for phrase in chunk]
            started = time.monotonic()
            vectors = self.encoder.encode(text)
            self.seconds += time.monotonic() - started
            vectors = np.asarray(vectors, dtype=np.float32)
            if (
                vectors.shape != (len(chunk), 384)
                or not np.isfinite(vectors).all()
                or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-4)
            ):
                raise ValueError("Invalid encoded phrase vectors")
            name = "chunk_" + uuid.uuid4().hex
            path = self.root / (name + ".npy")
            temporary = self.root / (name + ".partial")
            with temporary.open("wb") as f:
                np.save(f, vectors, allow_pickle=False)
            temporary.replace(path)
            atomic_json(
                self.root / (name + ".json"),
                {"file": path.name, "sha256": digest(path), "phrases": chunk},
            )
            for phrase, vector in zip(chunk, vectors, strict=True):
                self.values[phrase] = vector
            self.encoded += len(chunk)
            if hasattr(self.encoder, "lengths"):
                self.lengths.extend(self.encoder.lengths(text))
        return len(missing)

    def vectors(self, phrases_needed):
        return (
            np.stack([self.values[p] for p in phrases_needed])
            if phrases_needed
            else np.empty((0, 384), np.float32)
        )


def encoder(root, metadata, threads=4):
    # Asset verification is explicit and offline; FrozenE5 never downloads.
    from app.ml.inference.output01_ac_assets import verify_assets

    checked = verify_assets(metadata["bundle_root"], root)
    import torch

    torch.set_num_threads(threads)
    return FrozenE5(root, "cpu", checked["encoder_reference"], max_length=128)


def post_keyphrases(row, words, vocabulary, cache, vector, config):
    if row["status"] != "completed":
        return [], row["reason"] or row["status"]
    if row["vector_index"] is None:
        return [], row["reason"] or "missing_current_embedding"
    candidates = sorted(p for p in phrases(words) if p in vocabulary)
    if not candidates:
        return [], "no_global_vocabulary_candidates"
    values = mmr(
        candidates,
        cache.vectors(candidates),
        vector,
        top_n=config["post_top_n"],
        diversity=config["mmr_diversity"],
        floor=config["phrase_floor"],
    )
    return [
        {"phrase": p["phrase"], "score": p["score"]} for p in values
    ], "" if values else "below_phrase_similarity_floor"
