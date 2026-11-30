"""HPC Topic 8 E1 (PERF_SEARCH_CORPUS_CACHE) and E2 (PERF_SHARED_ENCODER): both off by default;
with them on, search returns exactly the same results, the corpus is read once until something is
saved (or the TTL passes), and search, search refresh and RAG share one encoder."""

from __future__ import annotations

import sys
import threading
from types import SimpleNamespace

import numpy as np
import pytest
from sqlalchemy import select

from app.ai.embeddings import search_encoder as se
from app.core.config import settings
from app.models.brand_profile import BrandProfile
from app.repositories.search_repo import SearchRepository
from app.schemas.search import SearchKind, SearchRequest
from app.services import search_cache
from app.services.search import SearchIndexService, SearchIndexUnavailable, SearchService
from app.services.search_cache import CorpusEntry, SearchCorpusCache
from tests.unit import test_global_search as gs

db = gs.db

QUERIES = ["protein", "gadget", "Protein Kitchen", "recipes", "launch", "zzz", "Protein  launch"]


def _requests():
    for q in QUERIES:
        for kind in (None, SearchKind.BRAND, SearchKind.CAMPAIGN, SearchKind.CREATOR):
            for offset in (0, 1):
                yield SearchRequest(q=q, kind=kind, limit=2, offset=offset)


@pytest.mark.parametrize("fallback", [False, True])
@pytest.mark.parametrize("actor", [None, SearchKind.CREATOR])
def test_cached_search_returns_exactly_the_uncached_results(db, fallback, actor):
    plain = SearchService(db, gs.FakeEncoder(), keyword_fallback=fallback)
    cached = SearchService(db, gs.FakeEncoder(), keyword_fallback=fallback,
                           corpus_cache=SearchCorpusCache(ttl_s=60))
    for request in _requests():
        assert (cached.search(request, actor_kind=actor).model_dump()
                == plain.search(request, actor_kind=actor).model_dump())


def test_the_corpus_is_read_once_until_invalidated(db, monkeypatch):
    reads = []
    original = SearchRepository.documents
    monkeypatch.setattr(SearchRepository, "documents",
                        lambda self, **kw: reads.append(kw) or original(self, **kw))
    cache = SearchCorpusCache(ttl_s=60)
    service = SearchService(db, gs.FakeEncoder(), corpus_cache=cache)
    for q in QUERIES:
        service.search(SearchRequest(q=q))
    assert len(reads) == 1 and (cache.hits, cache.misses) == (len(QUERIES) - 1, 1)
    service.search(SearchRequest(q="protein"), actor_kind=SearchKind.CREATOR)  # other audience
    assert len(reads) == 2
    cache.invalidate()
    service.search(SearchRequest(q="protein"))
    assert len(reads) == 3


def test_a_save_shows_up_after_invalidation(db):
    cache = SearchCorpusCache(ttl_s=60)
    service = SearchService(db, gs.FakeEncoder(), corpus_cache=cache)
    assert service.search(SearchRequest(q="Gadget House")).items[0].title == "Gadget House"
    brand = db.scalar(select(BrandProfile).where(BrandProfile.brand_name == "Gadget House"))
    brand.brand_name = "Widget House"
    db.commit()
    SearchIndexService(db, gs.FakeEncoder()).rebuild()
    stale = service.search(SearchRequest(q="Widget"))
    assert all(hit.title != "Widget House" for hit in stale.items)  # cached until invalidated
    cache.invalidate()
    assert service.search(SearchRequest(q="Widget")).items[0].title == "Widget House"


def test_entries_expire_after_the_ttl():
    now = [0.0]
    cache = SearchCorpusCache(ttl_s=10, clock=lambda: now[0])
    builds = []

    def build():
        builds.append(1)
        return CorpusEntry([], np.empty((0, 384), np.float32), frozenset(), "v", [], [], 0, 0)

    cache.get(("k",), build)
    now[0] = 9.9
    assert cache.get(("k",), build)[1] is True
    now[0] = 10.1
    assert cache.get(("k",), build)[1] is False and len(builds) == 2


def test_a_failed_build_is_not_cached_and_raises(db):
    cache = SearchCorpusCache(ttl_s=60)
    brand = db.scalar(select(BrandProfile).where(BrandProfile.brand_name == "Gadget House"))
    brand.description = "changed text without a vector"
    db.commit()
    service = SearchService(db, gs.FakeEncoder(), corpus_cache=cache)
    with pytest.raises(SearchIndexUnavailable):
        service.search(SearchRequest(q="protein"))
    assert cache.misses == 0
    SearchIndexService(db, gs.FakeEncoder()).rebuild()
    assert service.search(SearchRequest(q="protein")).items


def test_concurrent_misses_build_once():
    cache = SearchCorpusCache(ttl_s=60)
    started, release, builds = threading.Event(), threading.Event(), []

    def build():
        builds.append(1)
        started.set()
        release.wait(2)
        return CorpusEntry([], np.empty((0, 384), np.float32), frozenset(), "v", [], [], 0, 0)

    results = []
    threads = [threading.Thread(target=lambda: results.append(cache.get(("k",), build)))
               for _ in range(8)]
    threads[0].start()
    started.wait(2)
    for t in threads[1:]:
        t.start()
    release.set()
    for t in threads:
        t.join(2)
    assert len(builds) == 1 and len(results) == 8


def test_a_save_during_a_build_leaves_the_entry_stale():
    cache = SearchCorpusCache(ttl_s=60)

    def build():
        cache.invalidate()  # a save lands while the corpus is being read
        return CorpusEntry([], np.empty((0, 384), np.float32), frozenset(), "v", [], [], 0, 0)

    cache.get(("k",), build)
    assert cache.get(("k",), build)[1] is False


def test_cache_and_shared_encoder_are_off_by_default(monkeypatch):
    assert settings.perf_search_corpus_cache is False
    assert settings.perf_shared_encoder is False
    assert search_cache.corpus_cache() is None


def test_refresh_invalidates_the_process_cache(monkeypatch, db):
    from app.services import search_refresh

    monkeypatch.setattr(settings, "perf_search_corpus_cache", True)
    monkeypatch.setattr(search_cache, "_cache", None)
    cache = search_cache.corpus_cache()
    generation = cache._generation
    monkeypatch.setattr(settings, "search_refresh_on_save", False)
    search_refresh.refresh_creator(db.get_bind(), db.scalar(select(BrandProfile.id)))
    assert cache._generation == generation + 1


# ---- E2: one encoder per process, query LRU ---------------------------------------------

def _fake_model(monkeypatch, loads, encoded):
    class Model:
        def __init__(self, path, local_files_only):
            loads.append(path)
            self.tokenizer = SimpleNamespace(encode=lambda text, **kw: list(range(3)),
                                             decode=lambda tokens: "x")

        def encode(self, chunks, **kwargs):
            encoded.append(chunks)
            vectors = np.zeros((len(chunks), 384), dtype=np.float32)
            vectors[:, len(encoded) % 384] = 1
            return vectors

    monkeypatch.setitem(sys.modules, "sentence_transformers",
                        SimpleNamespace(SentenceTransformer=Model))
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(set_num_threads=lambda n: None))


def test_without_the_flag_each_caller_gets_its_own_encoder(tmp_path):
    folder = gs._pinned_folder(tmp_path)
    assert se.process_encoder(folder) is not se.process_encoder(folder)


def test_with_the_flag_search_refresh_and_rag_share_one_encoder(tmp_path, monkeypatch):
    from app.api.v1.endpoints import search as search_endpoint
    from app.services import knowledge, search_refresh

    folder = gs._pinned_folder(tmp_path)
    monkeypatch.setattr(settings, "perf_shared_encoder", True)
    monkeypatch.setattr(settings, "search_model_path", folder)
    monkeypatch.setattr(se, "_shared", {})
    for getter in (search_endpoint.get_search_encoder, search_refresh._encoder,
                   knowledge._build_default_encoder):
        getter.cache_clear()
    try:
        encoders = {id(search_endpoint.get_search_encoder()), id(search_refresh._encoder()),
                    id(knowledge.default_encoder())}
        assert len(encoders) == 1
    finally:
        for getter in (search_endpoint.get_search_encoder, search_refresh._encoder,
                       knowledge._build_default_encoder):
            getter.cache_clear()


def test_query_lru_returns_the_same_vector_without_encoding_again(tmp_path, monkeypatch):
    loads, encoded = [], []
    _fake_model(monkeypatch, loads, encoded)
    monkeypatch.setattr(se, "_shared", {})
    encoder = se.shared_encoder(gs._pinned_folder(tmp_path), query_cache_size=2)
    first = encoder.query("protein")
    assert encoder.query("protein") is first and len(encoded) == 1
    assert not first.flags.writeable
    encoder.query("gadget")
    encoder.query("recipes")  # evicts "protein" (least recently used)
    encoder.query("protein")
    assert len(encoded) == 4 and (encoder.query_hits, encoder.query_misses) == (1, 4)
    assert len(loads) == 1


def test_query_cache_is_off_on_a_plain_encoder(tmp_path, monkeypatch):
    loads, encoded = [], []
    _fake_model(monkeypatch, loads, encoded)
    encoder = se.E5SearchEncoder(gs._pinned_folder(tmp_path))
    encoder.query("protein")
    encoder.query("protein")
    assert len(encoded) == 2 and encoder.query_hits == 0
