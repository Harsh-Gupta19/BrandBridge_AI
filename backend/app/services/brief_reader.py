"""Deterministic reading of a campaign brief (D07 "Read my brief" -> D08 "Check the brief").

Keyword and pattern rules, no LLM (AGENTS.md rule 14). Category words are read as taxonomy ids
(app/core/taxonomy/brief_words.py). Each field carries the words it came from
and how sure the rule is; below 0.85 the brand is asked to check it. Mirrors the frontend mock
(frontend/src/mocks/campaignMock.ts ``readBrief``) so both read a brief the same way; keep the
two in step.

Nothing here writes to the database: the service stores the reading as a PARSED draft and only a
person's confirmation on D08 makes it the campaign's requirements.
"""

from __future__ import annotations

import calendar
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from uuid import UUID

from app.core.taxonomy import brief_words

PARSER_VERSION = "brief-rules-0.3"  # 0.2: categories are taxonomy ids; 0.3: budget ranges,
# a stated objective, sales words and the deal-type suggestion

OBJECTIVE_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(launch(?:ing)?|new (?:flavour|flavor|product|range))\b", re.I), "LAUNCH"),
    (re.compile(r"\b(sales|orders|conversions?|discount code|buy)\b", re.I), "SALES"),
    (re.compile(r"\b(awareness|reach|get the word out)\b", re.I), "AWARENESS"),
    (re.compile(r"\b(content|ugc|recipes?)\b", re.I), "CONTENT"),
]

# "Our goal is to drive sales", "objective: awareness": a stated objective wins over the other
# objective words. The word after the cue (with up to three words between) decides.
_STATED_OBJECTIVE = re.compile(
    r"\b(?:objective|goal|aim|focus|kpi)s?\s*(?:is|are|was|:|-|–)?\s*(?:to\s+)?(?:[\w']+\s+){0,3}?"
    r"(launch\w*|sales|conversions?|orders|awareness|reach|content|ugc)\b",
    re.I,
)
_STATED_OBJECTIVE_VALUE = {"launch": "LAUNCH", "sales": "SALES", "conversion": "SALES",
                           "conversions": "SALES", "orders": "SALES", "awareness": "AWARENESS",
                           "reach": "AWARENESS", "content": "CONTENT", "ugc": "CONTENT"}
# Words that point at sales through a code or a link: objective SALES and an AFFILIATE deal, as
# suggestions the brand confirms on D08.
SALES_SIGNALS = re.compile(
    r"\b(discount codes?|promo codes?|coupons?(?: codes?)?|buy now|shop now|per sale)\b", re.I
)
# A deal type the brief states; it wins over the sales words.
MODEL_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(affiliate|commission)\b", re.I), "AFFILIATE"),
    (re.compile(r"\b(barter|product exchange)\b", re.I), "BARTER"),
    (re.compile(r"\b(gifting|gifted|free products?|pr packages?)\b", re.I), "GIFTING"),
    (re.compile(r"\b(paid (?:collab\w*|partnerships?|posts?)|fixed fee|flat fee)\b", re.I), "PAID"),
]

MONTHS = [
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
]  # fmt: skip
CITIES = [
    "Mumbai", "Delhi", "Bengaluru", "Bangalore", "Pune", "Hyderabad", "Chennai", "Kolkata",
    "Nagpur", "Jaipur", "Ahmedabad",
]  # fmt: skip
STATES = [
    "Maharashtra", "Karnataka", "Tamil Nadu", "Telangana", "West Bengal", "Gujarat", "Rajasthan",
    "Uttar Pradesh",
]  # fmt: skip

DELIVERABLE_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\breels?\b", re.I), "INSTAGRAM_REEL"),
    (re.compile(r"\bstor(?:y|ies)\b", re.I), "INSTAGRAM_STORY"),
    (re.compile(r"\bcarousels?(?: posts?)?\b", re.I), "INSTAGRAM_CAROUSEL"),
    (re.compile(r"\b(?:instagram|static) posts?\b", re.I), "INSTAGRAM_POST"),
    (re.compile(r"\bshorts?\b", re.I), "YOUTUBE_SHORT"),
    (re.compile(r"\b(?:youtube|long[- ]form|long|dedicated) videos?\b", re.I), "YOUTUBE_VIDEO"),
    # "go live" is about dates, not a deliverable: only a stream counts.
    (re.compile(r"\b(?:live[- ]?streams?|youtube live)\b", re.I), "YOUTUBE_LIVE"),
    (re.compile(r"\bbluesky\b", re.I), "BLUESKY_POST"),
]

LANGUAGE_WORDS: dict[str, str] = {
    "english": "en", "hindi": "hi", "marathi": "mr", "tamil": "ta", "telugu": "te",
    "bengali": "bn", "kannada": "kn",
}  # fmt: skip

_MONTH_WORD = "|".join(f"{name[:3]}(?:{name[3:]}|t)?" for name in MONTHS)
_LANGUAGE = "english|hindi|marathi|tamil|telugu|bengali|kannada"

# "₹", or "Rs" / "INR" as a word of its own: not the "rs" inside "creators" or "offers".
_CURRENCY = r"(?:₹|(?<![a-z])(?:rs\.?|inr)(?![a-z]))"
# Any two amounts joined by "-", "to" or ("between ...") "and": _budget_range decides whether it
# is a budget. Groups: between, currency, amount, unit, joiner, currency, amount, unit.
_AMOUNT = r"(\d[\d,.]*)\s*(lakh|l|k|cr)?"
_ANY_RANGE = re.compile(
    rf"(\bbetween\s+)?({_CURRENCY})?\s?{_AMOUNT}\s*(-|–|—|\bto\b|\band\b)\s*({_CURRENCY})?\s?"
    rf"{_AMOUNT}(?![\w\d])",
    re.I,
)
_NOT_MONEY_AFTER = re.compile(
    r"\s*\+?\s*(?:followers|subscribers|views|likes|years?|yrs?|days?|weeks?|months?|hours?|"
    r"posts?|reels?|stor(?:y|ies)|videos?|creators?|%|percent|per\b|each\b|a creator)",
    re.I,
)
_RUPEES_AFTER = re.compile(r"\s*(?:rupees|rs\.?|inr)\b", re.I)
# A single amount that isn't a per-creator fee ("max 18k per creator" is read separately).
_SINGLE = re.compile(
    rf"(?:{_CURRENCY}|\bbudget(?:\s+(?:of|is|around|about|roughly|approx\.?))?:?)"
    r"\s?(?:₹\s?)?([\d,.]+)\s*(lakh|l|k|cr)?\b(?!\s*(?:per|a|each)\s+creator)",
    re.I,
)
_DAY_RANGE = re.compile(
    rf"\b(\d{{1,2}})(?:\s+({_MONTH_WORD}))?\s*(?:-|–|to)\s*(\d{{1,2}})\s+({_MONTH_WORD})\b"
)
_MONTH_ONLY = re.compile(rf"\b({_MONTH_WORD})\b")
_TIER = re.compile(r"\btier[- ]?(?:2|ii|two)\b", re.I)
# Needs an age word around it, so "20 to 30 October" isn't read as an age.
_AGE_BEFORE = re.compile(
    r"\b(?:aged?|ages|audience(?: of| is)?)\s*(\d{2})\s*(?:-|–|to)\s*(\d{2})\b", re.I
)
_AGE_AFTER = re.compile(
    r"\b(\d{2})\s*(?:-|–|to)\s*(\d{2})\s*(?:years?|yrs?|y/o|year[- ]olds?)\b", re.I
)  # noqa: E501
_LANGUAGE_SPAN = re.compile(
    rf"(?:{_LANGUAGE})(?:[\s,]+(?:or|and|&|/)?\s*(?:{_LANGUAGE}))*"
    r"(?:\s+(?:preferred|ideally|if possible))?",
    re.I,
)
_FOLLOWERS = re.compile(r"([\d,.]+)\s*(k|lakh|l)?\+?\s*(?:followers|subscribers)", re.I)
_MAX_RATE = re.compile(
    r"(?:max(?:imum)?|up to|at most|capped at|cap of)?\s*"
    rf"{_CURRENCY}?\s?([\d,.]+)\s*(lakh|l|k)?"
    r"\s*(?:per|a|each)\s+creator",
    re.I,
)
_RULES = [
    re.compile(
        r"\b(?:no|never|avoid|don't|do not)\s+(?!creators?\b|minimum\b|more\b|less\b)[^.,;—–-]{3,50}",  # noqa: E501
        re.I,
    ),
    re.compile(r"\bmust\s+(?:be|not|show|mention|use|include)\s+[^.,;—–-]{3,50}", re.I),
    re.compile(r"\b[\w-]+\s+only\b", re.I),
]
_EXCLUSIVITY = [
    re.compile(
        r"(\d{1,3})\s*days?\s*(?:of\s+)?exclusiv\w*(?:\s+(?:against|vs\.?|with|from)\s+([^.;,]{3,60}))?",
        re.I,
    ),
    re.compile(
        r"exclusiv\w*\s+(?:for\s+)?(\d{1,3})\s*days?(?:\s+(?:against|vs\.?|with|from)\s+([^.;,]{3,60}))?",
        re.I,
    ),
]
_ATTENDANCE = re.compile(r"\b(in person|visit|attend|event|store)\b", re.I)


@dataclass(frozen=True)
class Extraction:
    field: str
    confidence: float
    source_span: str | None


@dataclass(frozen=True)
class KnownCompetitor:
    """A competitor_registry row, as much as the reader needs."""

    id: UUID
    brand: str
    aliases: Sequence[str] = ()


@dataclass
class BriefReading:
    objective: str | None = None
    budget_min: float | None = None
    budget_max: float | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    competitor_ids: list[UUID] = field(default_factory=list)
    extraction: list[Extraction] = field(default_factory=list)
    # campaign_requirements fields (without confirmed_at).
    requirements: dict[str, Any] = field(default_factory=dict)
    # What the category words were read as: taxonomy ids plus the words they came from.
    category_matches: list[brief_words.CategoryMatch] = field(default_factory=list)
    # Deliverable counts named in the brief ("3 Reels and 2 stories"): suggestions the brand
    # confirms on D08, never stored as requirements by the reader.
    deliverable_suggestions: list[dict[str, Any]] = field(default_factory=list)
    # The deal type the brief points at ({"value", "source_span"}), for the brand to confirm on
    # D08; never stored as a requirement by the reader.
    collaboration_model_suggestion: dict[str, Any] | None = None


NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_COUNT = r"(\d{1,2}|a|an|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:x\s+)?"


def read_deliverable_counts(text: str | None) -> list[dict[str, Any]]:
    """Counts named before a deliverable: "3 Reels and 2 stories" -> [{INSTAGRAM_REEL, 3},
    {INSTAGRAM_STORY, 2}]. Only counts 1-20, one line per deliverable (the first count named)."""
    found: dict[str, int] = {}
    for pattern, value in DELIVERABLE_RULES:
        counted = re.compile(_COUNT + r"(?:(?:instagram|insta|ig|youtube|yt)\s+)?"
                             + pattern.pattern.removeprefix(r"\b"), re.I)
        match = counted.search(text or "")
        if match and value not in found:
            word = match.group(1).lower()
            count = NUMBER_WORDS.get(word) or (int(word) if word.isdigit() else 0)
            if 1 <= count <= 20:
                found[value] = count
    return [{"content_type": k, "count": v} for k, v in found.items()]


def read_intents(text: str | None, words: dict[str, Sequence[str]]) -> dict[str, list[str]]:
    """Intent words in a brief: intent id -> the words found, as written in the brief, in the
    order of the word list. Whole words, case-insensitive; the list comes from scoring-v1.yaml."""
    found: dict[str, list[str]] = {}
    if not text:
        return found
    for intent, phrases in words.items():
        for phrase in phrases:
            match = re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text, re.I)
            if match and match.group(0) not in found.get(intent, []):
                found.setdefault(intent, []).append(match.group(0))
    return found


def _span(text: str, match: re.Match[str] | None) -> str | None:
    if match is None:
        return None
    return text[match.start() : match.end()].strip()


def _amount(number: str, unit: str | None) -> float | None:
    """Amount in rupees: "2" + "lakh" -> 200000; "18" + "k" -> 18000; "1,50,000" -> 150000."""
    try:
        value = float(number.replace(",", ""))
    except ValueError:
        return None
    u = (unit or "").lower()
    if u.startswith("l"):
        value *= 100_000
    elif u.startswith("cr"):
        value *= 10_000_000
    elif u == "k":
        value *= 1000
    return value


def _budget_range(text: str) -> tuple[float, float, str] | None:
    """The first budget range: (lower, upper, words). "₹2–3 lakh", "60000 to 90000 rupees",
    "budget 60k-90k", "between 60,000 and 90,000", "₹60k–₹90k". Two numbers are a budget only
    with a currency sign, "budget" just before, "rupees" just after, a k / lakh / crore unit or
    "between"; the upper amount is at least ₹1,000; followers, ages, days and per-creator fees
    are not budgets."""
    for match in _ANY_RANGE.finditer(text):
        between, cur1, low, unit1, joiner, cur2, high, unit2 = match.groups()
        if joiner.lower() == "and" and not between:
            continue
        after = text[match.end():match.end() + 30]
        if _NOT_MONEY_AFTER.match(after) or (
                not unit2 and _MONTH_ONLY.match(after.strip().lower() or " ")):
            continue
        before = text[max(0, match.start() - 40):match.start()]
        money = bool(cur1 or cur2 or between or unit1 or unit2 or _RUPEES_AFTER.match(after)
                     or re.search(r"\bbudget\b", before, re.I))
        lower = _amount(low, unit1 or unit2)
        upper = _amount(high, unit2 or unit1)
        if not money or lower is None or upper is None or max(lower, upper) < 1000:
            continue
        return min(lower, upper), max(lower, upper), _span(text, match) or ""
    return None


def _month_index(word: str) -> int:
    return next(i for i, name in enumerate(MONTHS) if name.startswith(word[:3]))


def _date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month + 1, day)
    except ValueError:  # "31 to 31 February"
        return None


def read_brief(
    brief: str,
    *,
    platforms: Iterable[str] = (),
    deliverables: Iterable[str] = (),
    product_category: str | None = None,
    competitors: Sequence[KnownCompetitor] = (),
    today: date | None = None,
) -> BriefReading:
    """Read a brief. ``platforms`` and ``deliverables`` are what the brand ticked on D07."""
    text = brief
    lower = brief.lower()
    today = today or date.today()
    year = today.year
    ticked_platforms = list(platforms)
    ticked_deliverables = list(deliverables)
    reading = BriefReading()

    def add(name: str, confidence: float, source: str | None) -> None:
        reading.extraction.append(Extraction(name, confidence, source))

    # Objective: a stated one wins; then the sales words ("discount code", "shop now"), as a
    # suggestion to check; then the first objective word.
    stated = _STATED_OBJECTIVE.search(text)
    sales = SALES_SIGNALS.search(text)
    if stated:
        reading.objective = _STATED_OBJECTIVE_VALUE.get(stated[1].lower(), "LAUNCH")
        add("objective", 0.95, _span(text, stated))
    elif sales:
        reading.objective = "SALES"
        add("objective", 0.8, _span(text, sales))
    else:
        for pattern, value in OBJECTIVE_RULES:
            match = pattern.search(text)
            if match:
                reading.objective = value
                add("objective", 0.9, _span(text, match))
                break
        else:
            add("objective", 0.4, None)

    # Deal type, only ever a suggestion: a stated one, else AFFILIATE for the sales words.
    for pattern, value in MODEL_RULES:
        match = pattern.search(text)
        if match:
            reading.collaboration_model_suggestion = {"value": value,
                                                      "source_span": _span(text, match)}
            break
    else:
        if sales:
            reading.collaboration_model_suggestion = {"value": "AFFILIATE",
                                                      "source_span": _span(text, sales)}

    # Budget: "₹2–3 lakh", "budget of 150000", "Rs 50k".
    # A range keeps both ends: max is the upper one (what R5 reads), min the lower one.
    budget_range = _budget_range(text)
    single = next((m for m in _SINGLE.finditer(text) if re.search(r"\d", m.group(1))), None)
    if budget_range:
        reading.budget_min, reading.budget_max, words = budget_range
        add("budget", 0.93, words)
    elif single:
        reading.budget_max = _amount(single[1], single[2])
        # "around 3 lakh" is a guess at a total: ask the brand to check it.
        hedged = re.search(r"around|about|roughly|approx", single[0], re.I) is not None
        add("budget", 0.7 if hedged else 0.8, _span(text, single))
    else:
        add("budget", 0.3, None)

    # Dates: "1 to 20 November", "12–26 Oct", "in November", "Diwali". A brief describes an
    # upcoming campaign: dates already past this year are next year's, and a range that ends in
    # an earlier month than it starts crosses the new year ("28 Dec to 5 Jan").
    day_range = _DAY_RANGE.search(lower)
    month_only = _MONTH_ONLY.search(lower)
    if day_range:
        end_month = _month_index(day_range[4])
        start_month = _month_index(day_range[2]) if day_range[2] else end_month
        start_day, end_day = int(day_range[1]), int(day_range[3])
        start_year = year
        end_year = year + 1 if end_month < start_month else year
        end = _date(end_year, end_month, end_day)
        if end is not None and end < today:
            start_year, end_year = start_year + 1, end_year + 1
        reading.starts_on = _date(start_year, start_month, start_day)
        reading.ends_on = _date(end_year, end_month, end_day)
        add("dates", 0.92, _span(text, day_range))
    elif "diwali" in lower:
        diwali_year = year if date(year, 11, 10) >= today else year + 1
        reading.starts_on = date(diwali_year, 10, 20)
        reading.ends_on = date(diwali_year, 11, 10)
        add("dates", 0.7, _span(text, re.search("diwali", text, re.I)))
    elif month_only:
        month = _month_index(month_only[1])
        month_year = year if month + 1 >= today.month else year + 1
        reading.starts_on = date(month_year, month + 1, 1)
        reading.ends_on = date(month_year, month + 1, calendar.monthrange(month_year, month + 1)[1])
        word = re.search(rf"\b{month_only[1]}\b", text, re.I)
        add("dates", 0.75, _span(text, word))
    else:
        add("dates", 0.3, None)

    # Deliverables and platforms: words in the brief plus anything ticked on D07.
    content_types: list[str] = list(dict.fromkeys(ticked_deliverables))
    deliverable_span: str | None = None
    for pattern, value in DELIVERABLE_RULES:
        match = pattern.search(text)
        if match:
            if value not in content_types:
                content_types.append(value)
            deliverable_span = deliverable_span or _span(text, match)
    add(
        "deliverables",
        0.88 if deliverable_span else 0.95 if ticked_deliverables else 0.35,
        deliverable_span,
    )
    found_platforms: list[str] = list(dict.fromkeys(ticked_platforms))
    for value in content_types:
        platform = value.split("_", 1)[0]
        if platform not in found_platforms:
            found_platforms.append(platform)
    platform_match = re.search(r"\b(instagram|youtube|bluesky)\b", text, re.I)
    if platform_match and platform_match[1].upper() not in found_platforms:
        found_platforms.append(platform_match[1].upper())
    # A platform named outright, ticked, or implied by a deliverable ("Reel" -> Instagram).
    add(
        "platforms",
        0.95 if platform_match or ticked_platforms else 0.88 if found_platforms else 0.3,
        _span(text, platform_match) or (deliverable_span if found_platforms else None),
    )

    # Where.
    geographies: list[str] = []
    geo_span: str | None = None
    for place in [*CITIES, *STATES]:
        match = re.search(rf"\b{place}\b", text, re.I)
        if match:
            geographies.append("Bengaluru" if place == "Bangalore" else place)
            geo_span = geo_span or _span(text, match)
    tier = _TIER.search(text)
    if tier:
        geographies.append("Tier 2 cities")
    if not geographies and re.search(r"\bindia\b", text, re.I):
        geographies.append("India")
    add("geographies", 0.86 if geographies else 0.4, geo_span or _span(text, tier))
    if not geographies:
        geographies.append("India")

    # Audience age: "25–35 year olds", "aged 18-24".
    age = _AGE_BEFORE.search(text) or _AGE_AFTER.search(text)
    add("audience_age", 0.85 if age else 0.35, _span(text, age))

    # Languages. "Marathi or Hindi preferred" is a preference: ask whether English works too.
    languages = [code for word, code in LANGUAGE_WORDS.items() if word in lower]
    language_match = _LANGUAGE_SPAN.search(text)
    preferred = bool(
        language_match and re.search(r"preferred|ideally|if possible", language_match[0], re.I)
    )
    add(
        "languages",
        (0.7 if preferred else 0.9) if languages else 0.5,
        _span(text, language_match),
    )
    if not languages:
        languages.append("en")

    # Minimum followers: "at least 20k followers".
    followers = _FOLLOWERS.search(text)
    min_followers = _amount(followers[1], followers[2]) if followers else None
    add("min_followers", 0.88 if followers else 0.5, _span(text, followers))

    # Most one creator is paid: "max 18k per creator", "up to ₹15,000 each creator".
    max_rate = _MAX_RATE.search(text)
    max_rate_inr = _amount(max_rate[1], max_rate[2]) if max_rate else None
    add("max_rate", 0.9 if max_rate else 0.5, _span(text, max_rate))

    # Creator categories as taxonomy ids: words in the brief, or else the product's category.
    reading.category_matches = brief_words.read_categories(text)
    preferred_categories: list[str] = [m.id for m in reading.category_matches]
    # One word per category as written in the brief, so D08 can mark it in the text.
    category_spans: list[str] = [m.words[0] for m in reading.category_matches]
    if not preferred_categories and product_category:
        preferred_categories.extend(brief_words.product_categories(product_category))
    add(
        "categories",
        0.88 if category_spans else 0.7 if preferred_categories else 0.4,
        " … ".join(category_spans[:3]) if category_spans else None,
    )

    # Rules creators must follow: "no miracle claims", "must be honest", "vegetarian only".
    mandatory_constraints: list[str] = []
    rule_spans: list[str] = []
    for pattern in _RULES:
        for match in pattern.finditer(text):
            words = match[0].strip()
            if re.fullmatch(r"(?:one|1|two|2)\s+only", words, re.I):
                continue
            rule_spans.append(words)
            mandatory_constraints.append(words[:1].upper() + words[1:])
    add("rules", 0.86 if mandatory_constraints else 0.5, rule_spans[0] if rule_spans else None)

    # Exclusivity: "30 days exclusivity against other millet brands".
    exclusivity = _EXCLUSIVITY[0].search(text) or _EXCLUSIVITY[1].search(text)
    exclusivity_days = int(exclusivity[1]) if exclusivity else None
    exclusivity_scope = None
    if exclusivity and exclusivity[2]:
        exclusivity_scope = re.sub(r"^other\s+", "", exclusivity[2].strip(), flags=re.I)
    add("exclusivity", 0.9 if exclusivity else 0.5, _span(text, exclusivity))

    # Competitors named in the brief.
    competitor_span: str | None = None
    for entry in competitors:
        for alias in [entry.brand.lower(), *(a.lower() for a in entry.aliases)]:
            index = lower.find(alias.rstrip("!"))
            if index >= 0:
                reading.competitor_ids.append(entry.id)
                competitor_span = competitor_span or text[index : index + len(alias)]
                break
    add("competitors", 0.82 if reading.competitor_ids else 0.6, competitor_span)

    reading.requirements = {
        "category": None,
        "target_age_min": int(age[1]) if age else None,
        "target_age_max": int(age[2]) if age else None,
        "geographies": geographies,
        "languages": languages,
        "platforms": found_platforms,
        "content_types": content_types,
        "min_followers": int(min_followers) if min_followers is not None else None,
        "max_rate_inr": max_rate_inr,
        "preferred_categories": preferred_categories,
        "mandatory_constraints": mandatory_constraints,
        "exclusivity_days": exclusivity_days,
        "exclusivity_scope": exclusivity_scope[:120] if exclusivity_scope else None,
        "physical_attendance": _ATTENDANCE.search(text) is not None,
        "attendance_city": None,
    }
    reading.deliverable_suggestions = read_deliverable_counts(text)
    return reading
