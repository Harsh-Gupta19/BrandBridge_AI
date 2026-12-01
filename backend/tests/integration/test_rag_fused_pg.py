"""HPC Topic 2 P9, O6 on PostgreSQL + pgvector: the fused SQL returns exactly what the five
separate queries return (candidate lists, ranks, scores, the top chunks), including ties, and
the corpus version changes when the scope's documents change.

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

from uuid import uuid4

import numpy as np
import pytest
import sqlalchemy as sa

from app.ai.rag.retrieve import keyword_query
from app.ai.rag.scope import BrandScope, GlobalScope
from app.core.config import settings
from app.repositories.chunk_search_repo import ChunkSearchRepository
from app.services.retrieval import Retriever
from tests.integration import test_content_intelligence_cli_pg as base
from tests.integration.test_rag_retrieval_pg import QueryEncoder, _brand, _document, _product
from tests.unit.test_knowledge_service import FakeEncoder

engine = base.engine
db = base.db

WORDS = ("price box hashtag storage commute humid crunch tea serum trial wedding refund "
         "delivery spf sunscreen protein oats travel discount code").split()
QUESTIONS = ["What is the price of the box?", "Which hashtag should I use?",
             "How do I store it in humid weather?", "Is there a refund or a trial?",
             "Tell me about the discount code", "How do I?", "spf sunscreen travel oats"]


@pytest.fixture
def corpus(db, tmp_path):
    rng = np.random.default_rng(7)
    encoder = FakeEncoder()
    brands = [_brand(db, f"Brand {i}") for i in range(2)]
    for b, brand in enumerate(brands):
        product = _product(db, brand[0], f"Product {b}")
        for d in range(3):
            pages = [[f"Section {s}", *(" ".join(rng.choice(WORDS, 9)) + "." for _ in range(8))]
                     for s in range(2)]
            _document(db, tmp_path, brand, f"Sheet {b}-{d}", visibility="INTERNAL",
                      product_id=product if d else None, pages=pages, encoder=encoder)
    # Random unit vectors for half the chunks, one-hot duplicates for the rest: real
    # distances and exact ties both get exercised.
    ids = [r[0] for r in db.execute(sa.text("SELECT id FROM document_chunks ORDER BY id"))]
    for i, cid in enumerate(ids):
        if i % 2:
            v = rng.normal(size=384)
            db.execute(sa.text("UPDATE document_chunks SET embedding = CAST(:v AS vector) "
                               "WHERE id = :i"),
                       {"v": "[" + ",".join(f"{x:.6f}" for x in v / np.linalg.norm(v)) + "]",
                        "i": cid})
    db.flush()
    return brands, encoder


def _signature(result):
    """Everything a caller sees, except timings."""
    return ([(c.chunk_id, c.fused_score, c.vector_rank, c.vector_score, c.keyword_rank,
              c.text, c.title, c.section_title) for c in result.chunks],
            result.vector_candidates, result.keyword_candidates)


@pytest.mark.parametrize("candidates, k", [(20, 5), (5, 3), (40, 8)])
def test_fused_sql_matches_the_separate_queries(db, corpus, monkeypatch, candidates, k):
    brands, encoder = corpus
    scopes = [GlobalScope(), BrandScope(brands[0][0]), BrandScope(brands[1][0])]
    rng = np.random.default_rng(candidates)
    checked = boundary_ties = 0
    for scope in scopes:
        for question in QUESTIONS:
            for qvec in (QueryEncoder(encoder).query(question), rng.normal(size=384)):
                retriever = Retriever(db, None, candidates=candidates, rrf_k=30,
                                      neighbours=False)
                monkeypatch.setattr(settings, "rag_fused_sql", False)
                before = retriever.search(question, scope, k=k, qvec=qvec)
                monkeypatch.setattr(settings, "rag_fused_sql", True)
                after = retriever.search(question, scope, k=k, qvec=qvec)
                b, a = _signature(before), _signature(after)
                assert b[2] == a[2], ("keyword candidates", scope, question)
                if b[1] == a[1]:
                    assert b[0] == a[0], ("chunks", scope, question)
                else:  # exact distance ties at the LIMIT: either tied row is correct
                    _only_boundary_ties(b[1], a[1])
                    boundary_ties += 1
                assert "sql_fused" in after.timings_ms
                checked += 1
    assert checked == len(scopes) * len(QUESTIONS) * 2
    assert boundary_ties <= len(scopes) * len(QUESTIONS)  # only the one-hot query vectors


def _only_boundary_ties(before, after):
    """Same ranks and scores; ids differ only among rows tied with the last score."""
    assert [(c.rank, c.score) for c in before] == [(c.rank, c.score) for c in after]
    last = before[-1].score
    assert [c.chunk_id for c in before if c.score != last] == \
        [c.chunk_id for c in after if c.score != last]


def test_fused_rows_carry_text_only_for_the_top_k(db, corpus):
    brands, encoder = corpus
    repo = ChunkSearchRepository(db)
    question = QUESTIONS[0]
    vector, keyword, rows = repo.fused_candidates(
        QueryEncoder(encoder).query(question), keyword_query(question), GlobalScope(), 20,
        k=5, rrf_k=30)
    total = db.execute(sa.text("SELECT count(*) FROM document_chunks")).scalar()
    assert len(rows) == min(5, total) and len(vector) == min(20, total) and keyword
    assert all(row.text for row in rows.values())


def test_corpus_version_follows_the_scope(db, corpus, tmp_path):
    brands, encoder = corpus
    repo = ChunkSearchRepository(db)
    first, other = BrandScope(brands[0][0]), BrandScope(brands[1][0])
    v1, w1 = repo.corpus_version(first), repo.corpus_version(other)
    assert v1 != w1 and v1.startswith("3:")
    assert repo.corpus_version(BrandScope(uuid4())).startswith("0:")
    _document(db, tmp_path, brands[0], "New sheet", visibility="INTERNAL", product_id=None,
              pages=[["Intro", "price box hashtag."]], encoder=encoder)
    assert repo.corpus_version(first).startswith("4:")
    assert repo.corpus_version(other) == w1  # another brand's upload changes nothing here
    db.execute(sa.text("UPDATE documents SET updated_at = updated_at + interval '1 second' "
                       "WHERE brand_profile_id = :b"), {"b": brands[1][0]})
    assert repo.corpus_version(other) != w1  # re-ingested
    db.execute(sa.text("UPDATE documents SET ingest_status = 'FAILED' "
                       "WHERE title = 'New sheet'"))
    assert repo.corpus_version(first) == v1  # back to the three READY documents
