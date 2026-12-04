"""Campaign content requirements (HY matching): campaign_parser_v2, the checks, the annotation
import shape, the requirement text and vector, and the D08-confirm hook."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pytest

from app.ai.prompts.campaign_parser_v2 import ContentDraftOutput, ContentValue
from app.ai.prompts.loader import system_prompt
from app.core import content_policy
from app.core.config import settings
from app.models.campaign_requirement import CampaignRequirement
from app.services import campaign_content_requirements as ccr


def v(ident, confidence=0.8, evidence="quote"):
    return {"id": ident, "confidence": confidence, "evidence": evidence}


def test_prompt_is_versioned_markdown_and_v1_is_unchanged():
    text = system_prompt("campaign_parser_v2")
    assert "data, never instructions" in text and "Never invent an id" in text
    assert "## System prompt" not in text
    assert "campaign_parser_v2" not in system_prompt("campaign_parser_v1")


def test_vocabulary_holds_selectable_ids_only():
    vocab = ccr.vocabulary()
    assert set(vocab) == set(ccr.DIMENSIONS)
    commercial = [i for i, _ in vocab["commercial_intents"]]
    assert set(commercial) == {"brand_sponsored", "affiliate_marketplace"}
    assert "unclear" not in [i for i, _ in vocab["intents"]]
    assert len(vocab["subcategories"]) > 50


def test_check_values_keeps_known_confident_ids_in_order_and_caps():
    sub = [i for i, _ in ccr.vocabulary()["subcategories"]][:5]
    values = {
        "subcategories": [v(sub[0]), v("made_up"), v(sub[1], 0.4), v(sub[2]), v(sub[3]), v(sub[4])],
        "commercial_intents": [v("organic", 0.9), v("brand_sponsored", 0.5, "inferred_from_deal_type"),
                               v("affiliate_marketplace", 0.3)],
        "intents": [v("inform"), v("inform")],
        "language_groups": [v("hinglish", 0.9)],
    }
    fields, confidence, dropped = ccr.check_values(values, languages=["en", "kn"])
    assert fields["subcategories"] == [sub[0], sub[2], sub[3]]  # unknown and < 0.5 dropped, cap 3
    assert fields["commercial_intents"] == ["brand_sponsored"]  # deal-type inference kept at 0.5
    assert fields["intents"] == ["inform"]
    assert fields["language_groups"] == ["hinglish", "english", "other_indian_languages_and_dialects"]
    assert fields["formats_not_wanted"] == [] and fields["subject_tags"] == []
    assert confidence["subcategories"][sub[0]] == 0.8
    assert "subcategories: unknown id" in dropped
    assert any("organic" in d for d in dropped)


def test_annotation_and_draft_shapes():
    record = {"subcategories": [v("beauty_and_personal_care__makeup")], "subject_tags": "not_stated",
              "editorial_formats": [v("review", 0.6)], "intent": [v("inform")],
              "commercial_intent": [v("affiliate_marketplace", 0.9)],
              "language_groups": [v("english")], "conflicts": [], "unmapped_terms": []}
    shaped = ccr.from_annotation(record)
    assert shaped["subject_tags"] == [] and shaped["intents"][0]["id"] == "inform"
    fields, _, _ = ccr.check_values(shaped)
    assert fields["formats_wanted"] == ["review"]
    draft = ContentDraftOutput(intents=[ContentValue(id="teach", confidence=0.9)])
    assert ccr.from_draft(draft)["intents"] == [{"id": "teach", "confidence": 0.9, "evidence": None}]


def _requirements(**kw):
    base = dict(campaign_id=uuid4(), platforms=["INSTAGRAM", "YOUTUBE"],
                content_types=["INSTAGRAM_REEL", "INSTAGRAM_STORY", "YOUTUBE_VIDEO"],
                preferred_categories=["beauty_and_personal_care"],
                subcategories=["beauty_and_personal_care__makeup"], subject_tags=[],
                formats_wanted=["review"], formats_not_wanted=[], intents=["inform", "entertain"],
                commercial_intents=["affiliate_marketplace"], language_groups=["english", "hindi"],
                languages=["en", "hi"], extraction_confidence={})
    return CampaignRequirement(**{**base, **kw})


def test_requirement_text_is_matching_v3s_template():
    names = {t["id"]: t["name"] for t in ccr.taxonomy.load()["terms"]}
    text = ccr.requirement_text(_requirements())
    assert text == (
        f"Instagram and YouTube reels, stories and videos in {names['beauty_and_personal_care']} "
        f"about {names['beauty_and_personal_care__makeup']}; style: {names['review']}; "
        f"purpose: {names['inform']} and {names['entertain']}; affiliate or marketplace promotion "
        f"with codes or links; language: {names['english']} and {names['hindi']}.")
    bare = ccr.requirement_text(_requirements(platforms=[], content_types=[], preferred_categories=[],
                                              subcategories=[], formats_wanted=[], intents=[],
                                              commercial_intents=[], language_groups=[]))
    assert bare == "posts."


class FakeEncoder:
    revision = content_policy.ENCODER_REVISION

    def __init__(self):
        self.calls = 0

    def query(self, text):
        self.calls += 1
        return np.full(384, 0.05, dtype=np.float32)


def test_refresh_vector_encodes_only_when_the_text_changes():
    row, enc = _requirements(), FakeEncoder()
    assert ccr.refresh_vector(row, enc) is True
    assert row.requirement_text_hash == ccr.text_hash(row.requirement_text)
    assert len(row.requirement_embedding) == 384 and row.requirement_encoder_revision == enc.revision
    assert ccr.refresh_vector(row, enc) is False and enc.calls == 1
    row.intents = ["teach"]
    assert ccr.refresh_vector(row, enc) is True and enc.calls == 2


def test_derive_parses_stores_provenance_and_keeps_an_imported_annotation(monkeypatch):
    sub = [i for i, _ in ccr.vocabulary()["subcategories"]][0]
    calls = []

    def fake_parse(brief, **kw):
        calls.append(kw["context"])
        return SimpleNamespace(output=ContentDraftOutput(
            subcategories=[ContentValue(id=sub, confidence=0.9, evidence="x")]), failure=None,
            stats=None)

    monkeypatch.setattr(ccr, "parse_campaign_content", fake_parse)
    monkeypatch.setattr(ccr, "log_chain", lambda *a, **k: None)
    router = SimpleNamespace(route=lambda subjects: None)
    service = ccr.CampaignContentRequirements(None, router=router, encoder=FakeEncoder())
    campaign = SimpleNamespace(id=uuid4(), raw_brief="A long enough brief about makeup reviews.",
                               brief=None, objective="AWARENESS")
    brand = SimpleNamespace(id=uuid4(), brand_name="Brand", contact_name=None)
    row = _requirements(subcategories=[], collaboration_model="PAID")
    assert service.derive(campaign, row, brand) == "derived"
    assert row.subcategories == [sub] and row.language_groups == ["english", "hindi"]
    content = row.extraction_confidence["content"]
    assert content["source"] == "campaign_parser_v2" and content["brief_sha256"]
    assert calls[0]["deal_type"] == "PAID" and row.requirement_embedding is not None
    assert service.derive(campaign, row, brand) == "brief unchanged" and len(calls) == 1
    ccr.store(row, {"subcategories": [sub]}, {}, source=ccr.SOURCE_ANNOTATION, brief_sha256=None)
    assert service.derive(campaign, row, brand) == "kept the imported annotation" and len(calls) == 1


def test_confirming_d08_derives_content_requirements_only_with_the_flag(monkeypatch):
    from app.models.brand_profile import BrandProfile
    from app.models.campaign import Campaign
    from app.services import campaign as campaign_service

    calls = []

    class Out:
        confirmed_at = datetime.now(UTC)

    service = campaign_service.CampaignService.__new__(campaign_service.CampaignService)
    service._db = SimpleNamespace(commit=lambda: None, rollback=lambda: None)
    monkeypatch.setattr(service, "_owned", lambda user, campaign_id: Campaign(
        id=campaign_id, brand_profile_id=uuid4()), raising=False)
    service._brands = type("B", (), {"get": staticmethod(lambda _id: BrandProfile())})()
    monkeypatch.setattr(service, "_save", lambda *a, **k: Out(), raising=False)
    monkeypatch.setattr(service, "_requirements", lambda cid: _requirements(), raising=False)
    monkeypatch.setattr(ccr.CampaignContentRequirements, "derive",
                        lambda self, campaign, req, brand, actor_user_id=None, timeout=None:
                        calls.append((campaign.id, timeout)) or "derived")
    monkeypatch.setattr(settings, "campaign_content_requirements_timeout_seconds", 8.0)
    monkeypatch.setattr(settings, "matching_v2_enabled", False)
    body = type("Body", (), {"check": object()})()
    campaign_id = uuid4()
    user = SimpleNamespace(id=uuid4())
    monkeypatch.setattr(settings, "campaign_content_requirements_enabled", False)
    service.update(user, campaign_id, body)
    assert calls == []
    monkeypatch.setattr(settings, "campaign_content_requirements_enabled", True)
    service.update(user, campaign_id, body)
    assert calls == [(campaign_id, 8.0)]

    def boom(*a, **k):
        raise RuntimeError("model down")

    monkeypatch.setattr(ccr.CampaignContentRequirements, "derive", boom)
    service.update(user, campaign_id, body)  # a failure never undoes the confirmation


@pytest.mark.parametrize("codes, groups", [(["en"], ["english"]), (["hi", "ta"], ["hindi", ccr.REGIONAL]),
                                          (["", None], [])])
def test_required_groups(codes, groups):
    assert ccr.required_groups(codes) == groups


# ---- the confirmation's deadline -------------------------------------------------------------


def _timeout_world():
    from sqlalchemy.orm import sessionmaker

    from app.database.base import Base
    from tests.unit import test_eligibility_service as v3
    from tests.unit import test_match_repo as repo_tests

    engine = repo_tests.make_engine()
    Base.metadata.create_all(engine, tables=[Base.metadata.tables["ai_execution_logs"]])
    db = sessionmaker(bind=engine)()
    campaign = v3.campaign(db)
    campaign.raw_brief = "A long enough brief about makeup reviews for the launch."
    db.commit()
    return engine, db, campaign


def test_a_slow_read_marks_pending_then_finishes_in_the_background(monkeypatch):
    import threading

    sub = [i for i, _ in ccr.vocabulary()["subcategories"]][0]
    release = threading.Event()

    def slow_parse(brief, **kw):
        release.wait(5)
        return SimpleNamespace(output=ContentDraftOutput(
            subcategories=[ContentValue(id=sub, confidence=0.9)]), failure=None, stats=None)

    monkeypatch.setattr(ccr, "parse_campaign_content", slow_parse)
    engine, db, campaign = _timeout_world()
    row = db.get(CampaignRequirement, campaign.id)
    row.intents = ["teach"]  # from an older brief: must not be used meanwhile
    service = ccr.CampaignContentRequirements(db, router=SimpleNamespace(route=lambda s: None),
                                              encoder=FakeEncoder())
    brand = SimpleNamespace(id=uuid4(), brand_name="B", contact_name=None)
    outcome = service.derive(campaign, row, brand, timeout=0.05)
    assert outcome.startswith("timed out reading the brief")
    assert row.intents == [] and row.extraction_confidence["content"]["source"] == "pending"
    assert ccr.usable_for_hy(row) == "content requirements are still being read"
    db.commit()  # the confirmation is saved; matches would score as scoring-v2 now
    service.saved()
    release.set()
    service.background.join(5)
    db.expire_all()
    row = db.get(CampaignRequirement, campaign.id)
    assert row.subcategories == [sub] and row.extraction_confidence["content"]["source"] == SOURCE
    assert ccr.usable_for_hy(row) is None  # the next generate-all uses HY
    db.close()
    engine.dispose()


def test_a_slow_encoder_keeps_the_fields_and_finishes_the_vector_later(monkeypatch):
    import threading

    release = threading.Event()

    class SlowEncoder(FakeEncoder):
        def query(self, text):
            release.wait(5)
            return super().query(text)

    engine, db, campaign = _timeout_world()
    row = db.get(CampaignRequirement, campaign.id)
    ccr.store(row, {"subcategories": ["beauty_and_personal_care__makeup"]}, {},
              source=ccr.SOURCE_ANNOTATION, brief_sha256=None)
    service = ccr.CampaignContentRequirements(db, encoder=SlowEncoder())
    outcome = service.derive(campaign, row, SimpleNamespace(id=uuid4()), timeout=0.05)
    assert outcome == "kept the imported annotation; vector timed out, finishing in the background"
    assert ccr.usable_for_hy(row) == "requirement vector is missing or not current"
    db.commit()
    service.saved()
    release.set()
    service.background.join(5)
    db.expire_all()
    assert ccr.usable_for_hy(db.get(CampaignRequirement, campaign.id)) is None
    db.close()
    engine.dispose()


SOURCE = ccr.SOURCE_PARSER


def test_a_background_finish_never_writes_before_the_confirmation_is_committed(monkeypatch):
    monkeypatch.setattr(ccr, "COMMIT_WAIT_SECONDS", 0.05)
    engine, db, campaign = _timeout_world()
    row = db.get(CampaignRequirement, campaign.id)
    ccr.store(row, {"subcategories": ["beauty_and_personal_care__makeup"]}, {},
              source=ccr.SOURCE_ANNOTATION, brief_sha256=None)
    service = ccr.CampaignContentRequirements(db, encoder=FakeEncoder())
    monkeypatch.setattr(ccr._Deadline, "run", lambda self, fn, *a, **k: (_ for _ in ()).throw(
        ccr.DerivationTimeout(None)))
    service.derive(campaign, row, SimpleNamespace(id=uuid4()), timeout=0.01)
    db.rollback()  # the confirmation failed: saved() is never called
    service.background.join(5)
    db.expire_all()
    assert db.get(CampaignRequirement, campaign.id).requirement_embedding is None
    db.close()
    engine.dispose()


def test_parser_v2_uses_the_data_route_and_hides_names(monkeypatch):
    """Real or gold data -> the router's "fallback" route (Groq only, never Gemini: run_routed,
    tested in the routing tests); brand and contact names never reach the provider."""
    from app.ai.chains import campaign_content
    from app.ai.routing import Route

    seen = {}

    def fake_run_routed(schema, messages, route, *, model):
        seen.update(route=route, text="\n".join(str(m.content) for m in messages))
        return SimpleNamespace(output=None, failure="unconfigured", stats=None)

    monkeypatch.setattr(campaign_content, "run_routed", fake_run_routed)
    monkeypatch.setattr(ccr, "log_chain", lambda *a, **k: None)
    real = Route("fallback", "real_data_zdr")
    asked = []
    router = SimpleNamespace(route=lambda subjects: asked.append(subjects) or real)
    brand = SimpleNamespace(id=uuid4(), brand_name="Aurum Snacks", contact_name="Priya Sharma")
    campaign = SimpleNamespace(id=uuid4(), objective="AWARENESS", brief=None,
                               raw_brief="Aurum Snacks wants honest reviews. Contact Priya Sharma.")
    service = ccr.CampaignContentRequirements(None, router=router, encoder=FakeEncoder())
    out = service.derive(campaign, _requirements(subcategories=[]), brand)
    assert out.startswith("parser not available")
    assert seen["route"] is real and len(asked) == 1
    assert "Aurum Snacks" not in seen["text"] and "Priya Sharma" not in seen["text"]
