"""AI data routing (app/ai/routing.py): which provider a chain call may use, the placeholders for
names, the routed chains in the services and in the LangGraph flow, and the log details."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.ai.agents.nodes import generate_explanation
from app.ai.chains import base
from app.ai.chains.base import run_routed
from app.ai.chains.explain_match import explain_match
from app.ai.llm import structured
from app.ai.prompts.explain_match_v1 import ExplanationOutput
from app.ai.prompts.proposal_draft_v1 import ProposalDraftOutput
from app.ai.routing import DataKind, Placeholders, Route, Subjects, decide
from app.core.config import settings
from app.database.base import Base
from app.models.ai_execution_log import AIExecutionLog
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.creator_profile import CreatorProfile
from app.models.document import Document
from app.models.enums import DataProvenance
from app.models.pair_label import PairLabel
from app.models.user import User
from app.repositories.ai_log_repo import sanitize_details
from app.services.ai_data_router import DataRouter
from app.services.campaign_match_workflow import CampaignMatchWorkflow, _Deps
from app.services.knowledge_answer import TTLCache
from app.services.match_explanation import MatchExplanationService, match_evidence
from app.services.proposal_draft import ProposalDraftService
from tests.unit.test_ai_chains import (
    ACTOR,
    CAMPAIGN,
    CREATOR,
    FakeCreators,
    FakeDiscovery,
    FakeLLM,
    detail,
    good_explanation,
    human,
)

S, R, G = DataKind.SYNTHETIC, DataKind.REAL, DataKind.GOLD
MAIN, FALLBACK, NONE = (Route("main", "all_synthetic"), Route("fallback", "real_data_zdr"),
                        Route("none", "real_data_no_zdr"))


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(_type, _compiler, **_kw) -> str:
    return "JSON"


class Fixed:
    """A router that always answers the same route."""

    def __init__(self, route: Route):
        self.result, self.seen = route, []

    def route(self, subjects: Subjects) -> Route:
        self.seen.append(subjects)
        return self.result


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    structured._working_method.clear()
    monkeypatch.setattr(settings, "ai_cost_per_1k_input_tokens", 0)
    monkeypatch.setattr(settings, "ai_cost_per_1k_output_tokens", 0)
    monkeypatch.setattr(settings, "groq_zdr_confirmed", False)


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def add_now(connection, _record) -> None:
        connection.create_function(
            "now", 0, lambda: datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f"))

    tables = ["users", "brand_profiles", "creator_profiles", "campaigns", "pair_labels", "documents",
              "ai_execution_logs"]
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[t] for t in tables])
    session = sessionmaker(bind=engine, autoflush=False)()
    yield session
    session.close()
    engine.dispose()


def logs(db: Session) -> list[AIExecutionLog]:
    return list(db.scalars(select(AIExecutionLog).order_by(AIExecutionLog.created_at)))


# ---- the rule --------------------------------------------------------------------------------

def zdr(on: bool):
    return settings.model_copy(update={"groq_zdr_confirmed": on})


@pytest.mark.parametrize(("kinds", "zdr_on", "ready", "expected"), [
    ([S, S], False, True, ("main", "all_synthetic")),
    ([S, S], True, False, ("main", "all_synthetic")),
    ([S, R], True, True, ("fallback", "real_data_zdr")),       # mixed: real wins
    ([S, G], True, True, ("fallback", "real_data_zdr")),       # gold counts as real
    ([R], False, True, ("none", "real_data_no_zdr")),          # ZDR off: nothing is sent
    ([S, R, G], False, True, ("none", "real_data_no_zdr")),
    ([R], True, False, ("none", "real_data_no_fallback")),     # Groq not configured
    ([], True, True, ("none", "no_subjects")),
])
def test_the_routing_rule(kinds, zdr_on, ready, expected):
    route = decide(kinds, zdr(zdr_on), fallback_ready=ready)
    assert (route.name, route.reason) == expected


def test_real_data_never_routes_to_the_main_provider():
    for kinds in ([R], [G], [S, R], [S, G], [R, G]):
        for on in (True, False):
            for ready in (True, False):
                assert decide(kinds, zdr(on), fallback_ready=ready).name != "main"


# ---- classification from the data ------------------------------------------------------------
# Seeded rows carry version-5 UUIDs (the seed import); everything the app creates is version 4.

SEED = uuid5(NAMESPACE_URL, "brandbridge-seed")


def seeded() -> UUID:
    return uuid5(SEED, uuid4().hex)


def _user(db, user_id) -> User:
    user = User(id=user_id, email=f"{uuid4().hex[:8]}@example.com", hashed_password="x")
    db.add(user)
    return user


def _brand(db, *, seed: bool, split=None) -> BrandProfile:
    owner = _user(db, seeded() if seed else uuid4())
    brand = BrandProfile(id=seeded() if seed else uuid4(), user_id=owner.id,
                         brand_name=f"Aurum Foods {uuid4().hex[:6]}", ml_split=split,
                         ml_split_assigned_at=datetime.now(UTC) if split else None)
    db.add(brand)
    return brand


def _campaign(db, brand, *, seed: bool) -> Campaign:
    campaign = Campaign(id=seeded() if seed else uuid4(), brand_profile_id=brand.id,
                        title="Launch")
    db.add(campaign)
    return campaign


def _creator(db, provenance, *, seed: bool = True, split=None) -> CreatorProfile:
    creator = CreatorProfile(id=seeded() if seed else uuid4(), user_id=uuid4(),
                             display_name="Kabita", data_provenance=provenance, ml_split=split,
                             ml_split_assigned_at=datetime.now(UTC) if split else None)
    db.add(creator)
    return creator


def _upload(db, owner) -> None:
    db.add(Document(id=uuid4(), owner_type="BRAND", owner_id=owner.id, brand_profile_id=owner.id,
                    document_type="GUIDELINE", filename="g.pdf", storage_uri="x/g.pdf",
                    uploaded_by=owner.user_id, title="Guidelines"))


def _ai_sample(db, owner) -> None:
    """The AI sample guideline the loader writes: a GUIDELINE document, not an upload."""
    db.add(Document(id=uuid4(), owner_type="BRAND", owner_id=owner.id, brand_profile_id=owner.id,
                    document_type="GUIDELINE", filename=f"ai-sample-guideline-{owner.id}.md",
                    storage_uri="x/s.md", uploaded_by=owner.user_id, title="Sample guideline"))


def kinds(db, **subjects) -> list[DataKind]:
    db.flush()
    return DataRouter(db).kinds(Subjects.of(**subjects))


def route(db, zdr_on=False, **subjects) -> tuple[str, str]:
    db.flush()
    r = DataRouter(db, config=zdr(zdr_on)).route(Subjects.of(**subjects))
    return r.name, r.reason


def test_creators(db):
    synthetic = _creator(db, DataProvenance.SYNTHETIC)
    public = _creator(db, DataProvenance.PUBLIC_OBSERVABLE)                # real public creators
    signup = _creator(db, DataProvenance.CREATOR_PROVIDED, seed=False)
    app_synthetic = _creator(db, DataProvenance.SYNTHETIC, seed=False)     # not from the seed
    test_split = _creator(db, DataProvenance.SYNTHETIC, split="test")      # gold
    assert kinds(db, creators=[synthetic.id, public.id, signup.id, app_synthetic.id,
                               test_split.id, uuid4()]) == [S, R, R, R, G, R]


def test_brands_and_campaigns(db):
    seeded_brand, app_brand = _brand(db, seed=True), _brand(db, seed=False)
    gold_brand, uploaded = _brand(db, seed=True, split="test"), _brand(db, seed=True)
    _upload(db, uploaded)
    db.flush()
    seeded_campaign = _campaign(db, seeded_brand, seed=True)
    app_campaign_on_seeded = _campaign(db, seeded_brand, seed=False)
    campaign_on_app_brand = _campaign(db, app_brand, seed=False)
    gold_campaign = _campaign(db, gold_brand, seed=True)
    assert kinds(db, brands=[seeded_brand.id, app_brand.id, gold_brand.id, uploaded.id]) == [
        S, R, G, R]
    assert kinds(db, campaigns=[seeded_campaign.id, app_campaign_on_seeded.id,
                                campaign_on_app_brand.id, gold_campaign.id]) == [S, R, R, G]


def test_a_seeded_brand_owned_by_an_app_user_is_real(db):
    owner = _user(db, uuid4())
    brand = BrandProfile(id=seeded(), user_id=owner.id, brand_name="Mixed")
    db.add(brand)
    assert kinds(db, brands=[brand.id]) == [R]


def test_human_labels_make_a_pair_gold(db):
    brand = _brand(db, seed=True)
    creator = _creator(db, DataProvenance.SYNTHETIC)
    db.flush()
    campaign = _campaign(db, brand, seed=True)
    db.flush()
    db.add(PairLabel(id=uuid4(), campaign_id=campaign.id, creator_id=creator.id,
                     rater_id="person", label_source="pairs-v1-human", rubric_version="v1"))
    assert kinds(db, creators=[creator.id], campaigns=[campaign.id]) == [G, G]


def test_seeded_brand_and_synthetic_creator_go_to_gemini(db):
    brand, creator = _brand(db, seed=True), _creator(db, DataProvenance.SYNTHETIC)
    db.flush()
    campaign = _campaign(db, brand, seed=True)
    subjects = dict(creators=[creator.id], brands=[brand.id], campaigns=[campaign.id])
    assert route(db, **subjects) == ("main", "all_synthetic")
    assert route(db, zdr_on=True, **subjects) == ("main", "all_synthetic")


def test_seeded_brand_and_real_creator_go_to_groq_or_the_template(db):
    brand, creator = _brand(db, seed=True), _creator(db, DataProvenance.PUBLIC_OBSERVABLE)
    db.flush()
    campaign = _campaign(db, brand, seed=True)
    subjects = dict(creators=[creator.id], brands=[brand.id], campaigns=[campaign.id])
    assert route(db, **subjects) == ("none", "real_data_no_zdr")
    assert route(db, zdr_on=True, **subjects)[0] in ("fallback", "none")  # none: Groq not set up


def test_a_signed_up_brand_is_real_with_any_creator(db, monkeypatch):
    monkeypatch.setattr("app.ai.llm.provider.fallback_configured", lambda config=None: True)
    brand, creator = _brand(db, seed=False), _creator(db, DataProvenance.SYNTHETIC)
    db.flush()
    campaign = _campaign(db, brand, seed=False)
    subjects = dict(creators=[creator.id], brands=[brand.id], campaigns=[campaign.id])
    assert route(db, **subjects) == ("none", "real_data_no_zdr")
    assert route(db, zdr_on=True, **subjects) == ("fallback", "real_data_zdr")


def test_user_typed_text_always_counts_as_real(db):
    brand, creator = _brand(db, seed=True), _creator(db, DataProvenance.SYNTHETIC)
    db.flush()
    assert kinds(db, creators=[creator.id], brands=[brand.id], user_text=True) == [S, S, R]
    assert route(db, creators=[creator.id], brands=[brand.id],
                 user_text=True) == ("none", "real_data_no_zdr")
    assert route(db, user_text=True) == ("none", "real_data_no_zdr")


# ---- the routed chain: which provider is called ----------------------------------------------

@pytest.fixture()
def providers(monkeypatch):
    gemini, groq = FakeLLM(), FakeLLM()
    monkeypatch.setattr(base, "chain_model", lambda **_kw: gemini)
    monkeypatch.setattr(base, "chain_fallback_model", lambda **_kw: groq)
    return gemini, groq


@pytest.fixture()
def gemini_first(monkeypatch):
    """AI_PROVIDER_ORDER=gemini_first: the order before Task C (the rollback setting)."""
    monkeypatch.setattr(settings, "ai_provider_order", "gemini_first")


def test_fallback_route_calls_only_groq_and_never_retries_on_gemini(providers, gemini_first):
    gemini, groq = providers
    groq.outputs = [RuntimeError("groq down")]
    run = run_routed(ExplanationOutput, [], FALLBACK)
    assert not run.ok and len(groq.calls) == 1 and gemini.calls == []


def test_main_route_keeps_the_gemini_then_groq_retry_for_synthetic_data(providers,
                                                                         gemini_first):
    gemini, groq = providers
    gemini.outputs, groq.outputs = [RuntimeError("gemini down")], [good_explanation()]
    run = run_routed(ExplanationOutput, [], MAIN)
    assert run.ok and len(gemini.calls) == 1 and len(groq.calls) == 1


@pytest.mark.parametrize("route", [NONE, None])
def test_no_route_sends_nothing(providers, route):
    gemini, groq = providers
    run = run_routed(ExplanationOutput, [], route)
    assert (run.failure, gemini.calls, groq.calls) == ("not_routed", [], [])


# ---- placeholders ----------------------------------------------------------------------------

def test_placeholders_hide_and_restore_names():
    names = Placeholders.build(brands=["Nykaa Beauty", "Nykaa", "AB"], people=["Kabita"])
    hidden = names.hide("Nykaa Beauty x kabita; Nykaa again. Kabitas stay.")
    assert hidden == "BRAND_1 x PERSON_1; BRAND_2 again. Kabitas stay."  # "AB" is too short
    assert names.restore(hidden) == "Nykaa Beauty x Kabita; Nykaa again. Kabitas stay."


def test_the_chain_sees_tokens_and_the_output_gets_the_names_back():
    llm = FakeLLM(ExplanationOutput(summary="PERSON_1 suits BRAND_1: budget fit 90 %."))
    facts = match_evidence(detail())
    facts = facts.model_copy(update={"missing": ["Kabita's rate card for Aurum Foods"]})
    names = Placeholders.build(brands=["Aurum Foods"], people=["Kabita"])
    run = explain_match(facts, route=MAIN, placeholders=names, model=llm)
    sent = human(llm)
    assert "Kabita" not in sent and "Aurum Foods" not in sent and "PERSON_1" in sent
    assert run.output.summary == "Kabita suits Aurum Foods: budget fit 90 %."


def test_the_proposal_draft_sends_no_names_and_restores_them(db):
    llm = FakeLLM(ProposalDraftOutput(subject="Invite for PERSON_1",
                                      message="Hi PERSON_1, BRAND_1 would like 3 reels."))
    service = ProposalDraftService(db, discovery=FakeDiscovery(detail()), creators=FakeCreators(),
                                   guidelines=lambda *_: [], model=llm, router=Fixed(FALLBACK))
    out = service.draft(ACTOR, CAMPAIGN, CREATOR)
    sent = human(llm)
    assert "Kabita" not in sent and "Aurum Foods" not in sent
    assert out.source == "ai" and out.message == "Hi Kabita, Aurum Foods would like 3 reels."
    assert logs(db)[0].details["llm_route"] == "fallback"


# ---- services and the log --------------------------------------------------------------------

def test_zdr_off_uses_the_template_without_calling_any_model(db):
    llm = FakeLLM(good_explanation())
    service = MatchExplanationService(db, discovery=FakeDiscovery(detail()), model=llm,
                                      cache=TTLCache(60), router=Fixed(NONE))
    out = service.explain(CAMPAIGN, CREATOR, ACTOR)
    assert out.source == "template" and llm.calls == []
    assert out.note == "Written from the match data. The AI assistant isn't used for this data."
    row = logs(db)[0]
    assert (row.status, row.error_category, row.provider) == ("FALLBACK", "not_routed", None)
    assert (row.details["llm_route"], row.details["llm_route_reason"]) == ("none",
                                                                           "real_data_no_zdr")


def test_the_explanation_routes_on_the_match_subjects(db):
    router = Fixed(MAIN)
    MatchExplanationService(db, discovery=FakeDiscovery(detail()), model=FakeLLM(
        good_explanation()), cache=TTLCache(60), router=router).explain(CAMPAIGN, CREATOR, ACTOR)
    subjects = router.seen[0]
    assert subjects.creator_ids == (CREATOR,) and subjects.campaign_ids == (CAMPAIGN,)
    assert len(subjects.brand_ids) == 1
    assert logs(db)[0].details["llm_route"] == "main"


def test_route_details_are_whitelisted():
    assert sanitize_details({"llm_route": "fallback", "llm_route_reason": "real_data_zdr"}) == {
        "llm_route": "fallback", "llm_route_reason": "real_data_zdr"}
    assert sanitize_details({"llm_route": "gemini", "llm_route_reason": "Kabita"}) == {}


# ---- LangGraph -------------------------------------------------------------------------------

def test_the_graph_explains_through_the_routed_chain(db):
    llm = FakeLLM(good_explanation())
    explanations = MatchExplanationService(db, discovery=FakeDiscovery(detail()), model=llm,
                                           cache=TTLCache(60), router=Fixed(NONE))
    workflow = CampaignMatchWorkflow(db, discovery=FakeDiscovery(detail()),
                                     explanations=explanations)
    deps = _Deps(workflow, SimpleNamespace(id=ACTOR.id))
    out = generate_explanation({"campaign_id": str(CAMPAIGN),
                                "candidates": [{"creator_id": str(CREATOR)}]}, deps)
    assert out["explanation_objects"][str(CREATOR)]["source"] == "template"
    assert llm.calls == [] and logs(db)[0].details["llm_route"] == "none"


def test_the_graph_services_route_by_default(db):
    workflow = CampaignMatchWorkflow(db, discovery=FakeDiscovery(detail()))
    assert isinstance(workflow.explanations._router, DataRouter)
    assert isinstance(workflow.drafts._router, DataRouter)


def test_an_ai_sample_guideline_is_not_an_upload(db):
    sampled, both = _brand(db, seed=True), _brand(db, seed=True)
    _ai_sample(db, sampled)
    _ai_sample(db, both)
    _upload(db, both)                       # a real upload next to the sample still makes it real
    assert kinds(db, brands=[sampled.id, both.id]) == [S, R]
