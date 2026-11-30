"""Policy and style cards for AI-written sample collaboration guidelines (Prompt 1).

    python -m scripts.guidelines_ai.cards build --db supabase [--brands published|all] [--limit N]
                                                [--out DIR]
    python -m scripts.guidelines_ai.cards show <brand_id> [--out DIR]
    python -m scripts.guidelines_ai.cards stats [--out DIR]

One card per brand (brands with at least one campaign and a product sheet): the FACTS a
guideline may state ("policy") and the STYLE it is written in ("style"). Prompt 2 has an LLM
write the text from a card only; its ungrounded_numbers check rejects any number that is not
in ``policy.numbers_allowed`` (AGENTS rule 14). No LLM here, no database writes: Supabase is
read in a read-only transaction.

Deterministic: every random choice comes from ``random.Random`` seeded by the brand id, one
generator per block (policy, style, noise), each block drawing in a fixed order, so adding a
field to a later block never reshuffles an earlier one and a rebuild is byte-identical
(canonical JSON: sorted keys, UTF-8, LF, two-space indent).

Output: <BB_DATA>/guidelines_ai_v1/cards/<brand_id>.json and cards_manifest.jsonl
(brand_id, sha256 of the canonical JSON, policy_version).
"""

from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import random
import re
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

POLICY_PATH = Path(__file__).with_name("default_policy.yaml")
SEED_TAG = "guidelines_ai_v1"
VERTICALS = ("beauty", "fashion", "tech", "fitness", "entertainment", "travel", "food",
             "lifestyle", "kids")
REQUIRED_SECTIONS = ("about", "disclosure", "dos", "must_not", "approval", "usage_rights",
                     "posting", "payment", "exclusivity", "contact")
OMITTABLE = ("approval", "usage_rights", "payment", "exclusivity", "posting")
TERM_FIELDS = ("approval_working_days", "revision_rounds", "draft_lead_hours",
               "usage_rights_days", "usage_scope", "payment_terms_days", "exclusivity_days",
               "posting_window", "disclosure_tag")

WRITING_RULES = [
    "Every prohibition is a full negative sentence (\"Creators must not …\", \"Do not …\"); "
    "never a bare action listed under a \"don'ts\"/\"never\" heading.",
    "Keep qualifiers explicit and exact (\"at least 48 hours\", \"within 3 working days\").",
    "One topic per heading; each section 40–120 words.",
    "Use the words people ask with: payment / paid / invoice; usage rights / reuse; "
    "approval / review; disclosure / #ad.",
    "Numbers only from numbers_allowed; write them as digits.",
    "No typos in key terms, numbers, product names or headings; no contradictions between "
    "sections.",
    "No person names, no legal claims, no \"official\" or \"approved by <brand>\"; contact "
    "only the .example address.",
    "First line exactly: \"Sample guideline written by BrandBridge AI from platform data. "
    "Not issued by <brand>.\"",
    "If noise.omitted_section is set, that topic must not appear anywhere in the document.",
    "Devanagari summary (when set): a section headed \"मुख्य नियम\", 3–5 short lines in Hindi, "
    "numbers as digits, repeating only rules already in the document.",
]


# ---- seeding and helpers ------------------------------------------------------------------


def block_seed(brand_id: str, block: str) -> int:
    """Seed for one block of a brand's card ("policy", "style", "noise")."""
    return int(hashlib.sha256(f"{brand_id}:{SEED_TAG}:{block}".encode()).hexdigest()[:16], 16)


def load_policy(path: Path = POLICY_PATH) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "brand"


def _plain(value: Any) -> Any:
    """Decimal / float prices as int when whole, else a rounded float (stable JSON)."""
    if value is None:
        return None
    number = Decimal(str(value))
    return int(number) if number == number.to_integral() else float(round(number, 2))


def canonical(card: dict[str, Any]) -> str:
    return json.dumps(card, sort_keys=True, ensure_ascii=False, indent=2) + "\n"


def card_sha256(card: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(card).encode("utf-8")).hexdigest()


def numbers_in(value: Any) -> set[str]:
    """Canonical numbers in a value, the way Prompt 2's check reads text."""
    from app.ai.rag.grounding import numbers

    return numbers(str(value))


def _date_numbers(iso: str | None) -> set[str]:
    if not iso:
        return set()
    year, month, day = (int(p) for p in iso[:10].split("-"))
    return {str(year), str(month), str(day)}


# ---- policy card ----------------------------------------------------------------------------


def _pick_campaigns(campaigns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    published = sorted((c for c in campaigns if c["status"] == "PUBLISHED"),
                       key=lambda c: (c.get("published_at") or "", c["id"]), reverse=True)
    ready = sorted((c for c in campaigns if c["status"] == "READY"),
                   key=lambda c: (c.get("created_at") or "", c["id"]), reverse=True)
    chosen = (published or ready)[:2]
    out = []
    for c in chosen:
        deliverables = [{"content_type": d.get("content_type") or d.get("type"),
                         "quantity": d.get("quantity")} for d in (c.get("deliverables") or [])]
        if not deliverables:  # requirements carry no deliverables yet: types, no quantity
            deliverables = [{"content_type": t, "quantity": None}
                            for t in (c.get("content_types") or [])]
        out.append({
            "platforms": sorted(c.get("platforms") or []),
            "content_types": sorted(c.get("content_types") or []),
            "deliverables": deliverables,
            "languages": sorted(c.get("languages") or []),
            "min_followers": c.get("min_followers"),
            "budget_inr": _plain(c.get("budget_inr")),
            "max_rate_inr": _plain(c.get("max_rate_inr")),
            "starts_on": c.get("starts_on"),
            "ends_on": c.get("ends_on"),
        })
    return out


def build_policy(brand: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    rng = random.Random(block_seed(brand["id"], "policy"))
    d = policy["defaults"]
    vertical = brand.get("vertical") if brand.get("vertical") in VERTICALS else "generic"
    languages = sorted(set(brand.get("languages") or []))
    hindi = "hi" in languages
    regional_only = not hindi and any(code != "en" for code in languages)
    products_all = sorted(brand.get("products") or [], key=lambda p: (p["name"], p.get("id", "")))
    # draw order: products, then every term in TERM_FIELDS order
    n_products = rng.randint(1, 3)
    products = [{"name": p["name"], "price_inr": _plain(p.get("price_inr")),
                 "category": p.get("category")}
                for p in (rng.sample(products_all, min(n_products, len(products_all)))
                          if products_all else [])]
    products.sort(key=lambda p: p["name"])
    terms: dict[str, Any] = {}
    for name in TERM_FIELDS:
        drawn = rng.choice(d[name])  # always drawn, so later fields keep their values
        if name == "payment_terms_days" and brand.get("default_payment_terms_days") is not None:
            terms[name] = int(brand["default_payment_terms_days"])
            terms["payment_terms_source"] = "brand"
        else:
            terms[name] = drawn
            if name == "payment_terms_days":
                terms["payment_terms_source"] = "default"
    # Prompt 3: drawn after every earlier term, so none of them moves. 0 days is always paid
    # on delivery once the content is live.
    trigger = rng.choice(PAYMENT_TRIGGERS)
    terms["payment_trigger"] = ("after_content_live" if terms["payment_terms_days"] == 0
                                else trigger)
    slug = slugify(brand["name"])
    terms["disclosure_rule"] = d["disclosure_rule"]
    terms["contact"] = d["contact"].format(brand_slug=slug)
    rules = policy["verticals"][vertical]
    card = {
        "brand": {"id": brand["id"], "name": brand["name"], "slug": slug, "vertical": vertical,
                  "languages": languages, "hindi_audience": hindi,
                  "regional_only": regional_only,
                  "has_published_campaign": any(c["status"] == "PUBLISHED"
                                                for c in brand.get("campaigns") or [])},
        "products": products,
        "campaigns": _pick_campaigns(brand.get("campaigns") or []),
        "terms": terms,
        "rules": {"do": list(rules["do"]), "must_not": list(rules["must_not"]),
                  "extra_checks": list(rules.get("extra_checks") or [])},
    }
    card["terms_withheld"] = None
    card["numbers_allowed"] = []  # filled by build_card once the style is known
    return card


def policy_numbers(policy_card: dict[str, Any]) -> set[str]:
    """Every number the policy holds (dates as day, month and year)."""
    found: set[str] = set()
    for p in policy_card["products"]:
        if p["price_inr"] is not None:
            found |= numbers_in(p["price_inr"])
    for c in policy_card["campaigns"]:
        for key in ("min_followers", "budget_inr", "max_rate_inr"):
            if c[key] is not None:
                found |= numbers_in(c[key])
        for item in c["deliverables"]:
            if item["quantity"] is not None:
                found |= numbers_in(item["quantity"])
        found |= _date_numbers(c["starts_on"]) | _date_numbers(c["ends_on"])
    for key, value in policy_card["terms"].items():
        if isinstance(value, int) and not isinstance(value, bool):
            found |= numbers_in(value)
        elif key in ("disclosure_rule", "contact", "disclosure_tag"):
            found |= numbers_in(value)
    for group in policy_card["rules"].values():
        for line in group:
            found |= numbers_in(line)
    return found


# ---- style card ------------------------------------------------------------------------------


def build_style(brand_card: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    sp, rates = policy["style_pools"], policy["noise_rates"]
    brand = brand_card["brand"]
    rng = random.Random(block_seed(brand["id"], "style"))
    tone = rng.choice(sp["tone"])
    fmt = rng.choice(sp["format"])
    word_min, word_max = rng.choice(sp["word_range"])
    middle = [k for k in REQUIRED_SECTIONS if k not in ("about", "contact")]
    rng.shuffle(middle)
    order = ["about", *middle, "contact"]
    headings = {k: rng.choice(sp["heading_variants"][k]) for k in REQUIRED_SECTIONS}
    n_optional = rng.randint(0, 2)
    pool = [k for k in sp["optional_sections"]
            if k != "regional_language_content" or brand["hindi_audience"]
            or brand["regional_only"]]
    optional = sorted(rng.sample(pool, n_optional))

    noise_rng = random.Random(block_seed(brand["id"], "noise"))
    # fixed draw order; every value is drawn whether or not it applies
    u_omit, omit_key = noise_rng.random(), noise_rng.choice(OMITTABLE)
    u_off = noise_rng.random()
    u_updated, month = noise_rng.random(), noise_rng.randint(1, 11)
    noise_rng.random()  # was informal_phrase (removed in Prompt 3); still drawn, so later
    #                     flags keep their values
    u_faq = noise_rng.random()
    u_hindi = noise_rng.random()
    u_hinglish = noise_rng.random()
    omitted = omit_key if u_omit < rates["omit_one_section"] else None
    noise = {
        "omitted_section": omitted,
        "off_topic_paragraph": u_off < rates["off_topic_paragraph"],
        "last_updated": (f"{calendar.month_name[month]} 2026"
                         if u_updated < rates["last_updated_line"] else None),
        "faq_section": fmt != "faq" and u_faq < rates["faq_section"],
        "devanagari_summary": brand["hindi_audience"] and u_hindi < rates["devanagari_summary"],
        "hinglish_line": brand["regional_only"] and u_hinglish < rates["hinglish_line"],
    }
    sections = [{"key": k, "heading": headings[k]} for k in order if k != omitted]
    return {"tone": tone, "format": fmt, "word_min": word_min, "word_max": word_max,
            "sections": sections, "optional_sections": optional, "noise": noise,
            "writing_rules": list(WRITING_RULES)}


# Terms that belong to an omittable section: withheld (set to null) when that section is
# omitted, so the writer never sees them and their numbers are not allowed (writing rule 9).
SECTION_TERMS = {
    "approval": ("approval_working_days", "revision_rounds", "draft_lead_hours"),
    "usage_rights": ("usage_rights_days", "usage_scope"),
    "payment": ("payment_terms_days", "payment_terms_source", "payment_trigger"),
    "exclusivity": ("exclusivity_days",),
    "posting": ("posting_window",),
}


def _sort_numbers(values: set[str]) -> list[str]:
    return sorted(values, key=lambda s: (float(s), s))


def build_card(brand: dict[str, Any], policy: dict[str, Any] | None = None) -> dict[str, Any]:
    policy = policy or load_policy()
    policy_card = build_policy(brand, policy)
    style = build_style(policy_card, policy)
    omitted = style["noise"]["omitted_section"]
    if omitted:
        for name in SECTION_TERMS[omitted]:
            policy_card["terms"][name] = None
        policy_card["terms_withheld"] = omitted
    allowed = policy_numbers(policy_card)
    if style["noise"]["last_updated"]:  # the year may appear in the text
        allowed |= {"2026"}
    policy_card["numbers_allowed"] = _sort_numbers(allowed)
    policy_card["text_numbers_allowed"] = _sort_numbers(text_numbers(policy_card, style))
    policy_card["faq"] = build_faq(policy_card)
    policy_card["brand_story"] = brand_story(policy_card)
    return {"policy_version": policy["policy_version"], "policy": policy_card, "style": style}


# ---- Prompt 3: FAQ and brand-story facts, built by code -----------------------------------------

PAYMENT_TRIGGERS = ("after_content_live", "after_invoice", "after_approval")
LANGUAGE_NAMES = {"en": "English", "hi": "Hindi", "mr": "Marathi", "kn": "Kannada",
                  "ta": "Tamil", "bn": "Bengali", "te": "Telugu", "gu": "Gujarati",
                  "ml": "Malayalam", "pa": "Punjabi", "as": "Assamese", "or": "Odia"}
SCOPE_WORDS = {"organic_only": "on our own organic channels only, not in paid ads",
               "organic_and_paid_ads": "on our organic channels and in paid ads"}


def payment_sentence(terms: dict[str, Any]) -> str:
    """The payment wording for a card's payment_trigger (used by the FAQ and checked in the
    text)."""
    days, trigger = terms["payment_terms_days"], terms["payment_trigger"]
    if days == 0:
        return "You are paid on delivery once the content is live."
    return {"after_content_live": f"You are paid within {days} days once the content is live.",
            "after_invoice": f"You are paid within {days} days of us receiving your invoice.",
            "after_approval": f"You are paid within {days} days after we approve the content.",
            }[trigger]


def build_faq(policy_card: dict[str, Any]) -> list[dict[str, str]]:
    """3 question / answer pairs from the terms (payment, reuse, draft lead time, approval,
    exclusivity: the ones not withheld), 2–3 phrasings per question, seeded."""
    t = policy_card["terms"]
    rng = random.Random(block_seed(policy_card["brand"]["id"], "faq"))
    pool: list[tuple[list[str], str]] = []
    if t["payment_terms_days"] is not None:
        pool.append((["When do I get paid?", "How soon is payment made?",
                      "When will I receive my payment?"], payment_sentence(t)))
    if t["usage_rights_days"] is not None:
        pool.append((["Can you reuse my content?", "How long can you use my video?",
                      "Do you reuse what I post?"],
                     f"Yes. We hold usage rights for {t['usage_rights_days']} days and reuse your "
                     f"content {SCOPE_WORDS[t['usage_scope']]}."))
    if t["draft_lead_hours"] is not None:
        pool.append((["When should I send my draft?", "How early do I submit the draft?"],
                     f"Submit your draft at least {t['draft_lead_hours']} hours before posting."))
    if t["approval_working_days"] is not None:
        pool.append((["How long does the review take?", "How fast do you approve drafts?",
                      "How many revisions do I get?"],
                     f"We review your draft within {t['approval_working_days']} working days, "
                     f"with up to {t['revision_rounds']} revision rounds."))
    if t["exclusivity_days"] is not None:
        answer = ("No. There is no competitor exclusivity." if t["exclusivity_days"] == 0 else
                  f"Yes. For {t['exclusivity_days']} days you must not promote competing brands.")
        pool.append((["Can I work with other brands?", "Is there an exclusivity period?"],
                     answer))
    chosen = rng.sample(pool, min(3, len(pool)))
    return [{"q": rng.choice(questions), "a": answer} for questions, answer in chosen]


def brand_story(policy_card: dict[str, Any]) -> list[str]:
    """2–3 neutral facts for the off-topic paragraph: the vertical, product names, campaign
    languages and platforms. No claims about ingredients, quality, results or certifications."""
    b = policy_card["brand"]
    rng = random.Random(block_seed(b["id"], "story"))
    facts = [f"{b['name']} is a {b['vertical']} brand."
             if b["vertical"] != "generic" else f"{b['name']} works with creators on BrandBridge."]
    if policy_card["products"]:
        facts.append("Its products include " + ", ".join(p["name"]
                                                         for p in policy_card["products"]) + ".")
    languages = [LANGUAGE_NAMES.get(code, code) for code in b["languages"]]
    if languages:
        facts.append("Its audiences speak " + ", ".join(languages) + ".")
    platforms = sorted({x.capitalize() for c in policy_card["campaigns"] for x in c["platforms"]})
    if platforms:
        facts.append("It works with creators on " + " and ".join(platforms) + ".")
    keep = rng.randint(2, 3)
    return [facts[0], *sorted(rng.sample(facts[1:], min(keep - 1, len(facts) - 1)))]


TEXT_TERMS = ("approval_working_days", "revision_rounds", "draft_lead_hours",
              "usage_rights_days", "payment_terms_days", "exclusivity_days")


def text_numbers(policy_card: dict[str, Any], style: dict[str, Any]) -> set[str]:
    """Numbers the guideline TEXT may contain (Prompt 2, step 0). A guideline is a standing
    set of rules, not one campaign's terms: the terms' numbers (payment only when it isn't 0,
    exclusivity only when it isn't 0, never a withheld term), product prices, campaigns'
    minimum followers and the "Last updated" year. Never campaign budgets, maximum rates or
    campaign dates; ``numbers_allowed`` keeps those for the record."""
    found: set[str] = set()
    for name in TEXT_TERMS:
        value = policy_card["terms"].get(name)
        if value is None or (name in ("payment_terms_days", "exclusivity_days") and value == 0):
            continue
        found |= numbers_in(value)
    for product in policy_card["products"]:
        if product["price_inr"] is not None:
            found |= numbers_in(product["price_inr"])
    for campaign in policy_card["campaigns"]:
        if campaign["min_followers"] is not None:
            found |= numbers_in(campaign["min_followers"])
    if style["noise"]["last_updated"]:
        found |= numbers_in(style["noise"]["last_updated"])
    return found


# ---- validation --------------------------------------------------------------------------------


def validate(card: dict[str, Any], brand: dict[str, Any], policy: dict[str, Any]) -> list[str]:
    """Problems with a card; empty when it is valid."""
    problems: list[str] = []
    p, s = card["policy"], card["style"]
    d = policy["defaults"]
    if p["brand"]["vertical"] not in (*VERTICALS, "generic"):
        problems.append(f"unknown vertical {p['brand']['vertical']!r}")
    if not p["products"] and not p["campaigns"]:
        problems.append("no product and no campaign")
    withheld = set(SECTION_TERMS.get(p.get("terms_withheld") or "", ()))
    if p.get("terms_withheld") != s["noise"]["omitted_section"]:
        problems.append("withheld terms don't match the omitted section")
    for name in TERM_FIELDS:
        value = p["terms"][name]
        if name in withheld:
            if value is not None:
                problems.append(f"{name} is set although its section is omitted")
            continue
        from_brand = (name == "payment_terms_days" and p["terms"]["payment_terms_source"] == "brand"
                      and value == brand.get("default_payment_terms_days"))
        if value not in d[name] and not from_brand:
            problems.append(f"{name}={value!r} is neither in its pool nor the brand's")
    keys = [x["key"] for x in s["sections"]]
    omitted = s["noise"]["omitted_section"]
    missing = [k for k in REQUIRED_SECTIONS if k not in keys and k != omitted]
    if missing:
        problems.append(f"missing sections {missing}")
    if omitted == "disclosure" or (omitted and omitted not in OMITTABLE):
        problems.append(f"omitted section {omitted!r} is not allowed")
    if omitted in keys:
        problems.append(f"omitted section {omitted!r} still listed")
    if keys[0] != "about" or keys[-1] != "contact":
        problems.append("about must be first and contact last")
    if s["noise"]["devanagari_summary"] and not p["brand"]["hindi_audience"]:
        problems.append("devanagari_summary without a Hindi audience")
    if s["noise"]["hinglish_line"] and not p["brand"]["regional_only"]:
        problems.append("hinglish_line for a brand that is not regional-only")
    if s["format"] == "faq" and s["noise"]["faq_section"]:
        problems.append("extra FAQ section on an FAQ-format document")
    if not set(policy_numbers(p)) <= set(p["numbers_allowed"]):
        problems.append("numbers_allowed misses numbers in the policy")
    return problems


# ---- Supabase (read-only) ------------------------------------------------------------------------


def fetch_brands(scope: str, limit: int | None) -> list[dict[str, Any]]:
    from sqlalchemy import text

    from app.database.session import SessionLocal

    db = SessionLocal()
    try:
        db.execute(text("SET TRANSACTION READ ONLY"))
        published = ("AND EXISTS (SELECT 1 FROM campaigns c WHERE c.brand_profile_id = b.id "
                     "AND c.status = 'PUBLISHED')" if scope == "published" else "")
        brands = db.execute(text(f"""
            SELECT b.id::text, b.brand_name, b.vertical, b.default_payment_terms_days
            FROM brand_profiles b
            WHERE EXISTS (SELECT 1 FROM campaigns c WHERE c.brand_profile_id = b.id)
              AND EXISTS (SELECT 1 FROM documents d WHERE d.brand_profile_id = b.id
                          AND d.document_type = 'PRODUCT_SHEET')
              {published}
            ORDER BY b.id""")).all()
        brands = brands[:limit] if limit else brands
        ids = [b[0] for b in brands]
        products = db.execute(text("""
            SELECT brand_id::text, id::text, name, price_inr, category FROM brand_products
            WHERE brand_id::text = ANY(:ids) AND retired_at IS NULL"""), {"ids": ids}).all()
        campaigns = db.execute(text("""
            SELECT c.brand_profile_id::text, c.id::text, c.status, c.published_at, c.created_at,
                   c.budget_max, c.budget_amount, c.starts_on, c.ends_on,
                   r.platforms, r.content_types, r.deliverables, r.languages, r.min_followers,
                   r.max_rate_inr
            FROM campaigns c LEFT JOIN campaign_requirements r ON r.campaign_id = c.id
            WHERE c.brand_profile_id::text = ANY(:ids)"""), {"ids": ids}).all()
        db.rollback()
    finally:
        db.close()

    def as_list(value: Any) -> list[Any]:
        return value if isinstance(value, list) else []

    by_brand: dict[str, dict[str, Any]] = {
        b[0]: {"id": b[0], "name": b[1], "vertical": b[2], "default_payment_terms_days": b[3],
               "products": [], "campaigns": [], "languages": set()} for b in brands}
    for brand_id, pid, name, price, category in products:
        by_brand[brand_id]["products"].append({"id": pid, "name": name, "price_inr": price,
                                               "category": category})
    for row in campaigns:
        brand = by_brand[row[0]]
        langs = [str(x).lower() for x in as_list(row[12])]
        brand["languages"].update(langs)
        brand["campaigns"].append({
            "id": row[1], "status": row[2],
            "published_at": row[3].isoformat() if row[3] else None,
            "created_at": row[4].isoformat() if row[4] else None,
            "budget_inr": row[5] if row[5] is not None else row[6],
            "starts_on": row[7].isoformat() if row[7] else None,
            "ends_on": row[8].isoformat() if row[8] else None,
            "platforms": [str(x) for x in as_list(row[9])],
            "content_types": [str(x) for x in as_list(row[10])],
            "deliverables": [x for x in as_list(row[11]) if isinstance(x, dict)],
            "languages": langs, "min_followers": row[13], "max_rate_inr": row[14]})
    for brand in by_brand.values():
        brand["languages"] = sorted(brand["languages"])
    return list(by_brand.values())


# ---- CLI ------------------------------------------------------------------------------------------


def default_out() -> Path:
    from app.core.config import settings

    return Path(settings.bb_data) / "guidelines_ai_v1"


def write_cards(cards: list[dict[str, Any]], out: Path) -> None:
    folder = out / "cards"
    folder.mkdir(parents=True, exist_ok=True)
    lines = []
    for card in sorted(cards, key=lambda c: c["policy"]["brand"]["id"]):
        brand_id = card["policy"]["brand"]["id"]
        (folder / f"{brand_id}.json").write_bytes(canonical(card).encode("utf-8"))
        lines.append(json.dumps({"brand_id": brand_id, "sha256": card_sha256(card),
                                 "policy_version": card["policy_version"]}, sort_keys=True))
    (out / "cards_manifest.jsonl").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))


def read_cards(out: Path) -> list[dict[str, Any]]:
    return [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted((out / "cards").glob("*.json"))]


def stats(cards: list[dict[str, Any]]) -> dict[str, Any]:
    def dist(values) -> dict[str, int]:
        return dict(sorted(Counter(values).items(), key=lambda kv: (-kv[1], str(kv[0]))))

    styles = [c["style"] for c in cards]
    noise = [s["noise"] for s in styles]
    hindi = [c for c in cards if c["policy"]["brand"]["hindi_audience"]]
    regional = [c for c in cards if c["policy"]["brand"]["regional_only"]]
    return {
        "cards": len(cards),
        "vertical": dist(c["policy"]["brand"]["vertical"] for c in cards),
        "tone": dist(s["tone"] for s in styles),
        "format": dist(s["format"] for s in styles),
        "word_range": dist(f"{s['word_min']}-{s['word_max']}" for s in styles),
        "optional_sections": dist(k for s in styles for k in s["optional_sections"]),
        "optional_section_count": dist(len(s["optional_sections"]) for s in styles),
        "omitted_section": dist(n["omitted_section"] or "none" for n in noise),
        "off_topic_paragraph": sum(n["off_topic_paragraph"] for n in noise),
        "last_updated_line": sum(n["last_updated"] is not None for n in noise),
        "faq_section (non-FAQ formats)": f"{sum(n['faq_section'] for n in noise)} of "
                                         f"{sum(s['format'] != 'faq' for s in styles)}",
        "devanagari_summary (Hindi brands)": f"{sum(c['style']['noise']['devanagari_summary'] for c in hindi)} "
                                             f"of {len(hindi)}",
        "hinglish_line (regional-only brands)": f"{sum(c['style']['noise']['hinglish_line'] for c in regional)} "
                                                f"of {len(regional)}",
        "payment_terms_source": dist(c["policy"]["terms"]["payment_terms_source"] or "withheld"
                                     for c in cards),
        "payment_terms_days": dist(c["policy"]["terms"]["payment_terms_days"]
                                   if c["policy"]["terms"]["payment_terms_days"] is not None
                                   else "withheld" for c in cards),
        "exclusivity": dist("withheld" if c["policy"]["terms"]["exclusivity_days"] is None
                            else "0 (none)" if c["policy"]["terms"]["exclusivity_days"] == 0
                            else ">0" for c in cards),
        "products_on_card": dist(len(c["policy"]["products"]) for c in cards),
        "campaigns_on_card": dist(len(c["policy"]["campaigns"]) for c in cards),
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Build, show and summarise guideline cards.")
    sub = p.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build")
    b.add_argument("--db", required=True, choices=("supabase",))
    b.add_argument("--brands", choices=("published", "all"), default="all")
    b.add_argument("--limit", type=int)
    b.add_argument("--out", type=Path)
    s = sub.add_parser("show")
    s.add_argument("brand_id")
    s.add_argument("--out", type=Path)
    t = sub.add_parser("stats")
    t.add_argument("--out", type=Path)
    args = p.parse_args(argv)

    if args.command == "build":
        from scripts._db import use_supabase

        label = use_supabase()
        policy = load_policy()
        out = args.out or default_out()
        brands = fetch_brands(args.brands, args.limit)
        cards, failed = [], []
        for brand in brands:
            card = build_card(brand, policy)
            problems = validate(card, brand, policy)
            if problems:
                failed.append({"brand_id": brand["id"], "problems": problems})
                continue
            cards.append(card)
        write_cards(cards, out)
        print(json.dumps({"database": label, "brands": len(brands), "cards": len(cards),
                          "failed": failed, "out": str(out)}, indent=2, ensure_ascii=False))
        return 0
    out = args.out or default_out()
    if args.command == "show":
        path = out / "cards" / f"{args.brand_id}.json"
        print(path.read_text(encoding="utf-8"))
        return 0
    print(json.dumps(stats(read_cards(out)), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
