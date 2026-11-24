"""Hybrid retrieval: RRF fusion, dedupe, neighbour expansion, the keyword query, and the
Retriever's modes / keyword-only fallback / empty scope (fake repository, no database)."""

from __future__ import annotations

from uuid import UUID, uuid4

import numpy as np
import pytest

from app.ai.rag.retrieve import (
    RetrievedChunk,
    dedupe,
    expand_neighbours,
    keyword_query,
    rrf_fuse,
)
from app.ai.rag.scope import BrandScope, CreatorScope, GlobalScope, is_empty
from app.repositories.chunk_search_repo import Candidate, ChunkRow
from app.services import retrieval
from app.services.retrieval import Retriever

# ---- pure ----------------------------------------------------------------------------


def test_rrf_fuse_rewards_items_in_both_lists():
    fused = rrf_fuse([["a", "b", "c"], ["b", "c", "d"]], k=60)
    assert [item for item, _ in fused] == ["b", "c", "a", "d"]
    assert fused[0][1] == pytest.approx(1 / 62 + 1 / 61)
    assert fused[2][1] == pytest.approx(1 / 61)


def test_rrf_fuse_ties_are_deterministic():
    # "a" and "x" both score 1/61: same best rank, "a" is in the first (vector) list.
    assert [i for i, _ in rrf_fuse([["a"], ["x"]])] == ["a", "x"]
    assert [i for i, _ in rrf_fuse([["x"], ["a"]])] == ["x", "a"]
    # Same score and same best rank: the first (vector) list's rank decides...
    assert [i for i, _ in rrf_fuse([["b", "a"], ["a", "b"]])] == ["b", "a"]
    # ...and when neither is in the first list, the id does.
    assert [i for i, _ in rrf_fuse([[], ["y"], ["x"]])] == ["x", "y"]


def test_rrf_fuse_counts_a_duplicate_once_and_k_changes_the_spread():
    assert rrf_fuse([["a", "a", "b"]]) == rrf_fuse([["a", "b"]])
    tight = dict(rrf_fuse([["a", "b"]], k=60))
    loose = dict(rrf_fuse([["a", "b"]], k=1))
    assert loose["a"] / loose["b"] > tight["a"] / tight["b"]
    assert rrf_fuse([]) == [] and rrf_fuse([[], []]) == []


def test_dedupe_keeps_first_occurrence():
    assert dedupe(["a", "b", "a", "c", "b"]) == ["a", "b", "c"]


def _chunk(index: int, score: float = 0.0) -> RetrievedChunk:
    return RetrievedChunk(UUID(int=index), UUID(int=999), "Bar", "Overview", 1, 1,
                          f"chunk {index}", score)


def test_neighbour_expansion_inserts_adjacent_chunks_once_within_the_limit():
    ranked = [_chunk(1, 0.03), _chunk(5, 0.02)]
    neighbours = {UUID(int=1): [_chunk(0), _chunk(2)], UUID(int=5): [_chunk(2), _chunk(6)]}
    out = expand_neighbours(ranked, neighbours, limit=5)
    assert [c.chunk_id.int for c in out] == [1, 0, 2, 5, 6]
    assert out[1].neighbour_of == UUID(int=1) and out[1].fused_score == 0.03
    assert out[3].neighbour_of is None  # an original result keeps its own score
    assert [c.chunk_id.int for c in expand_neighbours(ranked, neighbours, limit=2)] == [1, 0]
    assert expand_neighbours(ranked, {}, limit=5) == ranked


@pytest.mark.parametrize(("question", "query"), [
    # The five dev misses reported in F3: intent words now stay in the keyword query.
    ("Official merchandise T-shirt ko kaise use karein?",
     "official or merchandise or shirt or use"),
    ("How do I use Oversized T-shirt?", "use or oversized or shirt"),
    ("Detox tea ko kaise use karein?", "detox or tea or use"),
    ("Vitamin C 10% face serum का इस्तेमाल कैसे करें?",
     "vitamin or 10 or face or serum or इस्तेमाल"),
    ("Would you say it is vegetarian (Ground coffee)?", "say or vegetarian or ground or coffee"),
])
def test_keyword_query_keeps_intent_words_for_the_reported_misses(question, query):
    assert keyword_query(question) == query


def test_intent_words_are_not_stopwords():
    from app.ai.rag.retrieve import STOPWORDS

    for word in ("use", "using", "istemal", "इस्तेमाल", "price", "cost", "size", "ingredients"):
        assert word not in STOPWORDS
    assert keyword_query("Bar ka istemal kaise karein?") == "bar or istemal"
    assert keyword_query("What are the ingredients and the pack size?") == "ingredients or pack or size"


def test_keyword_query_keeps_content_words_only():
    assert keyword_query("How much does the box of 6 cost?") == "box or cost"
    assert keyword_query("Which hashtag and handle should I tag?") == "hashtag or handle or tag"
    assert keyword_query("Face wash ka price kitna hai?") == "face or wash or price"
    assert keyword_query("Detox tea की कीमत कितनी है?") == "detox or tea or कीमत"
    assert keyword_query("How do I?") == ""


def test_scopes():
    assert is_empty(BrandScope(None)) and is_empty(CreatorScope(None)) and is_empty(object())
    assert not is_empty(BrandScope(uuid4())) and not is_empty(GlobalScope())


# ---- Retriever with a fake repository ------------------------------------------------


class FakeRepo:
    calls: list[str] = []

    def __init__(self, db):
        self.rows = {UUID(int=i): ChunkRow(UUID(int=i), UUID(int=100), i, "Bar", "Overview",
                                           1, 1, f"text {i}") for i in range(1, 6)}

    def vector_candidates(self, qvec, scope, n):
        FakeRepo.calls.append("vector")
        return [Candidate(UUID(int=i), UUID(int=100), r, 0.9 - r / 100)
                for r, i in enumerate([1, 2, 3], start=1)][:n]

    def keyword_candidates(self, query, scope, n):
        FakeRepo.calls.append(f"keyword:{query}")
        return [Candidate(UUID(int=i), UUID(int=100), r, 1.0)
                for r, i in enumerate([3, 4], start=1)][:n]

    def chunks(self, ids):
        return {i: self.rows[i] for i in ids if i in self.rows}

    def neighbours(self, chunks):
        FakeRepo.calls.append("neighbours")
        return {chunks[0].chunk_id: [self.rows[UUID(int=5)]]}


class Encoder:
    def __init__(self, fail: bool = False):
        self.fail = fail

    def query(self, text):
        if self.fail:
            raise RuntimeError("model missing")
        return np.ones(384, dtype=np.float32) / np.sqrt(384)


@pytest.fixture(autouse=True)
def fake_repo(monkeypatch):
    FakeRepo.calls = []
    monkeypatch.setattr(retrieval, "ChunkSearchRepository", FakeRepo)


SCOPE = BrandScope(uuid4())


def test_hybrid_fuses_vector_and_keyword_candidates():
    result = Retriever(None, Encoder(), candidates=30, rrf_k=60, neighbours=False).search(
        "How do I store the millet bar?", SCOPE, k=3)
    assert result.mode == "hybrid" and not result.fallback_keyword_only
    assert [c.chunk_id.int for c in result.chunks] == [3, 1, 2]  # 3 is in both lists
    top = result.chunks[0]
    assert (top.vector_rank, top.keyword_rank) == (3, 1)
    assert FakeRepo.calls == ["vector", "keyword:store or millet or bar"]
    assert {"embed", "vector", "keyword", "total"} <= set(result.timings_ms)


@pytest.mark.parametrize("encoder", [None, Encoder(fail=True)], ids=["none", "fails"])
def test_encoder_unavailable_falls_back_to_keyword_only(encoder):
    result = Retriever(None, encoder, neighbours=False).search("store the bar", SCOPE, k=5)
    assert result.mode == "keyword" and result.fallback_keyword_only
    assert [c.chunk_id.int for c in result.chunks] == [3, 4]
    assert FakeRepo.calls == ["keyword:store or bar"]


def test_vector_and_keyword_modes_use_one_list():
    vector = Retriever(None, Encoder(), neighbours=False).search("bar", SCOPE, 5, "vector")
    assert [c.chunk_id.int for c in vector.chunks] == [1, 2, 3]
    keyword = Retriever(None, Encoder(), neighbours=False).search("bar", SCOPE, 5, "keyword")
    assert [c.chunk_id.int for c in keyword.chunks] == [3, 4] and "embed" not in keyword.timings_ms


def test_empty_scope_returns_nothing_and_runs_no_query():
    for scope in (BrandScope(None), CreatorScope(None)):
        result = Retriever(None, Encoder()).search("anything", scope)
        assert result.chunks == []
    assert FakeRepo.calls == []


def test_neighbours_flag_expands_results():
    result = Retriever(None, Encoder(), neighbours=True).search("store bar", SCOPE, k=3)
    assert "neighbours" in FakeRepo.calls
    assert [c.chunk_id.int for c in result.chunks] == [3, 5, 1]
    assert result.chunks[1].neighbour_of == UUID(int=3)
