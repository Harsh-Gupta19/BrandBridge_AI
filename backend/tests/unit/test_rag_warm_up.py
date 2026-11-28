"""The E5 encoder and the interactive chat client are built once per process, even when the
start-up warm-up thread and the first requests ask for them at the same time
(docs/rag/README.md §16, timings)."""

import sys
import threading
import types

import numpy as np
import pytest

from app.core import content_policy as policy
from app.core.config import settings
from app.services import knowledge, knowledge_api


class FakeTokenizer:
    def encode(self, text, add_special_tokens=False, verbose=False):
        return list(range(len(text.split())))

    def decode(self, tokens):
        return " ".join("w" for _ in tokens)


class FakeSentenceTransformer:
    loads = 0

    def __init__(self, path, local_files_only=True):
        type(self).loads += 1
        self.tokenizer = FakeTokenizer()
        self.max_seq_length = 0

    def encode(self, texts, **_):
        return np.ones((len(texts), 384), dtype=np.float32)


@pytest.fixture
def fake_model(monkeypatch, tmp_path):
    tmp_path = tmp_path / policy.ENCODER_REVISION  # the encoder refuses any other revision
    tmp_path.mkdir()
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    FakeSentenceTransformer.loads = 0
    monkeypatch.setitem(sys.modules, "sentence_transformers",
                        types.SimpleNamespace(SentenceTransformer=FakeSentenceTransformer))
    monkeypatch.setitem(sys.modules, "torch", types.SimpleNamespace(set_num_threads=lambda n: None))
    monkeypatch.setattr(settings, "search_model_path", tmp_path)
    knowledge._build_default_encoder.cache_clear()
    yield
    knowledge._build_default_encoder.cache_clear()


@pytest.fixture
def fake_chat(monkeypatch):
    """The interactive client is the Groq fallback (app/ai/routing.py: Ask is real data)."""
    built = []

    def get_fallback_chat_model(config):
        built.append(config)
        return object()

    monkeypatch.setattr(settings, "groq_zdr_confirmed", True)
    monkeypatch.setattr(knowledge_api, "get_fallback_chat_model", get_fallback_chat_model)
    knowledge_api._build_chat_model.cache_clear()
    yield built
    knowledge_api._build_chat_model.cache_clear()


def _together(fn, n=8):
    start = threading.Barrier(n)
    out = []

    def run():
        start.wait()
        out.append(fn())

    threads = [threading.Thread(target=run) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return out


def test_encoder_loads_once_across_warm_up_and_concurrent_requests(fake_model, fake_chat):
    knowledge_api.warm_up()
    encoders = _together(knowledge.default_encoder)
    vectors = _together(lambda: knowledge.default_encoder().query("price of the serum"))

    assert len({id(e) for e in encoders}) == 1
    assert encoders[0] is knowledge.default_encoder()
    assert FakeSentenceTransformer.loads == 1
    assert all(v.shape == (384,) for v in vectors)


def test_first_requests_racing_share_one_encoder(fake_model):
    encoders = _together(lambda: knowledge.default_encoder())
    _together(lambda: knowledge.default_encoder().query("q"))

    assert len({id(e) for e in encoders}) == 1
    assert FakeSentenceTransformer.loads == 1


def test_chat_client_is_built_once_with_the_interactive_deadline(fake_chat, monkeypatch):
    monkeypatch.setattr(settings, "rag_llm_timeout_seconds", 5.0)
    monkeypatch.setattr(settings, "rag_llm_max_retries", 0)

    clients = _together(knowledge_api.interactive_chat_model)

    assert len({id(c) for c in clients}) == 1
    assert len(fake_chat) == 1
    assert fake_chat[0].llm_timeout_seconds == 5.0
    assert fake_chat[0].llm_max_retries == 0


def test_warm_up_builds_the_chat_client_only_when_the_llm_is_on(fake_model, fake_chat,
                                                                   monkeypatch):
    monkeypatch.setattr(settings, "rag_llm_enabled", False)
    knowledge_api.warm_up()
    assert fake_chat == []
    assert FakeSentenceTransformer.loads == 1

    monkeypatch.setattr(settings, "rag_llm_enabled", True)
    knowledge_api.warm_up()
    knowledge_api.interactive_chat_model()
    assert len(fake_chat) == 1
    assert FakeSentenceTransformer.loads == 1


def test_warm_up_survives_a_missing_model(monkeypatch, tmp_path, fake_chat):
    monkeypatch.setattr(settings, "search_model_path", tmp_path / "missing")
    knowledge._build_default_encoder.cache_clear()
    try:
        knowledge_api.warm_up()  # no exception: retrieval falls back to keyword-only
        assert knowledge.default_encoder() is None
    finally:
        knowledge._build_default_encoder.cache_clear()


def test_no_chat_client_is_built_when_the_llm_is_off(monkeypatch, fake_chat):
    from app.services import knowledge_answer

    monkeypatch.setattr(settings, "rag_llm_enabled", False)
    knowledge_answer.KnowledgeAnswerService(None, None, retriever=object())
    assert fake_chat == []


def test_no_chat_client_without_zdr_and_never_gemini(monkeypatch, fake_chat):
    from app.ai.llm import provider

    monkeypatch.setattr(settings, "groq_zdr_confirmed", False)
    monkeypatch.setattr(provider, "get_chat_model", lambda *a, **k: pytest.fail("Gemini built"))
    knowledge_api._build_chat_model.cache_clear()
    assert knowledge_api.ask_route().name == "none"
    assert knowledge_api.interactive_chat_model() is None
    assert fake_chat == []
