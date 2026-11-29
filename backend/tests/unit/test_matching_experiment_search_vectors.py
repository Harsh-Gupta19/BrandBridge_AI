"""Search vectors: production representation_version, checks, pseudonymised keys, files."""

from __future__ import annotations

import uuid

import numpy as np
import pytest

from app.ml.training.content_understanding.pseudonym import pseudonymise
from app.ml.training.matching_experiment import search_vectors as sv
from app.schemas.search import SearchDocument, SearchKind
from app.services.search import representation_version, source_hash

SALT = b"s" * 40


class _Encoder:
    name = "intfloat/multilingual-e5-small"
    revision = "fd1525a9fd15316a2d503bf26ab031a61d056e98"
    recipe = "e5-search-400token-normalized-mean-v1"

    def __init__(self):
        self.calls = []

    def documents(self, docs):
        self.calls.append(len(docs))
        out = []
        for doc in docs:
            v = np.random.default_rng(len(doc.text)).standard_normal(384)
            out.append((v / np.linalg.norm(v)).astype(np.float32))
        return np.stack(out)


def _docs():
    return [SearchDocument(kind=SearchKind.CAMPAIGN, id=uuid.UUID(int=1), title="t", text="Synthetic brief"),
            SearchDocument(kind=SearchKind.CREATOR, id=uuid.UUID(int=2), title="n", text="Synthetic creator text")]


def test_each_document_is_encoded_alone_with_the_production_version():
    encoder = _Encoder()
    matrix, rows = sv.encode_documents(_docs(), encoder, SALT)
    assert encoder.calls == [1, 1] and matrix.shape == (2, 384) and matrix.dtype == np.float32
    assert rows[0]["key"] == str(uuid.UUID(int=1)) and rows[1]["key"] == pseudonymise(uuid.UUID(int=2), SALT)
    assert rows[1]["representation_version"] == representation_version(_docs()[1], encoder)
    assert rows[0]["source_hash"] == source_hash("Synthetic brief")


@pytest.mark.parametrize("vector", [np.zeros(384), np.full(384, np.nan), np.ones(10) / np.sqrt(10)])
def test_invalid_vectors_are_refused(vector):
    with pytest.raises(sv.InvalidVectorError):
        sv.check_vector(vector)


def test_vectors_round_trip_without_text(tmp_path):
    encoder = _Encoder()
    matrix, rows = sv.encode_documents(_docs(), encoder, SALT)
    manifest = sv.write_vectors(matrix, rows, tmp_path, encoder)
    assert manifest["counts"] == {"campaign": 1, "creator": 1} and manifest["role"] == "passage"
    back = sv.read_vectors(tmp_path)
    vector, version = back[("creator", pseudonymise(uuid.UUID(int=2), SALT))]
    assert np.array_equal(vector, matrix[1]) and version == rows[1]["representation_version"]
    assert b"Synthetic" not in (tmp_path / sv.INDEX_FILE).read_bytes()
