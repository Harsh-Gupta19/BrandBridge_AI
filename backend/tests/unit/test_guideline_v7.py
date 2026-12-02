"""AI sample guidelines, Prompt 6: the code-written about opening, language names, each section
citing only its own facts, cross-section repeats, dropping optional sections that still fail,
and the re-check of accepted v6 documents. No network."""

from __future__ import annotations

import copy
import json

import pytest

from scripts.guidelines_ai import generate as gen
from scripts.guidelines_ai import phrasings as ph
from scripts.guidelines_ai import validate as v
from tests.unit.test_guideline_generate import (
    FakeChat,
    good_output,
    plain_card,
    reasons,
    unit,
    with_unit,
)


def section(out: dict, key: str) -> dict:
    return next(s for s in out["sections"] if s["key"] == key)


def clean_verdict():
    return {"unsupported": [], "contradictions": []}


# ---- the about opening -------------------------------------------------------------------------------


@pytest.mark.parametrize("languages", [["en"], ["en", "hi", "ta"]])
def test_every_about_opening_states_brand_category_products_and_language_names(languages):
    card = plain_card(languages=languages)
    card["policy"]["products"].append({"id": "q", "name": "Glow Mist", "price_inr": 299,
                                       "category": "skincare"})
    names = v.language_names(languages)
    for _register, _q, _framing, [(sentence, ids)] in ph._about(card):
        assert "Glow Lab" in sentence and "beauty" in sentence
        assert "Glow Serum and Glow Mist" in sentence and names in sentence
        assert not v.LANGUAGE_CODES.search(sentence)
        assert {"brand.name", "brand.vertical", "brand.languages", "product.1",
                "product.2"} <= set(ids)
    assert v.language_names(["en", "hi", "ta"]) == "English, Hindi and Tamil"


def test_an_before_a_vowel_category_and_the_seed_is_stable():
    card = plain_card()
    card["policy"]["brand"]["vertical"] = "entertainment"
    sentences = [x[3][0][0] for x in ph._about(card)]
    assert any(" an entertainment brand" in s for s in sentences)
    assert not any(" a entertainment" in s for s in sentences)
    assert ph.about_opening(card) == ph.about_opening(copy.deepcopy(card))


@pytest.mark.parametrize("fmt", ["short_prose", "numbered_checklist", "faq"])
def test_the_opening_comes_first_and_survives_a_repair(fmt):
    card = plain_card(format=fmt)
    out = ph.add_code_sections(card, good_output(card))
    about = [u for u in v.units(card, out) if u["section"] == "about"]
    assert about[0]["written_by"] == "code" and about[0]["id"] in ("about.1", "about.q1")
    assert all(u["written_by"] == "model" for u in about[2 if fmt == "faq" else 1:])
    again = ph.add_code_sections(card, v.normalize(card, out))    # after a merge: one opening
    assert sum(u["written_by"] == "code" for u in v.units(card, again)
               if u["section"] == "about") == (2 if fmt == "faq" else 1)


def test_the_about_minimum_counts_the_whole_section():
    card = plain_card(format="short_prose")
    out = ph.add_code_sections(card, good_output(card))
    section(out, "about")["sentences"] = section(out, "about")["sentences"][:1]  # opening only
    text = " | ".join(i["reason"] for i in v.issues(card, out, []) if i["section"] == "about")
    n = v.words(ph.about_opening(card)[2])
    assert (f"section has {n} words" in text) == (n < 30)


# ---- language names ---------------------------------------------------------------------------------


def test_the_fact_list_and_code_text_use_language_names():
    card = plain_card(languages=["en", "hi"])
    table = v.fact_table(card)
    assert table["brand.languages"] == "English and Hindi"
    assert "languages English" in table["campaign.1"]
    assert "English and Hindi" in ph.about_opening(card)[2]


def test_language_codes_in_a_model_sentence_fail():
    card = plain_card(format="short_prose")
    for text in ("Our content uses en, hi, or languages.", "We post in languages en and hi."):
        assert "language codes instead of names" in reasons(
            card, with_unit(good_output(card), "about", text, card)), text
    assert "language codes" not in reasons(
        card, with_unit(good_output(card), "about", "We post in English and Hindi.", card))


# ---- each section cites only its own facts --------------------------------------------------------


def test_citing_another_sections_facts_fails():
    card = plain_card(format="short_prose")
    out = good_output(card)
    section(out, "dos")["sentences"].append(unit("Submit the draft two days early.",
                                                 ["terms.draft_lead_hours"]))
    section(out, "brand_voice" if "brand_voice" in v.writable_keys(card) else "about")[
        "sentences"].append(unit("Never use filters on the result.", ["must_not.1"]))
    text = reasons(card, out)
    assert "dos.4: cites facts outside its section: ['terms.draft_lead_hours']" in text
    assert "cites facts outside its section: ['must_not.1']" in text
    assert v.outside_facts("about", ["brand.name", "product.1", "story.2", "style.tone"]) == []
    assert v.outside_facts("visual_style", ["do.1", "campaign.1"]) == ["do.1"]


def test_the_repair_lists_only_the_sections_own_unused_facts():
    card = plain_card(format="short_prose")
    out = good_output(card)
    failing = {"dos": [{"section": "dos", "reason": "section has 9 words (20-120)"}]}
    text = gen.repair_messages(card, out, failing)[1].content
    listed = text.split("also state these facts: ")[1].splitlines()[0]
    assert "do.1" in listed and "terms." not in listed and "must_not." not in listed
    assert "brand.name" not in listed


def test_a_sentence_repeating_another_sections_rule_is_dropped_from_the_copy():
    card = plain_card(format="short_prose")
    out = good_output(card)
    rule = section(out, "must_not")["sentences"][0]["text"]
    key = "brand_voice" if "brand_voice" in v.writable_keys(card) else "about"
    section(out, key)["sentences"].insert(0, unit(rule + " Ever."))
    _kept, drops = v.fact_id_drops(card, out)
    repeat = [d for d in drops if d["type"] == "cross_section_repeat"]
    assert repeat and repeat[0]["section"] == key and repeat[0]["repeats"] == "must_not.1"
    assert not [d for d in drops if d["section"] == "must_not"]      # the owner keeps it


def test_short_or_different_sentences_are_not_repeats():
    card = plain_card(format="short_prose")
    _kept, drops = v.fact_id_drops(card, good_output(card))
    assert not [d for d in drops if d["type"] == "cross_section_repeat"]


# ---- optional sections that still fail are dropped ----------------------------------------------------


def optional_card():
    card = plain_card(format="short_prose")
    card["style"]["optional_sections"] = ["brand_voice"]
    return card


def test_an_optional_section_that_still_fails_is_dropped_and_the_brand_accepted(tmp_path):
    card = optional_card()
    out = good_output(card)
    section(out, "brand_voice")["sentences"] = [unit("Warm.")]          # too short
    writer_chat = FakeChat(out, {"sections": [copy.deepcopy(section(out, "brand_voice"))]})
    writer = gen.Writer(tmp_path, writer_chat, "fake",
                        verifier=(FakeChat(clean_verdict()), "v", None))
    result = gen.generate_one(card, writer, [])
    assert result["status"] == "passed_optional_dropped"
    assert result["dropped_sections"] == ["brand_voice"] and writer_chat.calls == 2
    assert "Our brand voice" not in result["markdown"]
    entry = gen.record(result, writer, tmp_path)
    assert entry["dropped_sections"] == ["brand_voice"] and gen.finished(entry)


def test_a_required_section_that_still_fails_rejects_the_brand(tmp_path):
    card = optional_card()
    out = good_output(card)
    section(out, "dos")["sentences"] = [unit("Film it.")]
    writer_chat = FakeChat(out, {"sections": [copy.deepcopy(section(out, "dos"))]})
    writer = gen.Writer(tmp_path, writer_chat, "fake",
                        verifier=(FakeChat(clean_verdict()), "v", None))
    assert gen.generate_one(card, writer, [])["status"] == "rejected"


def test_over_the_total_target_drops_the_largest_optional_section():
    card = optional_card()
    card["style"]["optional_sections"] = ["brand_voice", "visual_style"]
    out = good_output(card)
    section(out, "visual_style")["sentences"] += [unit(f"Extra visual note number {n} about "
                                                       f"light, frames and colour choices.")
                                                  for n in "abcdefgh"]
    total = sum(v.words(u["text"]) for u in v.units(card, out))
    card["style"]["word_max"] = int((total - 60) / 1.15)
    view, kept, dropped, left = v.drop_failing_optional(card, out, [])
    assert dropped == ["visual_style"] and not left
    assert view["style"]["optional_sections"] == ["brand_voice"]


# ---- accepted v6 documents ---------------------------------------------------------------------------


def test_out_from_units_rebuilds_the_document():
    for fmt in ("short_prose", "faq", "bullets"):
        card = plain_card(format=fmt)
        out = ph.add_code_sections(card, good_output(card))
        rebuilt = gen.out_from_units(card, v.units(card, out))
        assert v.render(card, rebuilt) == v.render(card, out), fmt


def test_recheck_keeps_v6_documents_that_pass_and_leaves_the_others(tmp_path):
    good_card, bad_card = plain_card(format="short_prose"), plain_card(format="bullets")
    bad_card["policy"]["brand"]["id"] = "11111111-0000-4000-8000-000000000000"
    manifest = {}
    for card, extra in ((good_card, None), (bad_card, "Our content uses en, hi, or languages.")):
        out = ph.add_code_sections(card, good_output(card))
        if extra:
            out = with_unit(out, "dos", extra, card)
        b = card["policy"]["brand"]["id"]
        (tmp_path / "docs").mkdir(exist_ok=True)
        (tmp_path / "docs" / f"{b}.md").write_text(v.render(card, out), encoding="utf-8")
        manifest[b] = {"brand_id": b, "status": "passed", "pipeline": gen.V6_PIPELINE,
                       "file": f"docs/{b}.md", "final_units": v.units(card, out)}
    (tmp_path / "reports").mkdir()
    cards = {c["policy"]["brand"]["id"]: c for c in (good_card, bad_card)}
    gen.recheck_v6(tmp_path, cards, manifest, [])
    good_id, bad_id = good_card["policy"]["brand"]["id"], bad_card["policy"]["brand"]["id"]
    assert manifest[good_id]["pipeline"] == gen.PIPELINE and gen.finished(manifest[good_id])
    assert manifest[good_id]["kept_from"] == gen.V6_PIPELINE
    assert manifest[bad_id]["pipeline"] == gen.V6_PIPELINE and not gen.finished(manifest[bad_id])
    report = json.loads((tmp_path / "reports" / "recheck_v6.json").read_text(encoding="utf-8"))
    assert report["kept"] == 1 and "language codes" in " ".join(report["rows"][-1]["reasons"])
    assert (tmp_path / "archive_v6_pilot" / "docs" / f"{bad_id}.md").exists()
