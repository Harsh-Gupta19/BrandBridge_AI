"""AI sample guidelines (scripts/guidelines_ai/validate.py): rendering the structured output in
each card format, unit ids, and the code checks, with a synthetic card and no network. The shared
helpers (find_card, good_output, FakeChat) are also used by test_guideline_v3.py."""

from __future__ import annotations

import copy

from langchain_core.messages import AIMessage

from scripts.guidelines_ai import cards as gc
from scripts.guidelines_ai import validate as v

POLICY = gc.load_policy()
FILL = ["We want every creator to feel confident about this partnership with us.",
        "Please keep this part handy while you plan, shoot and edit your content."]
MUST_NOT = ["Creators must not edit skin in before-and-after content.",
            "Do not say the serum cures anything or treats any condition.",
            "Do not use beauty filters on the result or hide the texture.",
            "Never compare the serum with another product by name."]


def find_card(**want) -> dict:
    """The first synthetic brand whose card has the wanted noise / format; its word range is
    widened so the fake outputs below fit it."""
    for i in range(3000):
        payment = want.get("payment", 30)
        b = {"id": f"00000000-0000-4000-8000-{i:012d}", "name": "Glow Lab", "vertical": "beauty",
             "default_payment_terms_days": payment, "languages": want.get("languages", ["en"]),
             "products": [{"id": "p", "name": "Glow Serum", "price_inr": 499,
                           "category": "skincare"}],
             "campaigns": [{"id": "c", "status": "PUBLISHED", "published_at": "2026-10-01",
                            "created_at": None, "budget_inr": 150000, "starts_on": "2026-12-05",
                            "ends_on": "2026-12-20", "platforms": ["INSTAGRAM"],
                            "content_types": ["REEL"], "deliverables": [], "languages": ["en"],
                            "min_followers": 10000, "max_rate_inr": 25000}]}
        card = gc.build_card(b, POLICY)
        noise = card["style"]["noise"]
        if all(noise.get(k) == val for k, val in want.get("noise", {}).items()) and \
                card["style"]["format"] == want.get("format", card["style"]["format"]):
            card["style"]["word_min"], card["style"]["word_max"] = 200, 450
            return card
    raise AssertionError(f"no card with {want}")


def plain_card(**want) -> dict:
    noise = {"omitted_section": None, "devanagari_summary": False, "hinglish_line": False,
             "off_topic_paragraph": False, **want.pop("noise", {})}
    return find_card(noise=noise, **want)


def payment_sentence(t: dict) -> str:
    days = t["payment_terms_days"]
    if days == 0:
        return "You are paid on delivery once the content is live."
    return {"after_content_live": f"You are paid within {days} days once the content is live.",
            "after_invoice": f"You are paid within {days} days of us receiving your invoice.",
            "after_approval": f"You are paid within {days} days after we approve the content.",
            }[t["payment_trigger"]]


def section_sentences(key: str, card: dict) -> list[str]:
    t = card["policy"]["terms"]
    if key == "must_not":
        return list(MUST_NOT)
    if key == "approval":
        return [f"Submit your draft at least {t['draft_lead_hours']} hours before posting.",
                f"We review it within {t['approval_working_days']} working days.",
                "Your draft gets a careful read from our side before it goes out."]
    if key == "payment" and t.get("payment_trigger"):
        return [payment_sentence(t), "This is how payment works for every creator.",
                "Questions about money can go to the contact address below."]
    return list(SECTION_TEXT.get(key, [f"Notes on {key.replace('_', ' ')} start here today.",
                                       f"Second remark about {key.replace('_', ' ')} for readers.",
                                       f"Closing word on {key.replace('_', ' ')} from our side."]))


# distinct text per section, so no sentence repeats another section's (validate's
# cross-section check would drop it)
SECTION_TEXT = {
    "about": ["Glow Lab makes skincare that people reach for every single morning.",
              "Our serum began as one small idea in a shared studio.",
              "Shoppers across the country pick it for its light, quick texture."],
    "dos": ["Film in soft daylight so the real skin tone shows clearly.",
            "Name the shade you use in the caption under each clip.",
            "Talk about your own routine and how the serum fits in it."],
    "disclosure": ["Put the disclosure tag in the first line of every caption.",
                   "Keep the paid partnership label switched on for each upload.",
                   "Viewers should see the disclosure before they tap read more."],
    "exclusivity": ["Competitor brands stay out of your feed for the agreed period.",
                    "Ask us first if a similar skincare label approaches you.",
                    "That keeps both audiences clear about who you are working with."],
    "posting": ["Publish when your followers are most active during the week.",
                "Stories and reels both work well for this kind of product.",
                "Pin the reel to your grid if it suits your page."],
    "usage_rights": ["We may reshare your clip on our own brand page.",
                     "Credit stays with you whenever the clip appears again.",
                     "Edits beyond trimming happen only with your consent, never quietly."],
    "brand_voice": ["Our voice sounds warm, curious and plain spoken in every single caption.",
                    "Short sentences beat long lists of skincare jargon.",
                    "Humour is welcome when it feels natural to you and your regular viewers."],
    "visual_style": ["Bright, clean frames with plenty of natural colour suit us.",
                     "Keep props simple: a towel, a mirror, a glass of water.",
                     "Close-ups of the dropper help people see the texture up close."],
    "music_audio": ["Choose calm background tracks with no explicit lyrics.",
                    "Voiceovers in your own words land better than scripts.",
                    "Keep music low enough that speech stays easy to follow on phones."],
    "sustainability_claims": ["Mention recycling only where the pack label shows it.",
                              "Refill news will come from us before you share it.",
                              "Avoid green buzzwords that the packaging does not print anywhere."],
    "regional_language_content": ["Captions in your regional language are welcome here.",
                                  "Subtitles help viewers who switch between two languages.",
                                  "Mix languages naturally, the way you usually speak with friends and family at home."],
    "festive_campaigns": ["Festive posts can show the serum as a thoughtful gift.",
                          "Keep decorations light so the product stays visible.",
                          "Wish your audience in the style of your own channel and season."],
    "complaint_handling": ["Pass any viewer complaint to us rather than replying to it alone "
                           "online.",
                           "Stay polite in comments even when feedback feels harsh.",
                           "Screenshots of the complaint help our support desk respond."],
    "giveaway_rules": ["Giveaways need our written okay before they go live.",
                       "Winners are picked fairly and announced on your page.",
                       "State clearly who can enter and when entries close each time."],
}


FACT = ["brand.name"]  # a fact id every synthetic card has


def unit(text: str, fact_ids: list[str] | None = None) -> dict:
    return {"text": text, "fact_ids": FACT if fact_ids is None else fact_ids}


def section_out(key: str, card: dict, sentences: list[str] | None = None) -> dict:
    texts = sentences or section_sentences(key, card)
    want = v.shape(card, key)
    if want == "qa":
        return {"key": key, "qa": [{"q": "What should I know here?", "a": " ".join(texts),
                                    "fact_ids": FACT}]}
    return {"key": key, want: [unit(t) for t in texts]}


def good_output(card: dict, **override) -> dict:
    noise = card["style"]["noise"]
    out = {"sections": [section_out(k, card) for k in v.writable_keys(card)],
           "off_topic": ([unit("We started as a small kitchen experiment in one city.",
                               ["story.1"]),
                          unit("Today the team still loves trying new ideas with creators.",
                               ["story.1"])]
                         if noise["off_topic_paragraph"] else []),
           "devanagari_summary": ([unit(x, ["do.1"]) for x in
                                   ("पोस्ट से पहले ड्राफ्ट भेजें।", "फ़िल्टर न लगाएं।",
                                    "खुलासा ज़रूरी है।")] if noise["devanagari_summary"] else [])}
    out.update(override)
    return out


def with_unit(out: dict, key: str, text: str, card: dict) -> dict:
    """``out`` with one more unit in section ``key``."""
    out = copy.deepcopy(out)
    sec = next(s for s in out["sections"] if s["key"] == key)
    want = v.shape(card, key)
    if want == "qa":
        sec["qa"][0]["a"] += f" {text}"
    else:
        sec[want].append(unit(text))
    return out


class FakeChat:
    """Structured outputs in order; records the human message of every call."""

    def __init__(self, *outputs):
        self.outputs, self.calls, self.sent = list(outputs), 0, []

    def with_structured_output(self, schema, *, method, include_raw):
        fake = self

        class Runnable:
            def invoke(self, messages):
                fake.calls += 1
                fake.sent.append(messages[-1].content)
                parsed = schema.model_validate(fake.outputs.pop(0))
                raw = AIMessage(content=parsed.model_dump_json(),
                                response_metadata={"finish_reason": "stop"},
                                usage_metadata={"input_tokens": 900, "output_tokens": 700,
                                                "total_tokens": 1600})
                return {"raw": raw, "parsed": parsed, "parsing_error": None}

        return Runnable()


def reasons(card, out, names=("Glow Lab", "Other Brand Co")) -> str:
    return " | ".join(f"{i.get('id', i['section'])}: {i['reason']}"
                      for i in v.issues(card, out, list(names)))


# ---- rendering -----------------------------------------------------------------------------------


def test_render_order_label_line_contact_and_lf():
    card = plain_card()
    md = v.render(card, good_output(card))
    lines = md.split("\n")
    assert lines[0] == ("Sample guideline written by BrandBridge AI from platform data. "
                        "Not issued by Glow Lab.")
    assert lines[2] == "# Glow Lab - sample guideline (AI-written)"
    headings = [ln[3:] for ln in lines if ln.startswith("## ")]
    assert headings[0] == card["style"]["sections"][0]["heading"]
    assert headings[-1] == v.heading_for("contact", card)
    assert v.CONTACT_LINE.format(address=card["policy"]["terms"]["contact"]) in md
    assert "\r" not in md and md.endswith("\n")


def test_each_format_is_rendered_by_code():
    expect = {"numbered_checklist": "\n2. ", "bullets": "\n- ", "faq": "**Q:** ",
              "do_dont_table": "| Don't |\n|---|\n| Creators must not"}
    for fmt, marker in expect.items():
        card = plain_card(format=fmt)
        assert marker in v.render(card, good_output(card)), fmt
    prose = plain_card(format="short_prose")
    body = v._bodies(v.render(prose, good_output(prose)))[v.heading_for("approval", prose)]
    assert "\n- " not in body and "|" not in body and body.count("\n\n") == 0  # 3 sentences


def test_markdown_from_the_model_is_stripped_and_ids_are_given():
    card = plain_card(format="numbered_checklist")
    out = good_output(card)
    out["sections"][0]["items"][0] = unit("1. **This part** explains how we work together "
                                          "with you.")
    us = v.units(card, out)
    assert us[0]["id"] == "about.1" and us[0]["text"].startswith("This part explains")
    assert "1. 1." not in v.render(card, out)
    faq = plain_card(format="faq")
    assert [u["id"] for u in v.units(faq, good_output(faq))][:2] == ["about.q1", "about.a1"]


def test_off_topic_faq_devanagari_and_a_model_contact_body():
    card = plain_card(noise={"off_topic_paragraph": True, "faq_section": True,
                             "devanagari_summary": True}, languages=["hi"])
    out = good_output(card)
    out["sections"].append({"key": "contact", "sentences": [unit("Include your profile link.")]})
    md = v.render(card, out)
    about = v._bodies(md)[v.heading_for("about", card)]
    assert "kitchen experiment" in about and v.FAQ_HEADING in md and v.DEVANAGARI_HEADING in md
    for pair in card["policy"]["faq"]:
        assert pair["q"] in md and pair["a"] in md
    assert "profile link" not in md


def test_chunker_splits_one_section_per_chunk():
    card = plain_card()
    stats = v.chunk_stats(v.render(card, good_output(card)),
                          "Glow Lab - sample guideline (AI-written)",
                          lambda text: int(len(text.split()) * 1.4))
    assert stats["chunks"] >= len(v.writable_keys(card)) - 2 and max(stats["words"]) <= 160


# ---- checks --------------------------------------------------------------------------------------


def test_a_good_output_passes_in_every_format():
    for fmt in ("numbered_checklist", "bullets", "faq", "do_dont_table", "short_prose"):
        card = plain_card(format=fmt)
        assert v.issues(card, good_output(card), ["Glow Lab"]) == [], fmt


def test_numbers_are_named_by_unit():
    card = plain_card(format="short_prose")
    out = with_unit(good_output(card), "about", "The budget is ₹1,50,000 from 5 December.", card)
    found = [i for i in v.issues(card, out) if "numbers not on the card" in i["reason"]]
    assert found and found[0]["id"] == "about.4" and "150000" in found[0]["reason"]


def test_rupee_formatting_and_list_numbering_are_not_claims():
    card = plain_card()
    assert v.ungrounded_numbers("Glow Serum costs ₹499.00 and needs 10,000 followers.", card) == []
    assert v.ungrounded_numbers("1. Show real skin.\n2. Name the shade.\nStep 4: post it.",
                                card) == []


def test_omitted_topic_and_paid_ads_exemption():
    card = plain_card(noise={"omitted_section": "payment"}, format="short_prose")
    out = with_unit(good_output(card), "about", "Your invoice is settled after posting.", card)
    assert "mentions the omitted topic payment" in reasons(card, out)
    ok = with_unit(good_output(card), "about", "We may reuse it in paid ads and paid partnership "
                                               "posts.", card)
    assert "omitted topic" not in reasons(card, ok)


def test_bare_prohibitions_in_items_and_prose():
    card = plain_card(format="bullets")
    out = good_output(card)
    sec = next(s for s in out["sections"] if s["key"] == "must_not")
    sec["items"][1] = unit("Edit skin in before-and-after content.")
    assert "must_not.2: bare prohibition" in reasons(card, out)
    prose = plain_card(format="short_prose")
    out = good_output(prose)
    sec = next(s for s in out["sections"] if s["key"] == "must_not")
    sec["sentences"] = [unit(x) for x in ["We keep this short.", *MUST_NOT]]
    assert "bare prohibition" not in reasons(prose, out)
    verb = prose["policy"]["rules"]["must_not"][0].split()[0].capitalize()
    sec["sentences"].append(unit(f"{verb} the results in any way at all."))
    assert "must_not.6: bare prohibition" in reasons(prose, out)


def test_payment_wording_follows_the_trigger_and_zero_days():
    card = plain_card(format="short_prose")
    card["policy"]["terms"]["payment_trigger"] = "after_invoice"
    out = good_output(card)
    assert "payment wording" not in reasons(card, out)
    card["policy"]["terms"]["payment_trigger"] = "after_approval"
    assert "payment: payment wording doesn't match its trigger (after_approval)" in \
        reasons(card, out)
    zero = plain_card(payment=0, format="short_prose")
    good = good_output(zero)
    assert "0-day" not in reasons(zero, good)
    bad = copy.deepcopy(good)
    pay = next(s for s in bad["sections"] if s["key"] == "payment")
    pay["sentences"][0] = unit("Payment is made within 0 days of your invoice.")
    text = reasons(zero, bad)
    assert "on delivery" in text and "'0 days'" in text


def test_deny_list_guaranteed_campaign_words_and_self_reference():
    card = plain_card(format="short_prose")
    for phrase in ("We pay by bank transfer.", "GST is added on top.", "Our marketing team will "
                   "call.", "We respond within a day.", "Add your profile link.",
                   "Payments run through BrandBridge.", "Stock is limited.", "It is official."):
        assert "about.4: invented or forbidden detail" in reasons(
            card, with_unit(good_output(card), "about", phrase, card)), phrase
    assert "guaranteed" in reasons(card, with_unit(good_output(card), "about",
                                                   "Results are guaranteed.", card))
    assert "guaranteed" not in reasons(card, with_unit(good_output(card), "about",
                                                       "Never promise guaranteed results.", card))
    brief = with_unit(good_output(card), "about", "Read the campaign brief first.", card)
    assert "no campaign" not in reasons(card, brief)
    card["policy"]["campaigns"] = []
    assert "about.4: says ['brief', 'campaign'] but the brand has no campaign" in \
        reasons(card, brief)
    assert "calls itself AI-generated" in reasons(card, with_unit(
        good_output(card), "about", "This sample guideline is AI-generated.", card))


def test_item_counts_are_the_format_check():
    card = plain_card(format="numbered_checklist")
    out = good_output(card)
    sec = next(s for s in out["sections"] if s["key"] == "dos")
    sec["items"] = [unit("This part explains how we work together with you and what we ask of "
                         "every creator during the partnership, from planning to posting.")]
    assert "format:" not in reasons(card, out)          # one long item is enough
    sec["items"] = [unit(f"Point {n} about the content and the way we work.") for n in "ABCDEFGH"]
    assert "dos: format: 8 items (1-7)" in reasons(card, out)


def test_total_words_are_assigned_to_sections():
    card = plain_card(format="short_prose")
    out = good_output(card)
    total = sum(v.words(u["text"]) for u in v.units(card, out))
    card["style"]["word_min"], card["style"]["word_max"] = total // 3, total // 2
    found = [i for i in v.issues(card, out) if "document has" in i["reason"]]
    assert found and all("shorten this section" in i["reason"] for i in found)


def test_other_brands_emails_devanagari_hinglish_and_a_brand_name_with_a_deny_word():
    card = plain_card(format="short_prose")
    out = with_unit(good_output(card), "about", "Ask partner@other.com or see Other Brand Co.",
                    card)
    out = with_unit(out, "dos", "फ़िल्टर न लगाएं।", card)
    out = with_unit(out, "posting", "Aap kya karna chahiye, yeh batao.", card)
    text = reasons(card, out)
    assert "URL or e-mail" in text and "other brands named" in text
    assert "dos.4: Devanagari outside" in text and "posting.4: Hinglish" in text
    card["policy"]["brand"]["name"] = "Galway Official"
    named = with_unit(good_output(card), "about", "Galway Official makes serums.", card)
    assert "invented or forbidden" not in reasons(card, named, ("Galway Official",))


def test_missing_section_and_devanagari_line_count():
    card = plain_card(noise={"devanagari_summary": True}, languages=["hi"], format="short_prose")
    out = good_output(card, devanagari_summary=[unit("फ़िल्टर न लगाएं।", ["do.1"])])
    out["sections"] = [s for s in out["sections"] if s["key"] != "dos"]
    text = reasons(card, out)
    assert "dos: section missing or empty" in text and "has 1 lines (2-5)" in text


# ---- v4: minimums and fact ids ---------------------------------------------------------------------


def test_minimums_follow_the_section_fact_count():
    card = plain_card(format="short_prose")
    assert v.section_fact_count(card, "disclosure") == 2 and v.section_minimum(card,
                                                                              "disclosure") == 12
    card["policy"]["rules"]["must_not"] = card["policy"]["rules"]["must_not"][:3]
    assert v.section_fact_count(card, "must_not") == 3 and v.section_minimum(card,
                                                                            "must_not") == 20
    assert v.section_fact_count(card, "about") >= 5 and v.section_minimum(card, "about") == 30
    assert v.section_fact_count(card, "posting") == 3      # window, platforms, content types
    card["policy"]["campaigns"] = []
    assert v.section_minimum(card, "posting") == 12          # the window only
    out = good_output(card)
    disclosure = next(s for s in out["sections"] if s["key"] == "disclosure")
    disclosure["sentences"] = [unit("Use the disclosure tag in the first line of every post.")]
    assert "disclosure: section has 11 words (12-120)" in reasons(card, out)
    disclosure["sentences"][0]["text"] += " Always."
    assert "disclosure: section has" not in reasons(card, out)


def test_total_has_only_an_upper_target():
    card = plain_card(format="short_prose")
    card["style"]["word_min"], card["style"]["word_max"] = 2000, 3000
    assert "document has" not in reasons(card, good_output(card))   # short is fine


def test_fact_table_ids_and_drops():
    card = plain_card(format="short_prose")
    table = v.fact_table(card)
    assert {"brand.name", "product.1", "do.1", "must_not.1", "terms.payment_terms_days",
            "campaign.1", "style.tone"} <= set(table)
    assert "150000" not in " ".join(table.values()) and "2026-12-05" not in " ".join(
        table.values())
    out = good_output(card)
    about = next(s for s in out["sections"] if s["key"] == "about")
    about["sentences"] += [unit("We have no fact for this.", []),
                           unit("Nor for this one.", ["terms.response_time"])]
    kept, drops = v.fact_id_drops(card, out)
    assert [(d["id"], d["type"]) for d in drops] == [("about.4", "empty"), ("about.5", "unknown")]
    assert [u["id"] for u in v.units(card, kept) if u["section"] == "about"] == [
        "about.1", "about.2", "about.3"]


def test_ids_stay_put_when_units_are_removed():
    card = plain_card(format="numbered_checklist")
    out = good_output(card)
    left = v.without_units(card, out, {"dos.2"})
    assert [u["id"] for u in v.units(card, left) if u["section"] == "dos"] == ["dos.1", "dos.3"]
    assert v.units(card, v.normalize(card, left)) == v.units(card, left)
    faq = plain_card(format="faq")
    gone = v.without_units(faq, good_output(faq), {"about.a1"})
    assert not [u for u in v.units(faq, gone) if u["section"] == "about"]


# ---- fixes after the first v4 pilot ------------------------------------------------------------------


def test_the_v4_v5_unit_counts_are_kept_for_their_records():
    assert v.unit_counts("posting", "items") == (1, 5) and v.unit_counts("dos", "items") == (3, 7)


def test_card_codes_are_plain_words_in_the_fact_list():
    assert v.plain_words("weekday_evenings") == "weekday evenings"
    assert v.plain_words("organic_and_paid_ads") == "organic posts and paid ads"
    assert v.plain_words("after_approval") == "after we approve the content"
    assert v.plain_words("INSTAGRAM_POST") == "Instagram post"
    assert v.plain_words("YOUTUBE") == "YouTube" and v.plain_words(48) == "48"
    assert v.plain_words("Paid partnership label") == "Paid partnership label"
    card = plain_card()
    table = v.fact_table(card)
    assert "_" not in table["terms.usage_scope"] and "_" not in table["terms.payment_trigger"]
    assert "Instagram" in table["campaign.1"] and "INSTAGRAM" not in table["campaign.1"]


def test_units_that_repeat_another_unit_of_the_section_are_dropped():
    card = plain_card(format="numbered_checklist")
    out = good_output(card)
    pay = next(s for s in out["sections"] if s["key"] == "payment")
    pay["items"] = [unit("Payment is paid within 30 days of us receiving your invoice."),
                    unit("Receive your payment within 30 days of us receiving your invoice."),
                    unit("Send the invoice once the content is live.")]
    kept, drops = v.fact_id_drops(card, out)
    assert [(d["id"], d["type"], d["repeats"]) for d in drops] == [
        ("payment.2", "duplicate", "payment.1")]
    assert [u["id"] for u in v.units(card, kept) if u["section"] == "payment"] == [
        "payment.1", "payment.3"]
    other = next(s for s in out["sections"] if s["key"] == "about")
    assert len(other["items"]) == 3  # the same sentence in another section is not a repeat
