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
                        lambda self, campaign, req, brand, actor_user_id=None: calls.append(campaign.id)
                        or "derived")
    monkeypatch.setattr(settings, "matching_v2_enabled", False)
    body = type("Body", (), {"check": object()})()
    campaign_id = uuid4()
    user = SimpleNamespace(id=uuid4())
    monkeypatch.setattr(settings, "campaign_content_requirements_enabled", False)
    service.update(user, campaign_id, body)
    assert calls == []
    monkeypatch.setattr(settings, "campaign_content_requirements_enabled", True)
    service.update(user, campaign_id, body)
    assert calls == [campaign_id]

    def boom(*a, **k):
        raise RuntimeError("model down")

    monkeypatch.setattr(ccr.CampaignContentRequirements, "derive", boom)
    service.update(user, campaign_id, body)  # a failure never undoes the confirmation


@pytest.mark.parametrize("codes, groups", [(["en"], ["english"]), (["hi", "ta"], ["hindi", ccr.REGIONAL]),
                                          (["", None], [])])
def test_required_groups(codes, groups):
    assert ccr.required_groups(codes) == groups
