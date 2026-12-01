"""AI sample guidelines on PostgreSQL (R8, B2): with the flag off neither the keyword nor the
vector path returns a chunk marked provenance AI_SAMPLE; with it on a brand finds its own
sample (and never another brand's), and the public answer carries the label.

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back. To
0021_image_url_text, not head: 0022_content_account_index builds its index CONCURRENTLY in an
autocommit block, which can't run inside the per-test transaction (the shared ``db`` fixture
fails on it), and the index changes nothing tested here.
"""

from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic.config import Config
from sqlalchemy.orm import Session

from alembic import command
from app.ai.rag import samples
from app.ai.rag.scope import BrandScope
from app.models.document import Document
from app.services.knowledge import READY, KnowledgeService
from app.services.retrieval import Retriever
from tests.integration import test_content_intelligence_cli_pg as base
from tests.integration.test_rag_retrieval_pg import SHEET, QueryEncoder, _brand, _document, _product
from tests.unit.test_knowledge_service import FakeEncoder

engine = base.engine
REVISION = "0021_image_url_text"


@pytest.fixture
def db(engine):
    with engine.connect() as connection:
        transaction = connection.begin()
        schema = f"samples_{uuid4().hex}"
        default_schema = connection.dialect.default_schema_name
        connection.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
        connection.execute(sa.text(f'SET LOCAL search_path TO "{schema}", public'))
        connection.dialect.default_schema_name = schema
        cfg = Config()
        cfg.set_main_option("script_location", str(base.BACKEND / "alembic"))
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, REVISION)
        with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
            try:
                yield session
            finally:
                transaction.rollback()
                connection.dialect.default_schema_name = default_schema

SAMPLE_TEXT = """Sample guideline written by BrandBridge AI from platform data. Not issued by {brand}.

# {brand} - sample guideline (AI-written)

## Payment

You will be paid within 15 days once the millet bar content is live. Payment follows the
approval of the final post, and humid weather commutes never delay it.

## Usage rights

We can reuse your millet bar content for 60 days, in organic posts only, not in paid ads.
"""


def _sample(db, tmp_path, brand: tuple[UUID, UUID], encoder) -> UUID:
    """A sample guideline exactly as scripts.guidelines_ai.load writes one: brand-wide
    GUIDELINE, SHARED_WITH_CREATORS, the loader's filename and AI_SAMPLE on every chunk."""
    brand_id, user_id = brand
    name = db.scalar(sa.text("SELECT brand_name FROM brand_profiles WHERE id = :b"),
                     {"b": brand_id})
    path = tmp_path / f"{samples.FILENAME_PREFIX}{brand_id}.md"
    path.write_text(SAMPLE_TEXT.format(brand=name), encoding="utf-8")
    document = Document(
        id=uuid4(), owner_type="BRAND", owner_id=brand_id, brand_profile_id=brand_id,
        document_type="GUIDELINE", visibility="SHARED_WITH_CREATORS",
        title=f"{name} - sample guideline (AI-written)", filename=path.name,
        storage_uri=path.as_uri(), mime_type="text/markdown", checksum=uuid4().hex,
        uploaded_by=user_id, ingest_status="PENDING")
    service = KnowledgeService(db, encoder)
    service.register([document])
    assert service.ingest(document.id).status == READY
    db.execute(sa.text("UPDATE document_chunks SET metadata = metadata || "
                       "jsonb_build_object('provenance', CAST(:p AS text)) "
                       "WHERE document_id = :d"), {"p": samples.PROVENANCE, "d": document.id})
    return document.id


def _seen(db, scope, mode: str, encoder) -> set[UUID]:
    retriever = Retriever(db, QueryEncoder(encoder), candidates=50, neighbours=False)
    found = retriever.search("millet bar payment humid weather commutes", scope, k=50, mode=mode)
    return {c.document_id for c in found.chunks}


def test_flag_off_neither_path_returns_a_sample_and_on_a_brand_sees_only_its_own(db, tmp_path):
    encoder = FakeEncoder()
    aurum, bolt = _brand(db, "Aurum"), _brand(db, "Bolt")
    bar = _product(db, aurum[0], "Millet bar")
    sheet = _document(db, tmp_path, aurum, "Aurum millet bar", visibility="SHARED_WITH_CREATORS",
                      product_id=bar, pages=SHEET, encoder=encoder)
    aurum_sample = _sample(db, tmp_path, aurum, encoder)
    bolt_sample = _sample(db, tmp_path, bolt, encoder)

    for mode in ("keyword", "vector"):
        assert _seen(db, BrandScope(aurum[0]), mode, encoder) == {sheet}, mode
        assert _seen(db, BrandScope(bolt[0]), mode, encoder) == set(), mode
        on = BrandScope(aurum[0], include_ai_samples=True)
        assert _seen(db, on, mode, encoder) == {sheet, aurum_sample}, mode
        assert _seen(db, BrandScope(bolt[0], include_ai_samples=True), mode, encoder) == {
            bolt_sample}, mode


def test_the_public_answer_labels_a_cited_sample(db, tmp_path):
    from app.repositories.chunk_search_repo import ChunkSearchRepository
    from app.services.knowledge_answer import KnowledgeAnswer
    from app.services.knowledge_api import KnowledgeApiService

    encoder = FakeEncoder()
    aurum = _brand(db, "Aurum")
    sample = _sample(db, tmp_path, aurum, encoder)
    chunk_id = db.scalar(sa.text("SELECT id FROM document_chunks WHERE document_id = :d "
                                 "ORDER BY chunk_index LIMIT 1"), {"d": sample})
    row = ChunkSearchRepository(db).chunks([chunk_id])[chunk_id]
    assert row.provenance == samples.PROVENANCE
    out = KnowledgeApiService(db, encoder=encoder)._public(KnowledgeAnswer(
        status="ANSWERED", answer="Paid within 15 days.", route=None, fallback="extractive",
        language="en", citations=[{"chunk_id": str(chunk_id), "document_id": str(sample),
                                   "title": row.title, "section_title": row.section_title,
                                   "page_from": row.page_from, "page_to": row.page_to}]))
    assert out.disclaimer == samples.LABEL.format(brand=row.brand_name)
    assert out.citations[0].source_kind == "AI_SAMPLE_GUIDELINE"


# ---- creators (step 4) --------------------------------------------------------------------------


def _creator(db) -> UUID:
    from tests.integration.test_rag_retrieval_pg import _user

    creator = uuid4()
    db.execute(sa.text("INSERT INTO creator_profiles (id, user_id, display_name) "
                       "VALUES (:i, :u, 'Creator')"), {"i": creator, "u": _user(db)})
    return creator


def _campaign(db, brand_id: UUID, product_id: UUID | None, title: str = "Launch") -> UUID:
    campaign = uuid4()
    db.execute(sa.text("INSERT INTO campaigns (id, brand_profile_id, title, product_id) "
                       "VALUES (:i, :b, :t, :p)"),
               {"i": campaign, "b": brand_id, "t": title, "p": product_id})
    return campaign


def _proposal(db, campaign: UUID, creator: UUID, status: str = "SUBMITTED",
              initiated_by: str = "CREATOR") -> UUID:
    proposal = uuid4()
    db.execute(sa.text("INSERT INTO proposals (id, campaign_id, creator_profile_id, status, "
                       "initiated_by) VALUES (:i, :c, :cr, :s, :by)"),
               {"i": proposal, "c": campaign, "cr": creator, "s": status, "by": initiated_by})
    return proposal


def _link(db, kind: str, campaign: UUID, creator: UUID, brand_id: UUID) -> None:
    if kind == "applied":
        _proposal(db, campaign, creator)
    elif kind == "invited":
        _proposal(db, campaign, creator, "SUBMITTED", "BRAND")
    elif kind == "collaboration":
        accepted = _proposal(db, campaign, creator, "ACCEPTED")
        db.execute(sa.text("INSERT INTO collaborations (id, campaign_id, creator_id, brand_id, "
                           "accepted_proposal_id, status) VALUES (:i, :c, :cr, :b, :p, 'ACTIVE')"),
                   {"i": uuid4(), "c": campaign, "cr": creator, "b": brand_id, "p": accepted})
    elif kind in ("PASS", "REVIEW_REQUIRED"):
        db.execute(sa.text(
            "INSERT INTO match_scores (id, campaign_id, creator_id, direction, eligibility_status, "
            "feature_version, model_version, scoring_profile) "
            "VALUES (:i, :c, :cr, 'BRAND_TO_CREATOR', :s, 'f1', 'm1', 'p1')"),
            {"i": uuid4(), "c": campaign, "cr": creator, "s": kind})
    else:  # a proposal that no longer links: WITHDRAWN / REJECTED
        _proposal(db, campaign, creator, kind)


@pytest.fixture
def world(db, tmp_path):
    """Brands A and B, each with a product sheet (its campaign's product) and a sample; A also
    has a real brand-wide guideline shared with creators (not a sample)."""
    encoder = FakeEncoder()
    out = {"encoder": encoder}
    for key in ("a", "b"):
        brand = _brand(db, key.upper())
        product = _product(db, brand[0], f"Millet bar {key}")
        out[key] = {"brand": brand[0], "product": product, "owner": brand,
                    "sheet": _document(db, tmp_path, brand, f"{key} millet bar",
                                       visibility="SHARED_WITH_CREATORS", product_id=product,
                                       pages=SHEET, encoder=encoder),
                    "sample": _sample(db, tmp_path, brand, encoder),
                    "campaign": _campaign(db, brand[0], product)}
    out["a"]["real_guideline"] = _document(
        db, tmp_path, out["a"]["owner"], "A brand-wide millet bar guide",
        visibility="SHARED_WITH_CREATORS", product_id=None, pages=SHEET, encoder=encoder)
    return out


def _creator_sees(db, world, creator, **scope) -> set[UUID]:
    from app.ai.rag.scope import CreatorScope

    found: set[UUID] = set()
    for mode in ("keyword", "vector"):
        found |= _seen(db, CreatorScope(creator, **scope), mode, world["encoder"])
    return found


@pytest.mark.parametrize("kind", ["applied", "invited", "collaboration", "PASS"])
def test_a_linked_creator_sees_the_brands_sample_only_with_the_flag(db, world, kind):
    a = world["a"]
    creator = _creator(db)
    _link(db, kind, a["campaign"], creator, a["brand"])
    assert _creator_sees(db, world, creator) == {a["sheet"]}  # flag off: today's rule
    assert _creator_sees(db, world, creator, include_ai_samples=True) == {a["sheet"], a["sample"]}


@pytest.mark.parametrize("kind", ["none", "WITHDRAWN", "REJECTED", "REVIEW_REQUIRED"])
def test_an_unlinked_creator_sees_no_sample(db, world, kind):
    creator = _creator(db)
    if kind != "none":
        _link(db, kind, world["a"]["campaign"], creator, world["a"]["brand"])
    assert _creator_sees(db, world, creator, include_ai_samples=True) == set()


def test_never_another_brands_sample_nor_a_real_brand_wide_guideline(db, world):
    a, b = world["a"], world["b"]
    creator = _creator(db)
    _link(db, "applied", a["campaign"], creator, a["brand"])
    seen = _creator_sees(db, world, creator, include_ai_samples=True)
    assert b["sample"] not in seen and b["sheet"] not in seen
    assert a["real_guideline"] not in seen  # brand-wide but not a sample: out, as today


def test_a_campaign_question_gets_that_brands_sample_with_its_product(db, world):
    a, b = world["a"], world["b"]
    creator = _creator(db)
    _link(db, "applied", a["campaign"], creator, a["brand"])
    _link(db, "applied", b["campaign"], creator, b["brand"])
    narrowed = dict(product_id=a["product"], include_ai_samples=True)
    assert _creator_sees(db, world, creator, **narrowed) == {a["sheet"], a["sample"]}
    assert _creator_sees(db, world, creator, product_id=a["product"]) == {a["sheet"]}
    # the brand asking about its own campaign keeps its sample too
    for mode in ("keyword", "vector"):
        assert _seen(db, BrandScope(a["brand"], product_id=a["product"], include_ai_samples=True),
                     mode, world["encoder"]) == {a["sheet"], a["sample"]}


def test_a_product_less_campaign_gets_only_its_brands_sample(db, world):
    """Linked to A and B, asking in A's campaign that has no product: A's sample only; the
    product sheets are exactly what they are today (no narrowing without a product)."""
    a, b = world["a"], world["b"]
    creator = _creator(db)
    no_product = _campaign(db, a["brand"], None, "Brand film")
    _link(db, "applied", no_product, creator, a["brand"])
    _link(db, "applied", b["campaign"], creator, b["brand"])
    today = _creator_sees(db, world, creator)
    assert today == {b["sheet"]}
    pinned = _creator_sees(db, world, creator, include_ai_samples=True,
                           sample_brand_id=a["brand"])
    assert pinned == today | {a["sample"]}
    assert b["sample"] not in pinned


def test_the_api_pins_samples_to_the_campaign_asked_about(db, world):
    from app.ai.rag.scope import CreatorScope
    from app.services.knowledge_api import KnowledgeApiService

    a = world["a"]
    creator = _creator(db)
    _link(db, "applied", a["campaign"], creator, a["brand"])
    api = KnowledgeApiService(db, encoder=world["encoder"])
    scope = api._pin_samples(CreatorScope(creator, include_ai_samples=True), a["campaign"])
    assert scope.sample_brand_id == a["brand"]
    off = api._pin_samples(CreatorScope(creator), a["campaign"])
    assert off.sample_brand_id is None  # flag off: nothing changes


# ---- the B15 side card ----------------------------------------------------------------------------


def test_the_side_card_lists_the_campaigns_brand_sample_only_with_the_flag(db, world):
    from app.repositories.knowledge_campaigns_repo import KnowledgeCampaignsRepository

    a = world["a"]
    repo = KnowledgeCampaignsRepository(db)
    off = repo.shared_documents(a["campaign"])
    assert {d.id for d in off} == {a["sheet"]} and not any(d.is_sample for d in off)
    assert repo.shared_document_counts([a["campaign"]]) == {a["campaign"]: {"READY": 1}}
    on = repo.shared_documents(a["campaign"], samples=True)
    assert {d.id: d.is_sample for d in on} == {a["sheet"]: False, a["sample"]: True}
    assert repo.shared_document_counts([a["campaign"]], samples=True) == {
        a["campaign"]: {"READY": 2}}
    assert world["b"]["sample"] not in {d.id for d in on}


# ---- the answer cache -------------------------------------------------------------------------------


def test_the_cache_never_serves_a_sample_answer_with_the_flag_off_or_after_a_delete(
        db, tmp_path, monkeypatch):
    from app.core.config import settings
    from app.services.knowledge_answer import KnowledgeAnswerService, TTLCache
    from tests.unit.test_knowledge_answer import FakeLLM, answered

    for name, value in (("rag_answer_prompt", "v1"), ("rag_router_rules", "f61"),
                        ("rag_extractive", "f61"), ("rag_total_deadline_seconds", None),
                        ("rag_prompt_top_k", None), ("rag_max_excerpt_words", None),
                        ("rag_llm_enabled", True)):
        monkeypatch.setattr(settings, name, value)
    encoder = FakeEncoder()
    brand = _brand(db, "Cove")  # only a sample, so every excerpt the model sees is from it
    sample = _sample(db, tmp_path, brand, encoder)
    cache = TTLCache(3600)
    llm = FakeLLM(*(answered("Payment follows the approval of the final post.")
                    for _ in range(4)))
    question = "What does the guideline say about payment for the millet bar content?"

    def ask(on: bool):
        retriever = Retriever(db, QueryEncoder(encoder), candidates=50, neighbours=False)
        svc = KnowledgeAnswerService(db, None, chat_model=llm, model_label="fake@low",
                                     cache=cache, retriever=retriever, interactive=False)
        return svc.answer(question, BrandScope(brand[0], include_ai_samples=on))

    def cited_samples(result) -> set[str]:
        return {c["chunk_id"] for c in result.citations if UUID(c["document_id"]) == sample}

    first = ask(True)
    assert first.status == "ANSWERED", (first.decided_by, first.error_category, first.violations)
    assert not first.cache_hit and cited_samples(first)
    calls = len(llm.calls)
    again = ask(True)
    assert again.cache_hit and len(llm.calls) == calls  # flag on: the cached answer
    off = ask(False)
    assert not off.cache_hit and not cited_samples(off)  # flag off: never the cached one
    assert off.status == "NOT_COVERED"
    sample_chunks = {str(i) for i in db.scalars(sa.text(
        "SELECT id FROM document_chunks WHERE document_id = :d"), {"d": sample})}
    db.execute(sa.text("DELETE FROM document_chunks WHERE document_id = :d"), {"d": sample})
    db.execute(sa.text("DELETE FROM documents WHERE id = :d"), {"d": sample})
    after = ask(True)  # after --delete-ai-samples: the same question, flag still on
    assert not after.cache_hit
    assert not {c["chunk_id"] for c in after.citations} & sample_chunks
