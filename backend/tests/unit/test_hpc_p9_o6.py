"""HPC Topic 2 P9, O6: RAG_FUSED_SQL and the retrieval cache, with a fake repository.
Both flags off by default; with them on, the search result is the same. The SQL itself is
checked against PostgreSQL in tests/integration/test_rag_fused_pg.py."""

from __future__ import annotations

from uuid import UUID, uuid4

import numpy as np
import pytest

from app.ai.rag.scope import BrandScope
from app.core.config import settings
from app.repositories.chunk_search_repo import Candidate, ChunkRow
from app.services import retrieval
from app.services.retrieval import Retriever
from app.services.ttl_cache import TTLCache


class Repo:
    calls: list[str] = []
    version = "v1"
    prefetch_all = True

    def __init__(self, db):
        self.rows = {UUID(int=i): ChunkRow(UUID(int=i), UUID(int=100), i, "Bar", "Overview",
                                           1, 1, f"text {i}") for i in range(1, 6)}

    def _vector(self):
        return [Candidate(UUID(int=i), UUID(int=100), r, 0.9 - r / 100)
                for r, i in enumerate([1, 2, 3], start=1)]

    def _keyword(self):
        return [Candidate(UUID(int=i), UUID(int=100), r, 1.0 / r)
                for r, i in enumerate([3, 4], start=1)]

    def vector_candidates(self, qvec, scope, n):
        Repo.calls.append("vector")
        return self._vector()[:n]

    def keyword_candidates(self, query, scope, n):
        Repo.calls.append("keyword")
        return self._keyword()[:n]

    def fused_candidates(self, qvec, query, scope, n, *, k, rrf_k):
        Repo.calls.append(f"fused:{query}")
        # the real query returns the top k's rows; here: all, or only the first one
        ids = [3, 1, 2, 4] if Repo.prefetch_all else [3]
        return (self._vector()[:n], self._keyword()[:n],
                {UUID(int=i): self.rows[UUID(int=i)] for i in ids[:k]})

    def chunks(self, ids):
        Repo.calls.append(f"chunks:{len(ids)}")
        return {i: self.rows[i] for i in ids if i in self.rows}

    def corpus_version(self, scope):
        Repo.calls.append("version")
        return Repo.version


class Encoder:
    revision = "e5-test"

    def __init__(self):
        self.calls = 0

    def query(self, text):
        self.calls += 1
        return np.ones(384, dtype=np.float32)


@pytest.fixture(autouse=True)
def fake_repo(monkeypatch):
    Repo.calls, Repo.version, Repo.prefetch_all = [], "v1", True
    monkeypatch.setattr(retrieval, "ChunkSearchRepository", Repo)
    retrieval.clear_retrieval_cache()
    yield
    retrieval.clear_retrieval_cache()


SCOPE = BrandScope(uuid4())


def search(query="How do I store the millet bar?", *, cache=None, encoder=None, **kwargs):
    retriever = Retriever(None, encoder or Encoder(), candidates=20, rrf_k=30,
                          neighbours=False, cache=cache)
    return retriever.search(query, SCOPE, k=3, **kwargs)


def same(a, b):
    return (a.chunks, a.mode, a.fallback_keyword_only, a.vector_candidates,
            a.keyword_candidates) == (b.chunks, b.mode, b.fallback_keyword_only,
                                      b.vector_candidates, b.keyword_candidates)


def test_flags_off_by_default():
    assert settings.rag_fused_sql is False and settings.rag_retrieval_cache is False


def test_fused_sql_gives_the_same_result_in_one_repository_call(monkeypatch):
    before = search()
    assert Repo.calls == ["vector", "keyword", "chunks:3"]
    Repo.calls = []
    monkeypatch.setattr(settings, "rag_fused_sql", True)
    after = search()
    assert same(before, after)
    assert Repo.calls == ["fused:store or millet or bar"]  # no separate chunk load
    assert "sql_fused" in after.timings_ms and "vector" not in after.timings_ms


def test_fused_sql_loads_chunks_the_sql_did_not_include(monkeypatch):
    before = search()
    Repo.calls, Repo.prefetch_all = [], False
    monkeypatch.setattr(settings, "rag_fused_sql", True)
    assert same(before, search())
    assert Repo.calls == ["fused:store or millet or bar", "chunks:2"]


def test_fused_sql_is_only_for_hybrid(monkeypatch):
    monkeypatch.setattr(settings, "rag_fused_sql", True)
    search(mode="vector")
    search(mode="keyword")
    assert Repo.calls == ["vector", "chunks:3", "keyword", "chunks:2"]


def test_cache_hit_returns_the_same_result_without_encoder_or_sql(monkeypatch):
    monkeypatch.setattr(settings, "rag_retrieval_cache", True)
    cache, encoder = TTLCache(600), Encoder()
    first = search(cache=cache, encoder=encoder)
    assert not first.cache_hit and encoder.calls == 1
    Repo.calls = []
    second = search("  How do I store the   millet bar? ", cache=cache, encoder=encoder)
    assert second.cache_hit and same(first, second)
    assert encoder.calls == 1 and Repo.calls == ["version"]  # one small query, no encoder
    assert set(second.timings_ms) == {"retrieval_cache", "total"}


def test_cache_misses_when_the_corpus_scope_or_case_changes(monkeypatch):
    monkeypatch.setattr(settings, "rag_retrieval_cache", True)
    cache, encoder = TTLCache(600), Encoder()
    search(cache=cache, encoder=encoder)
    Repo.version = "v2"  # a document was added, changed or re-scoped
    assert not search(cache=cache, encoder=encoder).cache_hit
    assert not search("how do i store the millet bar?", cache=cache, encoder=encoder).cache_hit
    other = Retriever(None, encoder, candidates=20, rrf_k=30, neighbours=False, cache=cache)
    assert not other.search("How do I store the millet bar?", BrandScope(uuid4()), k=3).cache_hit
    assert not search(cache=cache, encoder=encoder, mode="keyword").cache_hit
    assert encoder.calls == 4  # keyword mode does not encode


def test_keyword_fallback_and_own_vectors_are_not_cached(monkeypatch):
    monkeypatch.setattr(settings, "rag_retrieval_cache", True)
    cache = TTLCache(600)

    class Broken(Encoder):
        def query(self, text):
            raise RuntimeError("model missing")

    assert search(cache=cache, encoder=Broken()).fallback_keyword_only
    assert not search(cache=cache, encoder=Broken()).cache_hit
    Repo.calls = []
    search(cache=cache, qvec=np.ones(384, dtype=np.float32))
    search(cache=cache, qvec=np.ones(384, dtype=np.float32))
    assert "version" not in Repo.calls


def test_both_flags_together(monkeypatch):
    before = search()
    monkeypatch.setattr(settings, "rag_fused_sql", True)
    monkeypatch.setattr(settings, "rag_retrieval_cache", True)
    cache = TTLCache(600)
    assert same(before, search(cache=cache))
    hit = search(cache=cache)
    assert hit.cache_hit and same(before, hit)


def test_the_process_cache_is_used_when_none_is_given(monkeypatch):
    monkeypatch.setattr(settings, "rag_retrieval_cache", True)
    search()
    assert search().cache_hit
    retrieval.clear_retrieval_cache()
    assert not search().cache_hit


def test_ttl_cache_expires_and_evicts():
    now = [0.0]
    cache = TTLCache(10, size=2, clock=lambda: now[0])
    cache.set("a", 1)
    cache.set("b", 2)
    assert cache.get("a") == 1
    cache.set("c", 3)  # evicts b, the least recently used
    assert cache.get("b") is None and cache.get("a") == 1
    now[0] = 11
    assert cache.get("a") is None
