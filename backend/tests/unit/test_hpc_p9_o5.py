"""HPC Topic 2 P9 · O5 (AI_MAX_TOKENS_BY_PROMPT): a max_tokens cap per prompt version, and the
prompts' static text first. Off by default (empty): every prompt keeps today's budget."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from test_ai_chains import FakeLLM, good_explanation

from app.ai.chains import base
from app.ai.chains.explain_match import explain_match
from app.ai.prompts import (
    agreement_draft_v1,
    campaign_parser_v1,
    explain_match_v1,
    knowledge_answer_v1,
    proposal_draft_v1,
)
from app.ai.prompts.explain_match_v1 import CampaignFacts, MatchEvidence, PriceFacts, Scores
from app.ai.routing import Route
from app.core.config import Settings, parse_max_tokens_by_prompt, settings
from app.services import knowledge_api

CAPS = "knowledge_answer_v1=224,explain_match_v1=160,campaign_parser_v1=512"  # prompt_tokens.py


def evidence(**overrides) -> MatchEvidence:
    data = {"reader": "brand", "status": "eligible",
            "scores": Scores(overall_pct=72, brand_side_pct=70, creator_side_pct=75),
            "campaign": CampaignFacts(objective="Awareness"), "price": PriceFacts(band="mid")}
    return MatchEvidence(**{**data, **overrides})


@pytest.fixture(autouse=True)
def no_caps(monkeypatch):
    monkeypatch.setattr(settings, "ai_max_tokens_by_prompt", "")


# ---- the setting -----------------------------------------------------------------------------

def test_off_by_default():
    assert Settings.model_fields["ai_max_tokens_by_prompt"].default == ""
    assert settings.max_tokens_for("explain_match_v1", 1200) == 1200


def test_parse_and_lookup(monkeypatch):
    assert parse_max_tokens_by_prompt(CAPS)["campaign_parser_v1"] == 512
    assert parse_max_tokens_by_prompt(" a=16 , ") == {"a": 16}
    monkeypatch.setattr(settings, "ai_max_tokens_by_prompt", CAPS)
    assert settings.max_tokens_for("explain_match_v1", 1200) == 160
    assert settings.max_tokens_for("proposal_draft_v1", 1200) == 1200  # not measured: default
    assert settings.max_tokens_for(None, 1200) == 1200


@pytest.mark.parametrize("bad", ["explain_match_v1", "explain_match_v1=lots", "=128",
                                 "explain_match_v1=8"])
def test_a_bad_entry_fails_at_startup(bad):
    with pytest.raises(ValidationError, match="AI_MAX_TOKENS_BY_PROMPT"):
        Settings(ai_max_tokens_by_prompt=bad)


# ---- where the cap is applied ----------------------------------------------------------------

def test_chain_settings_use_the_prompts_cap(monkeypatch):
    monkeypatch.setattr(settings, "ai_chain_max_tokens", 1200)
    monkeypatch.setattr(settings, "ai_max_tokens_by_prompt", CAPS)
    assert base.chain_settings(prompt="campaign_parser_v1").llm_max_tokens == 512
    assert base.chain_settings(prompt="proposal_draft_v1").llm_max_tokens == 1200
    assert base.chain_settings().llm_max_tokens == 1200


@pytest.mark.parametrize("caps, expected", [("", 1200), (CAPS, 160)])
def test_a_chain_builds_its_client_with_its_cap(monkeypatch, caps, expected):
    """explain_match passes its prompt version to run_chain; the primary and the fallback
    client are both built with that prompt's cap, and the answer is the same."""
    monkeypatch.setattr(settings, "ai_chain_max_tokens", 1200)
    monkeypatch.setattr(settings, "ai_max_tokens_by_prompt", caps)
    monkeypatch.setattr(settings, "ai_client_cache", False)
    built = []

    def get_chat_model(config):
        built.append(("primary", config.llm_max_tokens))
        return FakeLLM(good_explanation())

    def get_fallback_chat_model(config):
        built.append(("fallback", config.llm_max_tokens))
        return None

    monkeypatch.setattr(base, "get_chat_model", get_chat_model)
    monkeypatch.setattr(base, "get_fallback_chat_model", get_fallback_chat_model)
    run = explain_match(evidence(), route=Route("main", "all_synthetic"))
    assert run.output == good_explanation()
    assert sorted(built) == [("fallback", expected), ("primary", expected)]


@pytest.mark.parametrize("prompt, caps, expected", [
    ("v1", "", 400), ("v1", CAPS, 224), ("v2", CAPS, 400), ("v2", "knowledge_answer_v2=256", 256)])
def test_the_rag_client_uses_its_cap(monkeypatch, prompt, caps, expected):
    """The Ask client (Groq, on the "fallback" data route) gets the cap of the RAG prompt in
    use (RAG_ANSWER_PROMPT); v2 was not measured on Kaggle, so CAPS leaves it at the default."""
    monkeypatch.setattr(settings, "llm_max_tokens", 400)
    monkeypatch.setattr(settings, "rag_answer_prompt", prompt)
    monkeypatch.setattr(settings, "ai_max_tokens_by_prompt", caps)
    monkeypatch.setattr(knowledge_api, "ask_route", lambda: Route("fallback", "real_data_zdr"))
    seen = []
    monkeypatch.setattr(knowledge_api, "get_fallback_chat_model",
                        lambda config: seen.append(config.llm_max_tokens) or object())
    knowledge_api._build_chat_model.cache_clear()
    try:
        knowledge_api._build_chat_model()
    finally:
        knowledge_api._build_chat_model.cache_clear()
    assert seen == [expected]


# ---- static text first (prefix-cache friendly) -----------------------------------------------

def _builders():
    facts = dict(sender="brand", brand_name="Aurum", creator_name="Asha",
                 campaign_title="Millet bar launch")
    return {
        "explain_match_v1": (explain_match_v1, lambda x: explain_match_v1.build_messages(
            evidence(scores=Scores(overall_pct=x, creator_side_pct=x)))),
        "campaign_parser_v1": (campaign_parser_v1, lambda x: campaign_parser_v1.build_messages(
            f"brief {x}", platforms=["INSTAGRAM"], deliverables=[], category_ids=[])),
        "agreement_draft_v1": (agreement_draft_v1, lambda x: agreement_draft_v1.build_messages(
            [f"1. Clause {x}"], [])),
        "proposal_draft_v1": (proposal_draft_v1, lambda x: proposal_draft_v1.build_messages(
            proposal_draft_v1.ProposalFacts(**facts, creator_ask_inr=x), [])),
        "knowledge_answer_v1": (knowledge_answer_v1, lambda x: knowledge_answer_v1.build_messages(
            f"question {x}", [("c1", "Guide", None, 1, 1, f"text {x}")])),
    }


@pytest.mark.parametrize("name", list(_builders()))
def test_every_prompt_starts_with_the_same_static_system_message(name):
    """O5 asks for the static rules first so a prefix cache (vLLM, provider-side caches) can
    reuse them. Every builder already does this: the system message is identical for any
    input, and the request's own data comes after it (hpc/t2/prompt_tokens.py: 48-83 % of
    each prompt is this static prefix)."""
    _, build = _builders()[name]
    first, second = build(41), build(97)
    assert first[0].type == "system" and second[0].type == "system"
    assert first[0].content == second[0].content
    assert "97" not in first[0].content and "41" not in second[0].content
    assert first[1:] != second[1:]
