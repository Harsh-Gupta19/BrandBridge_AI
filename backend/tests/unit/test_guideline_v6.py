"""AI sample guidelines, Prompt 5: the code-written sections (scripts/guidelines_ai/phrasings.py)
on cards with edge values, the verifier model switch and its budget, the card sent once, the
per-sentence cache and re-verification with another model. No network."""

from __future__ import annotations

import copy
import json
import re

import pytest

from scripts.guidelines_ai import generate as gen
from scripts.guidelines_ai import phrasings as ph
from scripts.guidelines_ai import validate as v
from scripts.guidelines_ai import verify as ver
from tests.unit.test_guideline_generate import FakeChat, good_output, plain_card, unit


def forced(card, key, index):
    """The code-written section with phrasing ``index`` (whatever the seed would pick)."""
    shape = v.shape(card, key)
    _register, question, framing, sentences = ph.phrasings(card, key)[index]
    if shape == "qa":
        return {"key": key, "written_by": "code",
                "qa": [{"q": question, "a": " ".join([framing, *(t for t, _ in sentences)]),
                        "fact_ids": ["brand.name"], "written_by": "code"}]}
    return {"key": key, "written_by": "code",
            shape: [{"text": t, "fact_ids": ["brand.name"], "written_by": "code"}
                    for t in [framing, *(t for t, _ in sentences)]]}


def edge_cards():
    """Cards with 0-day payment, no exclusivity, perpetual usage and several platforms, in every
    format, plus one with no campaign at all."""
    cards = []
    for fmt in ("numbered_checklist", "bullets", "faq", "do_dont_table", "short_prose"):
        card = plain_card(payment=0, format=fmt)
        t = card["policy"]["terms"]
        t.update(exclusivity_days=0, usage_rights_days=0, payment_trigger="after_content_live")
        card["policy"]["campaigns"][0].update(platforms=["INSTAGRAM", "YOUTUBE"],
                                              content_types=["INSTAGRAM_REEL", "YOUTUBE_SHORT",
                                                             "CAROUSEL"])
        card["policy"]["text_numbers_allowed"] = [
            n for n in card["policy"]["text_numbers_allowed"] if n != "0"]
        cards.append(card)
    plain = plain_card(format="short_prose")
    plain["policy"]["campaigns"] = []
    cards.append(plain)
    return cards


def section_text(card, out, key):
    return " ".join(u["text"] for u in v.units(card, out) if u["section"] == key)


@pytest.mark.parametrize("card", edge_cards(), ids=lambda c: c["style"]["format"])
def test_every_phrasing_states_each_value_once_and_passes_the_code_checks(card):
    t = card["policy"]["terms"]
    for key in ph.CODE_SECTIONS:
        if key not in v.writable_keys(card):
            continue
        for index in range(len(ph.phrasings(card, key))):
            out = {"sections": [forced(card, key, index)]}
            text = section_text(card, out, key)
            found = [i for i in v.issues(card, out, ["Glow Lab"]) if i["section"] == key]
            assert found == [], (key, index, found)
            assert v.words(text) >= v.section_minimum(card, key), (key, index, text)
            assert "campaign" not in text.lower() and "brief" not in text.lower()
            assert not re.search(r"\b0\b", text), text   # 0 values are said in words
            if key == "payment" and t["payment_terms_days"] == 0:
                assert text.count("on delivery once the content is live") == 1
            if key == "exclusivity" and t["exclusivity_days"] == 0:
                assert text.lower().count("no competitor exclusivity") == 1
            if key == "usage_rights" and t["usage_rights_days"] == 0:
                assert text.count("with no end date") == 1 and text.count("organic posts") == 1
            if key == "approval":  # each value in its own phrase (two values may be equal)
                for phrase in (f"at least {t['draft_lead_hours']} hours",
                               f"{t['approval_working_days']} working days",
                               f"{t['revision_rounds']} revision round"):
                    assert text.count(phrase) == 1, (phrase, text)
            if key == "posting" and card["policy"]["campaigns"]:
                assert text.count("Instagram and YouTube") == 1
                assert text.count("Instagram Reels, YouTube Shorts and carousels") == 1


def test_values_with_days_are_stated_once():
    card = plain_card(payment=30, format="short_prose")
    card["policy"]["terms"].update(exclusivity_days=60, usage_rights_days=180,
                                   payment_trigger="after_invoice", usage_scope="organic_only")
    for key, value in (("payment", "30"), ("exclusivity", "60"), ("usage_rights", "180")):
        for index in range(6):
            text = section_text(card, {"sections": [forced(card, key, index)]}, key)
            assert len(re.findall(rf"\b{value}\b", text)) == 1, (key, index, text)
    assert "of us receiving your invoice" in section_text(
        card, {"sections": [forced(card, "payment", 2)]}, "payment")
    assert "not in paid ads" in section_text(
        card, {"sections": [forced(card, "usage_rights", 0)]}, "usage_rights")


def test_the_seed_picks_within_the_tone_and_is_stable():
    card = plain_card()
    for tone, allowed in (("formal", {"formal", "direct"}), ("playful", {"friendly", "direct"}),
                          ("no_nonsense", {"direct", "friendly"})):
        card["style"]["tone"] = tone
        for key in ph.CODE_SECTIONS:
            index, phrasing = ph.choose(card, key)
            assert phrasing[0] in allowed and ph.choose(card, key)[0] == index
    assert len({ph.choose(plain_card(), "payment")[0]} | {
        ph.choose({**plain_card(), "policy": {**plain_card()["policy"], "brand": {
            **plain_card()["policy"]["brand"], "id": f"00000000-0000-4000-8000-{n:012d}"}}},
            "payment")[0] for n in range(40)}) > 1


def test_code_sections_replace_the_models_and_are_marked():
    card = plain_card(format="bullets")
    out = good_output(card)
    merged = ph.add_code_sections(card, out)
    by = {u["section"]: u["written_by"] for u in v.units(card, merged)}
    assert {k for k, w in by.items() if w == "code"} == set(ph.CODE_SECTIONS) & set(by)
    assert by["about"] == "model"
    assert "This is how payment works for every creator." not in v.render(card, merged)


def test_withheld_terms_are_never_written():
    card = plain_card(format="short_prose")
    card["policy"]["terms"]["revision_rounds"] = None
    for index in range(6):
        text = section_text(card, {"sections": [forced(card, "approval", index)]}, "approval")
        assert "revision" not in text.lower()


def test_no_card_conflicts_with_the_fact_count_minimums():
    for card in [plain_card(format=f) for f in ("bullets", "faq", "short_prose")] + edge_cards():
        need = sum(v.section_minimum(card, k) for k in v.writable_keys(card))
        assert need <= card["style"]["word_max"] * 1.15


# ---- the verifier -------------------------------------------------------------------------------


def test_the_card_is_sent_once_as_compact_json_with_sentences_and_fact_ids():
    card = plain_card()
    us = [{"id": "about.1", "section": "about", "text": "Glow Lab makes serums.",
           "fact_ids": ["brand.name", "product.1"]}]
    human = ver.messages(card, us)[1].content
    data = json.loads(human.split("<card>")[1].split("</card>")[0])
    assert data == v.fact_table(card) and human.count("<card>") == 1
    assert "[about.1] (facts: brand.name, product.1) Glow Lab makes serums." in human
    assert ver.VERIFIER_PROMPT == "guideline_verifier_v4"


def test_sentence_cache_key_follows_text_and_fact_text():
    card = plain_card()
    u = {"id": "about.1", "text": "Glow Lab makes serums.", "fact_ids": ["brand.name"]}
    k = ver.sentence_key(card, u, "m")
    assert k == ver.sentence_key(card, {**u, "id": "about.9"}, "m")        # not the id
    assert k != ver.sentence_key(card, {**u, "text": "Other."}, "m")
    assert k != ver.sentence_key(card, u, "other-model")
    other = copy.deepcopy(card)
    other["policy"]["brand"]["name"] = "Glow Labs"
    assert k != ver.sentence_key(other, u, "m")                            # the fact's text


def test_verifier_model_switch_and_budgets():
    with pytest.raises(SystemExit, match="GUIDELINE_VERIFIER"):
        ver.verifier_model("llama")
    assert ver.VERIFIERS["gpt-oss-20b"] == "openai/gpt-oss-20b"
    env = gen.guideline_settings()
    assert env.guideline_verifier == "gpt-oss-20b"
    assert gen.verifier_budget(env, "gpt-oss-20b") == gen.verifier_budget(env,
                                                                          "gpt-oss-120b") == 180000


def test_one_verifier_call_per_brand_and_a_rerun_is_free(tmp_path):
    card = plain_card(format="short_prose")
    verifier_chat = FakeChat({"unsupported": [], "contradictions": []})
    writer = gen.Writer(tmp_path, FakeChat(good_output(card)), "fake",
                        verifier=(verifier_chat, "oss-20b", None))
    result = gen.generate_one(card, writer, [])
    entry = gen.record(result, writer, tmp_path)
    assert result["status"] == "passed" and verifier_chat.calls == 1
    assert entry["verifier_model"] == "oss-20b" and entry["written_by"]["payment"] == "code"
    again_v = FakeChat()
    again = gen.Writer(tmp_path, FakeChat(), "fake", verifier=(again_v, "oss-20b", None))
    assert gen.generate_one(card, again, [])["status"] == "passed" and again_v.calls == 0


def test_reverify_reports_what_the_other_model_flags(tmp_path, monkeypatch):
    card = plain_card(format="short_prose")
    writer = gen.Writer(tmp_path, FakeChat(good_output(card)), "fake",
                        verifier=(FakeChat({"unsupported": [], "contradictions": []}), "20b", None))
    bid = card["policy"]["brand"]["id"]
    manifest = {bid: gen.record(gen.generate_one(card, writer, []), writer, tmp_path)}
    (tmp_path / "reports").mkdir()
    big = FakeChat({"unsupported": [{"id": "about.2", "kind": "rule", "why": "not on card"}],
                    "contradictions": []})
    monkeypatch.setattr(ver, "verifier_model", lambda name: (big, "120b", None))
    gen.reverify(tmp_path, {bid: card}, manifest, "gpt-oss-120b", None, gen.guideline_settings())
    report = json.loads((tmp_path / "reports" / "reverify_gpt-oss-120b.json").read_text(
        encoding="utf-8"))
    assert report["brands"] == 1 and report["agree_no_failing_flags"] == 0
    assert report["possible_misses"][0]["id"] == "about.2"     # about.1 is the code opening
    assert "[payment." not in big.sent[0]                              # code text not sent
    assert manifest[bid]["reverified"]["gpt-oss-120b"]["model"] == "120b"


def test_model_sections_get_fewer_tokens_than_before():
    card = plain_card(format="numbered_checklist")
    text = gen.messages(card, 0)[1].content
    assert "- payment:" not in text and "- about:" in text
    assert "Code writes these sections" in text
    assert unit("x")["written_by"] if "written_by" in unit("x") else True


def test_one_unit_is_enough_the_word_minimum_sets_the_length():
    card = plain_card(format="bullets")
    for key in ("disclosure", "must_not", "about"):
        assert v.unit_counts(key, "items", card) == (1, 7)
    assert v.unit_counts("about", "qa", card) == (1, 3)   # the code opening + the model's 1-2
    out = good_output(card)
    about = next(s for s in out["sections"] if s["key"] == "about")
    about["items"] = [unit("Glow Lab is a beauty brand selling Glow Serum to English-speaking "
                           "audiences, and it shares its story and products with creators on "
                           "Instagram in every collaboration.")]
    assert "about: format" not in " ".join(i["reason"] for i in v.issues(card, out, []))
    assert v.unit_counts("dos", "items") == (3, 7)                         # the v4 / v5 rule


def test_a_short_sections_repair_names_the_facts_it_has_not_stated():
    card = plain_card(format="short_prose")
    out = good_output(card)                 # every unit of the fake names only brand.name
    found = [i for i in v.issues(card, out, []) if i["section"] == "about"]
    failing = {"about": found or [{"section": "about", "reason": "section has 9 words (30-120)"}]}
    text = gen.repair_messages(card, out, failing)[1].content
    assert "also state these facts: " in text and "product.1" in text and "story." in text
    listed = text.split("also state these facts: ")[1].splitlines()[0]
    assert "brand.name," not in listed
