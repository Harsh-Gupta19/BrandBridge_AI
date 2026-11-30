"""Render and check an AI-written sample guideline (Prompts 2-3). Pure functions; no I/O.

The writer returns structured JSON (generate.GuidelineOutput): per section a list of sentences,
of items, or question-answer pairs; never Markdown. ``units(card, out)`` gives every unit an id
("payment.2"; "about.q1" and "about.a1" in the FAQ format; "off_topic.1"; "devanagari.3").

``render(card, out)`` builds the Markdown: label line, title, optional "Last updated", the card's
sections in the card's order under the card's headings, rendered in the card's format (numbered
checklist, bullets, a one-column table for do_dont_table's do and don't sections, Q/A pairs,
short paragraphs), optional sections after "about", the off-topic paragraph under "about", the
FAQ built from the card, "मुख्य नियम", and the code-written contact line last.

``issues(card, out, brand_names)`` returns what fails, each with its section and, for a
sentence-level problem, the unit id and text (empty = passes): numbers outside
``text_numbers_allowed``; missing sections; item counts per section (the format check); section
and total lengths; the omitted topic; bare prohibitions; lost qualifiers; payment wording per
``payment_trigger``; the deny-list of invented details; "guaranteed" outside a negative sentence;
"campaign" / "brief" when the brand has none; self-reference; Hinglish and Devanagari limits;
person names, other URLs or e-mails, other brands' names.

``chunk_stats(markdown, title, count_tokens)`` runs the real chunker on the text.
"""

from __future__ import annotations

import re
from typing import Any

LABEL = "Sample guideline written by BrandBridge AI from platform data. Not issued by {brand}."
TITLE = "# {brand} - sample guideline (AI-written)"
DEVANAGARI_HEADING = "मुख्य नियम"
OPTIONAL_HEADINGS = {
    "brand_voice": "Our brand voice", "visual_style": "Visual style",
    "music_audio": "Music and audio", "sustainability_claims": "Sustainability claims",
    "regional_language_content": "Regional language content",
    "festive_campaigns": "Festive campaigns", "complaint_handling": "Handling complaints",
    "giveaway_rules": "Giveaways and contests",
}
FAQ_HEADING = "Frequently asked questions"
# Prompt 3: section minimum relaxed to 30 words (maximum 120, +10%); the model-written total
# within the card's word range +-15%.
SECTION_WORDS = (30, 120)
DEVANAGARI_LINES = (2, 5)   # Prompt 7: the Hindi summary needs 2 lines (was 3)
TOLERANCE = 0.10
TOTAL_TOLERANCE = 0.15
# Prompt 4 (v4): sections with only a few card facts need 20 words, the others 30; the total is
# checked against the card's upper target only (word_max +15%), so a delete can shorten a
# document as long as every section keeps its minimum (no card's minimums exceed its upper
# target: checked on the 268 cards, 27 Nov; the tightest needs 70% of it).
THIN_SECTIONS = frozenset({"payment", "usage_rights", "exclusivity", "posting", "approval"})
THIN_MINIMUM = 20
# Prompt 5: the minimum follows the number of card facts a section states: 1-2 facts 12 words,
# 3-4 facts 20, 5 or more 30 (thin sections are written by code from the card; see
# phrasings.py). The upper target stays word_max +15%.
FACT_MINIMUMS = ((2, 12), (4, 20))
MANY_FACTS_MINIMUM = 30
SECTION_FACT_IDS = {  # the fact ids a section is written from
    "about": ["brand.", "product.", "story."],
    "dos": ["do.", "check."],
    "must_not": ["must_not."],
    "disclosure": ["terms.disclosure_"],
    "approval": ["terms.draft_lead_hours", "terms.approval_working_days",
                 "terms.revision_rounds"],
    "usage_rights": ["terms.usage_"],
    "payment": ["terms.payment_"],
    "exclusivity": ["terms.exclusivity_days"],
    "posting": ["terms.posting_window", "campaign."],
    "off_topic": ["story."],
    "devanagari": ["do.", "check.", "must_not.", "terms."],
}
OPTIONAL_FACT_IDS = ["brand.", "product.", "style.tone", "campaign."]
# Prompt 6: the fact ids a model sentence of each section may cite (brand.name everywhere); a
# sentence citing anything else fails, including the facts of the code-written sections (terms.*)
# and another section's rules, which made optional sections copy the rules.
ALLOWED_FACT_IDS = {
    "about": ["brand.", "product.", "story.", "style.tone"],
    "dos": ["do.", "check.", "style.tone"],
    "must_not": ["must_not.", "style.tone"],
    "disclosure": ["terms.disclosure_", "style.tone"],
    "off_topic": ["story."],
    "devanagari": ["do.", "check.", "must_not.", "terms.disclosure_"],
}
CROSS_SECTION_OVERLAP = 0.6   # a sentence sharing this much of the shorter one's words: a repeat
RULE_OWNERS = frozenset({"dos", "must_not", "disclosure"})


# Prompt 7: an optional section's own facts, from the card. It is planned only with at least
# OPTIONAL_MIN_FACTS of them; otherwise the model is never asked for it. Non-rule facts where
# they exist (a rule belongs to dos / must_not, and a copy of it is dropped as a repeat).
OPTIONAL_MIN_FACTS = 2
OPTIONAL_KEYWORDS = {"sustainability_claims": r"sustainab|eco|green|recycl|environment|plastic",
                     "complaint_handling": r"complain|negative|comment|feedback|criticis",
                     "giveaway_rules": r"giveaway|contest|prize|winner|free gift"}
MOVING_CONTENT = r"VIDEO|REEL|SHORT|LIVE"


def optional_facts(card: dict[str, Any], key: str) -> list[str]:
    """The fact ids that belong to an optional section."""
    table = fact_table(card)
    p = card["policy"]
    campaigns = list(enumerate(p["campaigns"], 1))
    if key == "brand_voice":
        return ["style.tone", *(k for k in table if k.startswith("story."))]
    if key == "visual_style":
        return [*(k for k in table if k.startswith("product.")),
                *(f"campaign.{n}" for n, c in campaigns if c.get("content_types"))]
    if key == "music_audio":
        return [f"campaign.{n}" for n, c in campaigns
                if any(re.search(MOVING_CONTENT, x) for x in c.get("content_types") or [])]
    if key == "regional_language_content":
        return [*(["brand.languages"] if len(p["brand"].get("languages") or []) >= 2 else []),
                *(f"campaign.{n}" for n, c in campaigns if len(c.get("languages") or []) >= 2)]
    if key == "festive_campaigns":
        return [*(["terms.posting_window"] if p["terms"].get("posting_window") ==
                  "festive_season" else []), *(f"campaign.{n}" for n, _c in campaigns)]
    if key in OPTIONAL_KEYWORDS:
        return [k for k in table if k.split(".")[0] in ("do", "check", "must_not")
                and re.search(OPTIONAL_KEYWORDS[key], table[k], re.IGNORECASE)]
    return []


def planned_optional(card: dict[str, Any]) -> list[str]:
    return [k for k in card["style"]["optional_sections"]
            if len(optional_facts(card, k)) >= OPTIONAL_MIN_FACTS]


def plan_view(card: dict[str, Any]) -> dict[str, Any]:
    """The card as the pipeline plans it: only the optional sections with enough facts of their
    own (the card file is unchanged; the left-out ones are recorded)."""
    import copy

    view = copy.deepcopy(card)
    view["style"]["optional_sections"] = planned_optional(card)
    view["style"]["unplanned_optional"] = [k for k in card["style"]["optional_sections"]
                                           if k not in view["style"]["optional_sections"]]
    return view


def allowed_fact_ids(key: str, card: dict[str, Any] | None = None) -> list[str]:
    if key not in ALLOWED_FACT_IDS and card is not None:  # an optional section: its own facts
        return ["brand.name", "style.tone", *optional_facts(card, key)]
    return ["brand.name", *ALLOWED_FACT_IDS.get(key, OPTIONAL_FACT_IDS)]


def outside_facts(key: str, fact_ids: list[str], card: dict[str, Any] | None = None) -> list[str]:
    allowed = allowed_fact_ids(key, card)
    return [i for i in fact_ids if not any(i == a or i.startswith(a) for a in allowed)]


def section_fact_count(card: dict[str, Any], key: str) -> int:
    """How many card facts a section states. Posting counts its window, its platforms and its
    content types (all campaigns together), not one fact per campaign."""
    table = fact_table(card)
    if key == "posting":
        campaigns = card["policy"]["campaigns"]
        return (("terms.posting_window" in table)
                + any(c.get("platforms") for c in campaigns)
                + any(c.get("content_types") for c in campaigns))
    if key not in SECTION_FACT_IDS and key in card["style"].get("optional_sections", []):
        return len(optional_facts(card, key))
    prefixes = SECTION_FACT_IDS.get(key, OPTIONAL_FACT_IDS)
    return sum(any(k == x or k.startswith(x) for x in prefixes) for k in table)


def section_minimum(card: dict[str, Any] | str, key: str | None = None) -> int:
    """Words a section needs, from its fact count (``section_minimum(card, key)``)."""
    if isinstance(card, str):  # the v4 rule, kept for the v4 / v5 records
        return THIN_MINIMUM if card in THIN_SECTIONS else SECTION_WORDS[0]
    n = section_fact_count(card, key)
    return next((words_ for most, words_ in FACT_MINIMUMS if n <= most), MANY_FACTS_MINIMUM)
# Prompt 3 deny-list: details the pilot's model invented. "guaranteed" is allowed only inside a
# negative sentence ("Creators must not promise guaranteed weight loss").
DENY_LIST = re.compile(
    r"\bbank transfers?\b|\bgst\b|\btax(?:es)?\b|\bmarketing team\b|\brespond(?:s)? within\b|"
    r"\bresponse times?\b|\bprofile links?\b|\bbrandbridge platform\b|\bthrough brandbridge\b|"
    r"\bstocks?\b|\blaunch dates?\b|\bofficial(?:ly)?\b|\bcertified\b", re.IGNORECASE)
GUARANTEED = re.compile(r"\bguarantee(?:d|s)?\b", re.IGNORECASE)
NEGATION = re.compile(r"(?i)\b(?:not|never|no|don't|avoid)\b")
SELF_REFERENCE = re.compile(r"(?i)\bai[- ]generated\b|\bgenerated by\b|\bsample guideline\b")
NO_CAMPAIGN_WORDS = re.compile(r"(?i)\bcampaigns?\b|\bbriefs?\b")
PAYMENT_WORDING = {  # payment_trigger -> what the payment section must say
    "after_content_live": re.compile(r"(?i)(?:content|post|video|reel)s?\s+(?:is|are|goes|go)\s+"
                                     r"live"),
    "after_invoice": re.compile(r"(?i)\binvoice"),
    "after_approval": re.compile(r"(?i)\bapprov"),
}
ON_DELIVERY = re.compile(r"(?i)\bon delivery\b")
# The contact section is written by code (the pilot's model padded it with invented process).
CONTACT_LINE = "Questions about this guideline? Write to us at {address}."
SHINGLE = 5
# Topic words of an omittable section (Prompt 2, step 4). Exempt: the disclosure tag and the
# phrase "paid partnership", and words that the card's own rules contain (e.g. a tech brand's
# "competitor products" rule), so a rule the brand must state can't fail its own document.
TOPIC_WORDS = {
    "payment": r"\bpayments?\b|\bpaid\b|\binvoic\w*",
    "usage_rights": r"\busage rights?\b|\breuse\w*",
    "approval": r"\bapprov\w*|\breview\w*|\brevision\w*",
    "exclusivity": r"\bexclusiv\w*|\bcompetitor\w*",
    "posting": r"\bposting\b|\bpost on\b|\btiming\b",
}
NEGATIVE_START = re.compile(
    r"^(?:\*\*)?(?:creators?\s+(?:must|should|may)\s+not|creators?\s+(?:can(?:not|'t)|"
    r"shouldn't|mustn't)|you\s+(?:must|should|may)\s+not|you\s+(?:can(?:not|'t)|mustn't|"
    r"shouldn't)|please\s+(?:do\s+not|don't|never|avoid)|do\s+not|don't|dont|never|avoid|"
    r"no\s|we\s+do\s+not|we\s+don't|not\s)", re.IGNORECASE)
PERSON_TITLES = re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Dr|Shri|Smt)\.?\s+[A-Z][a-z]+")
# A short deny-list of common Indian and English first names (a model's typical invention).
FIRST_NAMES = {
    "Aarav", "Aditi", "Aditya", "Akash", "Amit", "Ananya", "Anjali", "Arjun", "Ayesha", "Deepak",
    "Divya", "Gaurav", "Isha", "Karan", "Kavya", "Meera", "Neha", "Nikhil", "Pooja", "Priya",
    "Rahul", "Raj", "Ravi", "Riya", "Rohan", "Sanjay", "Simran", "Sneha", "Suresh", "Tanvi",
    "Varun", "Vikram", "Vivek", "Zara", "John", "Sarah", "Michael", "Emily", "David", "Anna",
}
DENY_WORDS = re.compile(r"\bofficial(?:ly)?\b|\bapproved\s+by\b|\bcertified\b", re.IGNORECASE)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
URL = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
HINGLISH = re.compile(r"\b(hai|hain|kya|kaise|kaisa|kitna|kitni|karein|karen|karna|ka|ki|ke|ko|"
                      r"mein|liye|batao|chahiye|aap|apna|apne|zaroor|bilkul|yaar|accha|acha)\b",
                      re.IGNORECASE)
SENTENCE = re.compile(r"(?<=[.!?।])\s+")


LIST_MARKER = re.compile(r"(?m)^\s*(?:\*\*)?(?:Q?\d{1,2}|step\s+\d{1,2})[.):](?:\*\*)?\s",
                         re.IGNORECASE)
# A numbered list written inline in one paragraph: "…naturally. 4. Our tone is…"
INLINE_MARKER = re.compile(r"(?<=[.!?।:])\s+\d{1,2}[.)]\s+(?=[A-Zऀ-ॿ*])")


def _strip_known(text: str, card: dict[str, Any]) -> str:
    """Text without the brand name, product names, headings, the contact address and list
    numbering ("1. ", "2) "), whose digits are names or markers, not claims."""
    text = INLINE_MARKER.sub(" ", LIST_MARKER.sub(" ", text))
    p = card["policy"]
    for literal in sorted({p["brand"]["name"], p["terms"]["contact"],
                           *(x["name"] for x in p["products"]),
                           *(x["heading"] for x in card["style"]["sections"])},
                          key=len, reverse=True):
        text = text.replace(literal, " ")
    return text



def words(text: str) -> int:
    return len(re.findall(r"\S+", text))


def heading_for(key: str, card: dict[str, Any]) -> str:
    for section in card["style"]["sections"]:
        if section["key"] == key:
            return section["heading"]
    return OPTIONAL_HEADINGS.get(key, key.replace("_", " ").capitalize())


# ---- the structured output: shapes and units ---------------------------------------------------
#
# The writer returns, per section, a list of sentences, a list of items or question-answer pairs
# (never Markdown). Each unit gets an id "<section>.<n>" ("<section>.q<n>" / ".a<n>" for pairs,
# "off_topic.<n>", "devanagari.<n>"), so the checks, the verifier and a repair name the exact
# sentence.

SHAPE_COUNTS = {"items": (3, 7), "sentences": (2, 8), "qa": (1, 2)}
# Fix after the v4 pilot: a thin section (one or two card facts) needs only 1 unit; 3 items
# made the model repeat itself and pad with invented process.
THIN_COUNTS = {"items": (1, 5), "sentences": (1, 5), "qa": (1, 2)}
DUPLICATE_JACCARD = 0.6   # two units of a section sharing this much of their words: one goes


def unit_counts(key: str, want: str, card: dict[str, Any] | None = None) -> tuple[int, int]:
    """(fewest, most) units of a section. With the card (codesections_v2): at least 1 unit, the
    word minimum (by fact count) sets the length, since one sentence can state several facts
    (pairs: 1-2); without it, the v4 / v5 rule. With the card, an FAQ "about" allows 3 pairs:
    the code-written opening pair comes before the model's 1-2."""
    if card is None:
        return (THIN_COUNTS if key in THIN_SECTIONS else SHAPE_COUNTS)[want]
    if want == "qa":
        lo, hi = (THIN_COUNTS if key in THIN_SECTIONS else SHAPE_COUNTS)[want]
        return lo, hi + (1 if key == "about" else 0)
    return 1, SHAPE_COUNTS[want][1]


def unused_facts(card: dict[str, Any], key: str, used: set[str]) -> list[str]:
    """The fact ids on a section's own list that no unit of it names yet (not the brand name
    or tone, which every section may cite)."""
    prefixes = [x for x in allowed_fact_ids(key, card) if x not in ("brand.name", "style.tone")]
    return [k for k in fact_table(card) if any(k == x or k.startswith(x) for x in prefixes)
            and k not in used]
OFF_TOPIC, DEVANAGARI_KEY = "off_topic", "devanagari"
_MARKUP = re.compile(r"^\s*(?:#{1,6}\s+|[-*•]\s+|\d{1,2}[.)]\s+|\|\s*)|\s*\|\s*$")


def shape(card: dict[str, Any], key: str) -> str:
    """What the writer returns for a section, from the card's format."""
    fmt = card["style"]["format"]
    if fmt in ("bullets", "numbered_checklist"):
        return "items"
    if fmt == "faq":
        return "qa"
    if fmt == "do_dont_table" and key in ("dos", "must_not"):
        return "items"
    return "sentences"


def writable_keys(card: dict[str, Any]) -> list[str]:
    """The sections the model writes, in document order (contact is written by code)."""
    s = card["style"]
    keys = []
    for item in s["sections"]:
        if item["key"] == "contact":
            continue
        keys.append(item["key"])
        if item["key"] == "about":
            keys += list(s["optional_sections"])
    return keys


def _clean(text: str) -> str:
    """One unit's text without Markdown the model may still add (list markers, table bars,
    heading hashes, bold): code renders the format."""
    text = _MARKUP.sub("", str(text).strip()).replace("**", "").strip()
    return re.sub(r"\s+", " ", text)


def _entry(value: Any) -> dict[str, Any]:
    """A sentence / item as {"text", "fact_ids"} (v3 wrote plain strings: no fact ids)."""
    if isinstance(value, dict):
        return {**value, "text": value.get("text", ""),
                "fact_ids": list(value.get("fact_ids") or [])}
    return {"text": value, "fact_ids": []}


def normalize(card: dict[str, Any], out: dict[str, Any]) -> dict[str, Any]:
    """The writer's output with a stable id on every unit ("<section>.<n>", the position the
    model wrote it in), so dropping or deleting a unit never renumbers the others. Idempotent."""
    norm: dict[str, Any] = {"sections": [], "off_topic": [], "devanagari_summary": []}
    for sec in out.get("sections", []):
        key = sec.get("key")
        if not key:
            continue
        want = shape(card, key) if key in writable_keys(card) else "sentences"
        new: dict[str, Any] = {"key": key, "written_by": sec.get("written_by", "model")}
        if want == "qa":
            new["qa"] = [{**pair, "fact_ids": list(pair.get("fact_ids") or []),
                          "n": pair.get("n", n)} for n, pair in enumerate(sec.get("qa") or [], 1)]
        else:  # the other list field is accepted when the wanted one is empty
            other = "sentences" if want == "items" else "items"
            raw = [_entry(x) for x in (sec.get(want) or sec.get(other) or [])]
            new[want] = [{**x, "id": x.get("id") or f"{key}.{n}"} for n, x in enumerate(raw, 1)]
        norm["sections"].append(new)
    for field, prefix in (("off_topic", OFF_TOPIC), ("devanagari_summary", DEVANAGARI_KEY)):
        raw = [_entry(x) for x in out.get(field) or []]
        norm[field] = [{**x, "id": x.get("id") or f"{prefix}.{n}"} for n, x in enumerate(raw, 1)]
    return norm


def _section_units(card: dict[str, Any], key: str, section: dict[str, Any]) -> list[dict]:
    want = shape(card, key)
    found = []
    if want == "qa":
        for pair in section.get("qa") or []:
            q, a, n = _clean(pair.get("q", "")), _clean(pair.get("a", "")), pair["n"]
            if q and a:
                ids = list(pair.get("fact_ids") or [])
                by = pair.get("written_by", "model")
                found += [{"id": f"{key}.q{n}", "section": key, "text": q, "role": "q",
                           "fact_ids": ids, "written_by": by},
                          {"id": f"{key}.a{n}", "section": key, "text": a, "role": "a",
                           "fact_ids": ids, "written_by": by}]
        return found
    for x in section.get(want) or []:
        text = _clean(x["text"])
        if text:
            found.append({"id": x["id"], "section": key, "text": text, "role": want,
                          "fact_ids": x["fact_ids"], "written_by": x.get("written_by", "model")})
    return found


def units(card: dict[str, Any], out: dict[str, Any]) -> list[dict[str, Any]]:
    """Every model-written unit with its id and fact ids, in document order. Sections the card
    doesn't have (an omitted one, contact) are dropped; so are the off-topic paragraph and the
    Hindi summary when the card's noise doesn't ask for them."""
    out = normalize(card, out)
    by_key = {x["key"]: x for x in out["sections"]}
    result = []
    for key in writable_keys(card):
        result += _section_units(card, key, by_key.get(key, {}))
    noise = card["style"]["noise"]
    for flag, field, key, role in (("off_topic_paragraph", "off_topic", OFF_TOPIC, "sentences"),
                                   ("devanagari_summary", "devanagari_summary", DEVANAGARI_KEY,
                                    "lines")):
        if noise[flag]:
            result += [{"id": x["id"], "section": key, "text": _clean(x["text"]), "role": role,
                        "fact_ids": x["fact_ids"], "written_by": x.get("written_by", "model")}
                       for x in out[field] if _clean(x["text"])]
    return result


def without_units(card: dict[str, Any], out: dict[str, Any], ids: set[str]) -> dict[str, Any]:
    """``out`` without the units ``ids`` (a question or its answer removes the pair). The other
    units keep their ids."""
    out = normalize(card, out)
    for sec in out["sections"]:
        key = sec["key"]
        if "qa" in sec:
            sec["qa"] = [p for p in sec["qa"]
                         if f"{key}.q{p['n']}" not in ids and f"{key}.a{p['n']}" not in ids]
        for field in ("sentences", "items"):
            if field in sec:
                sec[field] = [x for x in sec[field] if x["id"] not in ids]
    for field in ("off_topic", "devanagari_summary"):
        out[field] = [x for x in out[field] if x["id"] not in ids]
    return out


# ---- fact ids (v4) ------------------------------------------------------------------------------

TERM_FACTS = ("draft_lead_hours", "approval_working_days", "revision_rounds", "usage_rights_days",
              "usage_scope", "payment_terms_days", "payment_trigger", "exclusivity_days",
              "posting_window", "disclosure_tag", "disclosure_rule")


def language_names(codes: list[str]) -> str:
    """["en", "hi"] -> "English and Hindi" (cards keep the codes)."""
    from scripts.guidelines_ai.cards import LANGUAGE_NAMES

    names = [LANGUAGE_NAMES.get(c, c) for c in codes]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}" if \
        names else ""


def fact_table(card: dict[str, Any]) -> dict[str, str]:
    """Every card fact a sentence may state, by id: the writer cites them in ``fact_ids`` and
    the verifier checks each sentence against the facts it names. No budgets, rates or dates."""
    p = card["policy"]
    b = p["brand"]
    table = {"brand.name": b["name"], "brand.vertical": b["vertical"],
             "brand.languages": language_names(b.get("languages") or [])}
    for n, x in enumerate(p["products"], 1):
        table[f"product.{n}"] = (f"{x['name']} ({x.get('category') or 'product'})"
                                 + (f", ₹{x['price_inr']}" if x.get("price_inr") else ""))
    for n, x in enumerate(p.get("brand_story") or [], 1):
        table[f"story.{n}"] = x
    for group, prefix in (("do", "do"), ("extra_checks", "check"), ("must_not", "must_not")):
        for n, x in enumerate(p["rules"][group], 1):
            table[f"{prefix}.{n}"] = x
    for key in TERM_FACTS:
        if p["terms"].get(key) is not None:
            table[f"terms.{key}"] = plain_words(p["terms"][key], key)
    for n, c in enumerate(p["campaigns"], 1):
        parts = [f"platforms {', '.join(plain_words(x) for x in c.get('platforms') or [])}",
                 "content types "
                 f"{', '.join(plain_words(x) for x in c.get('content_types') or [])}"]
        if c.get("languages"):
            parts.append(f"languages {language_names(c['languages'])}")
        if c.get("min_followers"):
            parts.append(f"at least {c['min_followers']} followers")
        table[f"campaign.{n}"] = "; ".join(parts)
    table["style.tone"] = card["style"]["tone"]
    return table


PLAIN = {"after_content_live": "after the content is live",
         "after_invoice": "after we receive your invoice",
         "after_approval": "after we approve the content",
         "organic_only": "organic posts only (no paid ads)",
         "organic_and_paid_ads": "organic posts and paid ads",
         "YOUTUBE": "YouTube", "INSTAGRAM": "Instagram", "LINKEDIN": "LinkedIn",
         "TIKTOK": "TikTok", "FACEBOOK": "Facebook", "X": "X"}


def plain_words(value: Any, key: str = "") -> str:
    """A card code as words ("weekday_evenings" -> "weekday evenings", "INSTAGRAM_POST" ->
    "Instagram post"); numbers and free text unchanged. Code checks still use the card codes."""
    text = str(value)
    if text in PLAIN:
        return PLAIN[text]
    if not re.fullmatch(r"[A-Za-z]+(?:_[A-Za-z]+)+|[A-Z]+", text):
        return text
    words_ = text.split("_")
    head = PLAIN.get(words_[0], words_[0].lower() if words_[0].isupper() else words_[0])
    return " ".join([head, *(w.lower() for w in words_[1:])])


def near_duplicates(card: dict[str, Any], out: dict[str, Any]) -> tuple[dict[str, Any], list[dict]]:
    """``out`` without the units that repeat an earlier unit of the same section (word-set
    Jaccard >= DUPLICATE_JACCARD), and the drops (type "duplicate", with the unit it repeats).
    Deterministic; runs before the checks, so a section padded by repetition shows its real
    length."""
    drops: list[dict] = []
    for section, us in by_section(units(card, out)).items():
        kept: list[tuple[dict, set[str]]] = []
        for u in us:
            if u["role"] == "q" or u.get("written_by") == "code":  # a pair: by its answer
                continue
            bag = set(re.findall(r"[\w']+", u["text"].lower()))
            twin = next((k for k, b in kept if bag and b and len(bag & b) / len(bag | b)
                         >= DUPLICATE_JACCARD), None)
            if twin is None:
                kept.append((u, bag))
            else:
                drops.append({"id": u["id"], "section": section, "text": u["text"],
                              "type": "duplicate", "fact_ids": u["fact_ids"],
                              "repeats": twin["id"]})
    out = without_units(card, out, {d["id"] for d in drops})
    repeated = cross_section_repeats(card, out)
    return without_units(card, out, {d["id"] for d in repeated}), drops + repeated


def _overlap(a: set[str], b: set[str]) -> float:
    return len(a & b) / min(len(a), len(b)) if a and b else 0.0


def cross_section_repeats(card: dict[str, Any], out: dict[str, Any]) -> list[dict]:
    """Model sentences that repeat a sentence of another section (over CROSS_SECTION_OVERLAP of
    the shorter one's words, at least 5 words each): the copy goes, the rule stays where it
    belongs (dos, must_not, disclosure and the code-written sections own their rules; between
    two other sections the later copy goes). Code-written sentences are never dropped."""
    us = [u for u in units(card, out) if u["role"] != "q"]
    bags = {u["id"]: set(re.findall(r"[\w']+", u["text"].lower())) for u in us}

    def owner(u: dict) -> bool:
        return u.get("written_by") == "code" or u["section"] in RULE_OWNERS

    drops, gone = [], set()
    for i, a in enumerate(us):
        for b in us[i + 1:]:
            if a["section"] == b["section"] or a["id"] in gone or b["id"] in gone:
                continue
            if min(len(bags[a["id"]]), len(bags[b["id"]])) < 5:
                continue
            if _overlap(bags[a["id"]], bags[b["id"]]) <= CROSS_SECTION_OVERLAP:
                continue
            # drop the copy: a non-owner before an owner; else the later one
            copy, kept = (a, b) if owner(b) and not owner(a) else (b, a)
            if copy.get("written_by") == "code":
                continue
            gone.add(copy["id"])
            drops.append({"id": copy["id"], "section": copy["section"], "text": copy["text"],
                          "type": "cross_section_repeat", "fact_ids": copy["fact_ids"],
                          "repeats": kept["id"]})
    return drops


def fact_id_drops(card: dict[str, Any], out: dict[str, Any]) -> tuple[dict[str, Any], list[dict]]:
    """``out`` without the units whose fact_ids are empty or name an id the card doesn't have,
    and the drops ({id, section, text, type: empty | unknown, fact_ids})."""
    known = set(fact_table(card))
    drops = []
    for u in units(card, out):
        if u.get("written_by") == "code":
            continue
        ids = u["fact_ids"]
        kind = "empty" if not ids else ("unknown" if any(i not in known for i in ids) else None)
        if kind:
            drops.append({"id": u["id"], "section": u["section"], "text": u["text"],
                          "type": kind, "fact_ids": ids})
    out = without_units(card, out, {d["id"] for d in drops})
    out, repeated = near_duplicates(card, out)
    return out, drops + repeated


def by_section(us: list[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    grouped: dict[str, list[dict[str, str]]] = {}
    for u in us:
        grouped.setdefault(u["section"], []).append(u)
    return grouped


# ---- rendering --------------------------------------------------------------------------------


def _render_body(card: dict[str, Any], key: str, us: list[dict[str, str]]) -> str:
    fmt, want = card["style"]["format"], shape(card, key)
    texts = [u["text"] for u in us]
    if want == "qa":
        pairs = zip(texts[0::2], texts[1::2], strict=False)
        return "\n\n".join(f"**Q:** {q}\nA: {a}" for q, a in pairs)
    if want == "items":
        if fmt == "numbered_checklist":
            return "\n".join(f"{n}. {t}" for n, t in enumerate(texts, 1))
        if fmt == "do_dont_table":
            head = "Do" if key == "dos" else "Don't"
            return "\n".join([f"| {head} |", "|---|", *(f"| {t} |" for t in texts)])
        return "\n".join(f"- {t}" for t in texts)
    # short prose: paragraphs of up to 3 sentences
    return "\n\n".join(" ".join(texts[i:i + 3]) for i in range(0, len(texts), 3))


def render(card: dict[str, Any], out: dict[str, Any]) -> str:
    """The Markdown document from the writer's structured output: label line, title, optional
    "Last updated", the card's sections in order under the card's headings ("## ", the heading
    syntax app.ai.rag.extract.extract_text splits on), optional sections after "about", the
    off-topic paragraph under "about", the FAQ (from the card), "मुख्य नियम", contact last."""
    p, s = card["policy"], card["style"]
    brand = p["brand"]["name"]
    grouped = by_section(units(card, out))
    lines = [LABEL.format(brand=brand), "", TITLE.format(brand=brand), ""]
    if s["noise"]["last_updated"]:
        lines += [f"Last updated: {s['noise']['last_updated']}", ""]

    def section(heading: str, body: str) -> None:
        lines.extend([f"## {heading}", "", body.strip(), ""])

    for key in writable_keys(card):
        body = _render_body(card, key, grouped.get(key, []))
        if key == "about" and grouped.get(OFF_TOPIC):
            body = f"{body}\n\n{' '.join(u['text'] for u in grouped[OFF_TOPIC])}"
        section(heading_for(key, card), body)
    if s["noise"]["faq_section"]:
        faq = [f for f in p.get("faq") or [] if f.get("q") and f.get("a")]
        if faq:
            section(FAQ_HEADING, "\n\n".join(f"**{f['q'].strip()}**\n{f['a'].strip()}"
                                             for f in faq))
    if grouped.get(DEVANAGARI_KEY):
        section(DEVANAGARI_HEADING, "\n".join(u["text"] for u in grouped[DEVANAGARI_KEY]))
    section(heading_for("contact", card), CONTACT_LINE.format(address=p["terms"]["contact"]))
    return "\n".join(lines).rstrip() + "\n"


# ---- checks -----------------------------------------------------------------------------------


def _issue(section: str, reason: str, unit: dict[str, str] | None = None) -> dict[str, str]:
    found = {"section": section, "reason": reason}
    if unit is not None:
        found.update(id=unit["id"], text=unit["text"])
    return found


def ungrounded_numbers(text: str, card: dict[str, Any]) -> list[str]:
    """Numbers in the text that the card's text_numbers_allowed doesn't hold (₹1,000 = 1000)."""
    from app.ai.rag.grounding import numbers

    allowed = set(card["policy"]["text_numbers_allowed"])
    return sorted(numbers(_strip_known(text, card)) - allowed, key=lambda s: (float(s), s))


def _bare(unit: dict[str, str], verbs: set[str]) -> bool:
    """A must_not unit that isn't a full negative sentence: every list item must start with a
    negative form; a prose sentence is bare when it starts with one of the card's forbidden
    actions instead (framing sentences are allowed in prose)."""
    text = unit["text"]
    if NEGATIVE_START.match(text):
        return False
    first = (re.findall(r"[A-Za-z'’-]+", text) or [""])[0].casefold()
    return unit["role"] == "items" or first in verbs


def _unit_issues(card: dict[str, Any], u: dict[str, str], brand_names: list[str],
                 omitted_exempt: str) -> list[dict[str, str]]:
    p = card["policy"]
    found = []
    text, section = u["text"], u["section"]
    known = _strip_known(text, card)
    nums = ungrounded_numbers(text, card)
    if nums:
        found.append(_issue(section, f"numbers not on the card: {nums}", u))
    deny = sorted({m.group(0).lower() for m in DENY_LIST.finditer(known)}
                  | {m.group(0).lower() for m in DENY_WORDS.finditer(known)})
    if deny:
        found.append(_issue(section, f"invented or forbidden detail: {deny}", u))
    if GUARANTEED.search(known) and not NEGATION.search(known):
        found.append(_issue(section, "'guaranteed' outside a negative sentence", u))
    if SELF_REFERENCE.search(known):
        found.append(_issue(section, "calls itself AI-generated / a sample", u))
    if not p["campaigns"] and section != "festive_campaigns":
        hits = sorted({m.group(0).lower() for m in NO_CAMPAIGN_WORDS.finditer(known)})
        if hits:
            found.append(_issue(section, f"says {hits} but the brand has no campaign", u))
    omitted = card["style"]["noise"]["omitted_section"]
    # a code-written unit states card values ("at least 48 hours before posting", "after we
    # approve the content"); words of another card value aren't the omitted topic coming back
    if omitted and u.get("written_by") != "code":
        exempt = re.sub(omitted_exempt, " ", text) if omitted_exempt else text
        rules = " ".join(p["rules"]["do"] + p["rules"]["must_not"] + p["rules"]["extra_checks"])
        hits = {m.group(0).lower() for m in re.finditer(TOPIC_WORDS[omitted], exempt,
                                                        re.IGNORECASE)}
        hits = {h for h in hits if not re.search(rf"(?i)\b{re.escape(h)}", rules)}
        if hits:
            found.append(_issue(section, f"mentions the omitted topic {omitted}: {sorted(hits)}",
                                u))
    if p["terms"].get("payment_terms_days") == 0 and re.search(r"(?i)\b0\s+days?\b|within\s+0\b",
                                                               text):
        found.append(_issue(section, "0-day payment written as '0 days'", u))
    # on the text without the brand / product names: a brand may be called "Dr. Rashel"
    names = sorted({m.group(0) for m in PERSON_TITLES.finditer(known)}
                   | {n for n in FIRST_NAMES if re.search(rf"\b{n}\b", known)})
    if names:
        found.append(_issue(section, f"person names: {names}", u))
    if {e for e in EMAIL.findall(text) if e != p["terms"]["contact"]} or URL.search(text):
        found.append(_issue(section, "URL or e-mail other than the card's .example address", u))
    own = p["brand"]["name"].casefold()
    others = [n for n in brand_names if n.casefold() != own and len(n) >= 5
              and re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", text)]
    if others:
        found.append(_issue(section, f"other brands named: {others[:3]}", u))
    # a code-written sentence may name a product spelt in Devanagari (a card value)
    if section != DEVANAGARI_KEY and DEVANAGARI.search(text) and u.get("written_by") != "code":
        found.append(_issue(section, f"Devanagari outside {DEVANAGARI_HEADING}", u))
    if u.get("written_by") != "code":  # every model sentence cites its own section's facts
        outside = outside_facts(section, u.get("fact_ids") or [], card)
        if outside:
            found.append(_issue(section, f"cites facts outside its section: {outside}", u))
    if LANGUAGE_CODES.search(text):
        found.append(_issue(section, "language codes instead of names", u))
    if section == "must_not" and _bare(u, {a.split()[0].casefold() for a in p["rules"]["must_not"]
                                           if a.split()}):
        found.append(_issue(section, "bare prohibition: not a full negative sentence", u))
    return found


LANGUAGE_CODES = re.compile(
    r"\b(?:en|hi|mr|kn|ta|bn|te|gu|ml|pa|or)(?:\s*(?:,|and|or)\s*(?:en|hi|mr|kn|ta|bn|te|gu|ml|"
    r"pa|or))+\b|\blanguages?\s+(?:code\s+)?(?:en|hi|mr|kn|ta|bn|te|gu|ml|pa)\b")


def _payment_issue(card: dict[str, Any], text: str) -> str | None:
    terms = card["policy"]["terms"]
    trigger = terms.get("payment_trigger")
    if trigger is None:
        return None
    if terms.get("payment_terms_days") == 0:
        return None if ON_DELIVERY.search(text) else (
            "0-day payment must say payment is on delivery once the content is live")
    return None if PAYMENT_WORDING[trigger].search(text) else (
        f"payment wording doesn't match its trigger ({trigger})")


def issues(card: dict[str, Any], out: dict[str, Any],
           brand_names: list[str] | None = None) -> list[dict[str, str]]:
    """Everything that fails, each with the section it belongs to and, for a sentence-level
    problem, the unit's id and text. Empty = passes the code checks."""
    p, s = card["policy"], card["style"]
    us = units(card, out)
    grouped = by_section(us)
    found: list[dict[str, str]] = []
    omitted_exempt = (r"(?i)paid partnerships?( label)?|paid (?:ads?|advertising|media|"
                      r"promotions?|posts?|collaborations?|content)|"
                      + re.escape(p["terms"]["disclosure_tag"]))
    for u in us:
        found += _unit_issues(card, u, brand_names or [], omitted_exempt)
    # Hinglish: at most one sentence when the card asks for it, else none
    hinglish = [u for u in us if u["section"] != DEVANAGARI_KEY
                and len(HINGLISH.findall(u["text"])) >= 2]
    for u in hinglish[(1 if s["noise"]["hinglish_line"] else 0):]:
        found.append(_issue(u["section"], "Hinglish sentence beyond the card's allowance", u))
    hi = SECTION_WORDS[1]
    for key in writable_keys(card):
        lo = section_minimum(card, key)
        sec = grouped.get(key, [])
        if not sec:
            found.append(_issue(key, "section missing or empty"))
            continue
        c_lo, c_hi = unit_counts(key, shape(card, key), card)
        n_units = len(sec) // 2 if shape(card, key) == "qa" else len(sec)
        if not c_lo <= n_units <= c_hi:
            found.append(_issue(key, f"format: {n_units} {shape(card, key)} ({c_lo}-{c_hi})"))
        n = sum(words(u["text"]) for u in sec)
        if not lo <= n <= hi * (1 + TOLERANCE):
            found.append(_issue(key, f"section has {n} words ({lo}-{hi})"))
    text_of = {k: " ".join(u["text"] for u in v) for k, v in grouped.items()}
    if "payment" in grouped:
        reason = _payment_issue(card, text_of["payment"])
        if reason:
            found.append(_issue("payment", reason))
    terms = p["terms"]
    if "approval" in grouped:
        low = text_of["approval"].lower()
        if terms.get("draft_lead_hours") and not re.search(
                rf"at least\s+{terms['draft_lead_hours']}\s*(?:hours|hrs|h)\b", low):
            found.append(_issue("approval", f"qualifier lost: 'at least "
                                            f"{terms['draft_lead_hours']} hours'"))
        if terms.get("approval_working_days") and not re.search(
                rf"\b{terms['approval_working_days']}\s+working\s+days?\b", low):
            found.append(_issue("approval", f"qualifier lost: "
                                            f"'{terms['approval_working_days']} working days'"))
    if s["noise"]["devanagari_summary"]:
        n = len(grouped.get(DEVANAGARI_KEY, []))
        if not DEVANAGARI_LINES[0] <= n <= DEVANAGARI_LINES[1]:
            found.append(_issue(DEVANAGARI_KEY, f"{DEVANAGARI_HEADING} has {n} lines "
                                                f"({DEVANAGARI_LINES[0]}-{DEVANAGARI_LINES[1]})"))
    found += _total_issues(card, us)
    return found


def _total_issues(card: dict[str, Any], us: list[dict[str, str]]) -> list[dict[str, str]]:
    """The model-written total within the card's upper target (word_max +15%); the lower end is
    the per-section minimums. Too long: the sections above the per-section target are asked to
    shorten."""
    s = card["style"]
    total = sum(words(u["text"]) for u in us)
    t_hi = s["word_max"] * (1 + TOTAL_TOLERANCE)
    if total <= t_hi:
        return []
    counts = {k: sum(words(u["text"]) for u in v) for k, v in by_section(us).items()
              if k in writable_keys(card)}
    if not counts:
        return []
    target = ((s["word_min"] + s["word_max"]) / 2) / len(writable_keys(card))
    keys = [k for k, n in counts.items() if n > target] or [max(counts, key=counts.get)]
    return [_issue(k, f"document has {total} words (upper target {s['word_max']} +15%): shorten "
                      f"this section to about {round(target)} words") for k in keys]


def drop_failing_optional(card: dict[str, Any], out: dict[str, Any],
                          brand_names: list[str] | None = None) -> tuple[dict, dict, list, list]:
    """After the one repair (Prompt 6): drop every optional section that still fails (too
    short, missing, or the document over its upper target, largest first), so the required
    sections decide. Returns (the card without those optional sections, the output without
    them, the dropped keys, what still fails)."""
    import copy

    view = copy.deepcopy(card)
    optional = list(view["style"]["optional_sections"])
    dropped: list[str] = []

    def without(keys: set[str]) -> tuple[dict, dict]:
        view["style"]["optional_sections"] = [k for k in optional if k not in keys]
        kept = {**out, "sections": [x for x in out.get("sections", []) if x.get("key") not in
                                    keys]}
        return view, kept

    left = issues(card, out, brand_names)
    # first the optional sections failing on their own (the document total is spread over every
    # long section, so it is handled after, largest first)
    failing = [k for k in optional if any(i["section"] == k and "document has" not in i["reason"]
                                          for i in left)]
    dropped += failing
    view, kept = without(set(dropped))
    left = issues(view, kept, brand_names)
    while any("document has" in i["reason"] for i in left) and len(dropped) < len(optional):
        size = {k: sum(words(u["text"]) for u in units(view, kept) if u["section"] == k)
                for k in optional if k not in dropped}
        dropped.append(max(size, key=lambda k: (size[k], k)))
        view, kept = without(set(dropped))
        left = issues(view, kept, brand_names)
    return view, kept, dropped, left


def failing_sections(found: list[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    return by_section(found)  # same grouping: by "section"


# ---- lexical diversity ---------------------------------------------------------------------------


def _bodies(markdown: str) -> dict[str, str]:
    out, current = {}, None
    for line in markdown.split("\n"):
        if line.startswith("## "):
            current = line[3:].strip()
            out[current] = ""
        elif current is not None:
            out[current] += line + "\n"
    return {k: v.strip() for k, v in out.items()}


def shingles(text: str, n: int = SHINGLE, drop: list[str] | None = None) -> set[str]:
    """Word n-grams of a text, after removing fixed phrases (the card's own rule text)."""
    low = text.lower()
    for phrase in sorted(drop or [], key=len, reverse=True):
        low = low.replace(phrase.lower(), " ")
    tokens = re.findall(r"[\w'’₹#@]+", low)
    return {" ".join(tokens[i:i + n]) for i in range(len(tokens) - n + 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def card_phrases(card: dict[str, Any]) -> list[str]:
    """Fixed phrases a document may legitimately repeat from its card."""
    p = card["policy"]
    return [*p["rules"]["do"], *p["rules"]["must_not"], *p["rules"]["extra_checks"],
            p["terms"]["disclosure_rule"]]


# ---- chunker simulation --------------------------------------------------------------------------


def chunk_stats(markdown: str, title: str, count_tokens) -> dict[str, Any]:
    from app.ai.rag.chunk import chunk
    from app.ai.rag.extract import extract_text

    chunks = chunk(extract_text(markdown, title), count_tokens)
    sizes = [words(c.text.split(": ", 1)[1] if ": " in c.text else c.text) for c in chunks]
    return {"chunks": len(chunks), "words": sizes,
            "sections": [c.section_title for c in chunks]}
