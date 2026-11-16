"""The fixed value sets every table, rule and screen must agree on (Data Dictionary v1.2,
"Shared vocabularies"; Build Manual v1.2 Supplement §5.3).

One module owns them so that a spelling difference is never a mismatch: the API validators
normalise on write, the eligibility rules compare through the maps below, and the ML
features read the same lists. Everything here is deterministic and dependency-free.

Vocabularies
    CREATOR_CATEGORIES      20 categories a creator declares and a campaign asks for
    FINE_TAG_TO_CATEGORY    fine tags (skincare, pcos, sports...) -> one of the 20
    CREATOR_FORMATS         7 formats a creator offers (creator_profiles.content_formats)
    CAMPAIGN_DELIVERABLES   6 deliverables a campaign asks for (campaign content_types)
    FORMAT_EQUIV            deliverable -> creator formats that satisfy it
    RATE_PAIRS              deliverable -> (platform, rate card content_type) pairs
    BRAND_VERTICALS         12 market verticals (brand_profiles.vertical)
    SENSITIVE_CATEGORIES    14 creator-facing "won't work with" tags
    REACH_BANDS             nano / micro / mid / macro / mega
    RULE_CODES, RuleOutcome, PairStatus, LABEL_SOURCES, TEXT_SOURCES, GENDERS

Versions
    SENSITIVE_TAGS_VERSION  changes when the keyword map changes (stored with R6 decisions)
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from enum import StrEnum

# ---- creator categories ------------------------------------------------------------------

CREATOR_CATEGORIES: tuple[str, ...] = (
    "music",
    "dance",
    "comedy",
    "film",
    "fitness",
    "yoga",
    "nutrition",
    "kids",
    "food",
    "tech",
    "lifestyle",
    "beauty",
    "fashion",
    "travel",
    "education",
    "parenting",
    "gaming",
    "auto",
    "finance",
    "art",
)
_CATEGORY_SET = frozenset(CREATOR_CATEGORIES)

# Fine tags stay in content_topics; only the mapped category is stored as a category.
# "entertainment" is deliberately absent: it is resolved to music, film or comedy from text.
FINE_TAG_TO_CATEGORY: dict[str, str] = {
    # beauty
    "skincare": "beauty", "makeup": "beauty", "haircare": "beauty", "fragrance": "beauty",
    "cosmetics": "beauty", "grooming": "beauty",
    # food
    "recipes": "food", "recipe": "food", "baking": "food", "street_food": "food",
    "restaurants": "food", "cooking": "food", "foodie": "food", "snacks": "food",
    "beverages": "food",
    # fashion
    "ethnicwear": "fashion", "jewellery": "fashion", "jewelry": "fashion", "apparel": "fashion",
    "clothing": "fashion", "footwear": "fashion", "style": "fashion",
    # fitness
    "weight_loss": "fitness", "strength_training": "fitness", "pilates": "fitness",
    "sports": "fitness", "gym": "fitness", "workout": "fitness", "running": "fitness",
    # nutrition
    "pcos": "nutrition", "holistic_health": "nutrition", "wellness": "nutrition",
    "health": "nutrition", "healthy": "nutrition", "diet": "nutrition",
    "supplements": "nutrition", "ayurveda": "nutrition",
    # parenting
    "pregnancy": "parenting", "baby_products": "parenting", "motherhood": "parenting",
    "mom": "parenting", "momlife": "parenting",
    # kids
    "children": "kids", "toys": "kids", "kid": "kids",
    # travel
    "adventure": "travel", "mountains": "travel", "wildlife": "travel", "trekking": "travel",
    "hotels": "travel", "tourism": "travel",
    # lifestyle
    "home": "lifestyle", "decor": "lifestyle", "diy": "lifestyle", "family": "lifestyle",
    "wedding": "lifestyle", "culture": "lifestyle", "pets": "lifestyle",
    "sustainability": "lifestyle", "gifting": "lifestyle", "festive": "lifestyle",
    # education
    "entrepreneurship": "education", "creator_education": "education", "edtech": "education",
    "learning": "education", "coaching": "education",
    # tech
    "technology": "tech", "gadgets": "tech", "software": "tech", "apps": "tech", "ai": "tech",
    # film / music / comedy / dance / art
    "movies": "film", "cinema": "film", "bollywood": "film",
    "singing": "music", "singer": "music", "songs": "music",
    "standup": "comedy", "stand_up": "comedy", "memes": "comedy",
    "choreography": "dance",
    "drawing": "art", "painting": "art", "illustration": "art", "photography": "art",
    # auto / finance / gaming
    "automotive": "auto", "automobile": "auto", "cars": "auto", "bikes": "auto",
    "investing": "finance", "money": "finance", "stocks": "finance", "fintech": "finance",
    "gamer": "gaming", "esports": "gaming",
}  # fmt: skip


def _key(value: str | None) -> str:
    """'Street Food' / 'street-food' / ' STREET_FOOD ' -> 'street_food'."""
    text = (value or "").strip().lower().replace("&", " and ")
    text = re.sub(r"[\s\-/]+", "_", text)
    return re.sub(r"[^a-z0-9_+]", "", text)


def normalise_category(value: str | None) -> str | None:
    """One of the 20 categories, or None when the value cannot be placed.

    'Tech' -> 'tech'; 'technology' -> 'tech'; 'skincare' -> 'beauty'; 'entertainment' -> None.
    """
    key = _key(value)
    if not key:
        return None
    if key in _CATEGORY_SET:
        return key
    return FINE_TAG_TO_CATEGORY.get(key)


def normalise_categories(values: Iterable[str] | None, *, keep_unknown: bool = False) -> list[str]:
    """Deduplicated, in the original order. Unknown values are dropped unless kept as typed."""
    out: list[str] = []
    for raw in values or []:
        cat = normalise_category(raw)
        if cat is None and keep_unknown and (raw or "").strip():
            cat = raw.strip()
        if cat and cat not in out:
            out.append(cat)
    return out


# ---- formats and deliverables -------------------------------------------------------------

CREATOR_FORMATS: tuple[str, ...] = (
    "INSTAGRAM_REEL",
    "INSTAGRAM_STORY",
    "INSTAGRAM_CAROUSEL",
    "INSTAGRAM_STATIC_POST",
    "YOUTUBE_LONG_FORM",
    "YOUTUBE_SHORTS",
    "BLUESKY_POST",
)

CAMPAIGN_DELIVERABLES: tuple[str, ...] = (
    "INSTAGRAM_REEL",
    "INSTAGRAM_STORY",
    "INSTAGRAM_POST",
    "YOUTUBE_VIDEO",
    "YOUTUBE_SHORT",
    "BLUESKY_POST",
)

# campaign deliverable -> creator formats (creator_profiles.content_formats) that satisfy it
FORMAT_EQUIV: dict[str, frozenset[str]] = {
    "INSTAGRAM_REEL": frozenset({"INSTAGRAM_REEL"}),
    "INSTAGRAM_STORY": frozenset({"INSTAGRAM_STORY"}),
    "INSTAGRAM_POST": frozenset({"INSTAGRAM_CAROUSEL", "INSTAGRAM_STATIC_POST"}),
    "YOUTUBE_VIDEO": frozenset({"YOUTUBE_LONG_FORM"}),
    "YOUTUBE_SHORT": frozenset({"YOUTUBE_SHORTS"}),
    "BLUESKY_POST": frozenset({"BLUESKY_POST"}),
}

# campaign deliverable -> (platform, content_type) pairs as rate_card_items stores them
RATE_PAIRS: dict[str, frozenset[tuple[str, str]]] = {
    "INSTAGRAM_REEL": frozenset({("INSTAGRAM", "REEL")}),
    "INSTAGRAM_STORY": frozenset({("INSTAGRAM", "STORY")}),
    "INSTAGRAM_POST": frozenset({("INSTAGRAM", "POST"), ("INSTAGRAM", "CAROUSEL")}),
    "YOUTUBE_VIDEO": frozenset({("YOUTUBE", "VIDEO")}),
    "YOUTUBE_SHORT": frozenset({("YOUTUBE", "SHORT")}),
    "BLUESKY_POST": frozenset({("BLUESKY", "POST")}),
}

# A plain rate-card type wanted on any wanted platform -> the types that satisfy it.
PLAIN_TYPE_EQUIV: dict[str, frozenset[str]] = {
    "REEL": frozenset({"REEL"}),
    "STORY": frozenset({"STORY"}),
    "POST": frozenset({"POST", "CAROUSEL"}),
    "CAROUSEL": frozenset({"CAROUSEL"}),
    "VIDEO": frozenset({"VIDEO"}),
    "SHORT": frozenset({"SHORT"}),
}

# Everything a campaign may say for a deliverable: creator formats, UI names, plurals.
_DELIVERABLE_ALIASES: dict[str, str] = {
    "INSTAGRAM_CAROUSEL": "INSTAGRAM_POST",
    "INSTAGRAM_STATIC_POST": "INSTAGRAM_POST",
    "INSTAGRAM_STATIC": "INSTAGRAM_POST",
    "INSTAGRAM_REELS": "INSTAGRAM_REEL",
    "INSTAGRAM_STORIES": "INSTAGRAM_STORY",
    "INSTAGRAM_POSTS": "INSTAGRAM_POST",
    "YOUTUBE_LONG_FORM": "YOUTUBE_VIDEO",
    "YOUTUBE_LONGFORM": "YOUTUBE_VIDEO",
    "YOUTUBE_VIDEOS": "YOUTUBE_VIDEO",
    "YOUTUBE_SHORTS": "YOUTUBE_SHORT",
    "BLUESKY_POSTS": "BLUESKY_POST",
}
_PLAIN_ALIASES: dict[str, str] = {
    "REELS": "REEL",
    "STORIES": "STORY",
    "POSTS": "POST",
    "STATIC_POST": "POST",
    "STATIC": "POST",
    "CAROUSELS": "CAROUSEL",
    "VIDEOS": "VIDEO",
    "LONG_FORM": "VIDEO",
    "SHORTS": "SHORT",
}


def _upper_key(value: str | None) -> str:
    return _key(value).upper()


def normalise_deliverable(value: str | None) -> str | None:
    """'youtube long-form' / 'YOUTUBE_LONG_FORM' / 'YOUTUBE_VIDEO' -> 'YOUTUBE_VIDEO';
    a plain type such as 'REEL' -> None (see normalise_content_type)."""
    key = _upper_key(value)
    if key in RATE_PAIRS:
        return key
    return _DELIVERABLE_ALIASES.get(key)


def normalise_content_type(value: str | None) -> str | None:
    """A plain rate-card type: 'reels' -> 'REEL', 'static post' -> 'POST'; else None."""
    key = _upper_key(value)
    if key in PLAIN_TYPE_EQUIV:
        return key
    return _PLAIN_ALIASES.get(key)


def deliverable_for_format(creator_format: str | None) -> str | None:
    """The deliverable a creator format fulfils: 'YOUTUBE_LONG_FORM' -> 'YOUTUBE_VIDEO'."""
    return normalise_deliverable(creator_format)


def satisfies(creator_formats: Iterable[str], required: Iterable[str]) -> bool:
    """R3 over profile formats: true when at least one required deliverable has an
    equivalent creator format. An empty requirement is always satisfied."""
    have = {_upper_key(f) for f in creator_formats}
    wanted = [normalise_deliverable(d) for d in required]
    wanted = [d for d in wanted if d]
    if not wanted:
        return True
    return any(FORMAT_EQUIV[d] & have for d in wanted)


def wanted_rate_pairs(
    required: Iterable[str],
) -> tuple[frozenset[tuple[str, str]], frozenset[str]]:
    """R3 / R5 over rate cards: the (platform, type) pairs a deliverable accepts, and the
    plain types (valid on any wanted platform) with their equivalents."""
    pairs: set[tuple[str, str]] = set()
    plain: set[str] = set()
    for value in required:
        deliverable = normalise_deliverable(value)
        if deliverable:
            pairs |= RATE_PAIRS[deliverable]
            continue
        plain_type = normalise_content_type(value)
        if plain_type:
            plain |= PLAIN_TYPE_EQUIV[plain_type]
        elif _upper_key(value):
            plain.add(_upper_key(value))  # unknown: compared literally, never silently dropped
    return frozenset(pairs), frozenset(plain)


# ---- brand verticals ----------------------------------------------------------------------

BRAND_VERTICALS: tuple[str, ...] = (
    "beauty",
    "fashion",
    "food",
    "tech",
    "travel",
    "fitness",
    "kids",
    "lifestyle",
    "entertainment",
    "education",
    "finance",
    "auto",
)
_VERTICAL_SET = frozenset(BRAND_VERTICALS)

# Words that place a free-text industry ("Consumer electronics & tech services") in a vertical.
# Checked in this order; the first vertical with a hit wins, so specific words come first.
_VERTICAL_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("kids", ("kids", "kid", "toys", "toy", "baby", "children", "parenting", "school")),
    ("beauty", ("beauty", "skincare", "cosmetics", "personal_care", "makeup", "salon",
                "haircare", "fragrance", "grooming")),
    ("fashion", ("fashion", "apparel", "clothing", "footwear", "jewellery", "jewelry",
                 "accessories", "sportswear", "ethnicwear", "menswear", "womenswear")),
    ("food", ("food", "beverages", "beverage", "fmcb", "fmcg", "snacks", "snack", "restaurant",
              "cafe", "kitchen", "grocery", "chips", "spices", "spice", "tea", "coffee")),
    ("fitness", ("fitness", "gym", "wellness", "health", "nutrition", "sports", "yoga",
                 "ayurveda", "supplements")),
    ("travel", ("travel", "hospitality", "hotel", "hotels", "tourism", "airline", "airlines",
                "flights", "holidays", "resort")),
    ("education", ("education", "edtech", "coaching", "learning", "institute", "courses",
                   "tutoring", "exams")),
    ("finance", ("finance", "fintech", "bank", "banking", "insurance", "investing",
                 "investment", "payments", "loan", "loans", "credit")),
    ("auto", ("auto", "automotive", "automobile", "cars", "car", "bikes", "bike",
              "mobility", "ev", "scooter")),
    ("entertainment", ("entertainment", "media", "music", "film", "films", "ott", "streaming",
                       "gaming", "games", "infotainment", "comedy")),
    ("tech", ("tech", "technology", "electronics", "software", "saas", "gadgets", "gadget",
              "app", "apps", "it", "mobile", "phone", "computer", "cctv", "audio",
              "wearables", "digital")),
    ("lifestyle", ("lifestyle", "home", "decor", "furniture", "gifting", "gifts", "retail",
                   "pets", "wedding", "d2c")),
)  # fmt: skip


def normalise_vertical(value: str | None) -> str | None:
    """One of the 12 verticals or None. 'food_beverages' -> 'food';
    'Beauty & personal care products' -> 'beauty'; 'FMCG' -> 'food'."""
    key = _key(value)
    if not key:
        return None
    if key in _VERTICAL_SET:
        return key
    words = set(key.split("_"))
    for vertical, hints in _VERTICAL_WORDS:
        if words & set(hints):
            return vertical
    return None


# ---- sensitive categories (creator_preferences.excluded_categories) -----------------------

SENSITIVE_CATEGORIES: tuple[str, ...] = (
    "Alcohol",
    "Adult content",
    "Tobacco",
    "Gambling",
    "Betting apps",
    "Crypto",
    "Real-money gaming",
    "Loan apps",
    "Political campaigns",
    "Junk food",
    "Weight-loss pills",
    "Fairness creams",
    "Non-vegetarian food",
    "Fast fashion",
)
_SENSITIVE_BY_KEY: dict[str, str] = {_key(tag): tag for tag in SENSITIVE_CATEGORIES}
# Older creator-setup suggestion values and common spellings.
_SENSITIVE_ALIASES: dict[str, str] = {
    "weight_loss_supplements": "Weight-loss pills",
    "weight_loss": "Weight-loss pills",
    "weightloss_pills": "Weight-loss pills",
    "slimming_pills": "Weight-loss pills",
    "fat_burners": "Weight-loss pills",
    "sugary_drinks": "Junk food",
    "fast_food": "Junk food",
    "junk": "Junk food",
    "fairness": "Fairness creams",
    "whitening_creams": "Fairness creams",
    "skin_whitening": "Fairness creams",
    "betting": "Betting apps",
    "sports_betting": "Betting apps",
    "cryptocurrency": "Crypto",
    "crypto_currency": "Crypto",
    "nft": "Crypto",
    "rummy": "Real-money gaming",
    "fantasy_sports": "Real-money gaming",
    "real_money_games": "Real-money gaming",
    "loans": "Loan apps",
    "loan": "Loan apps",
    "instant_loans": "Loan apps",
    "politics": "Political campaigns",
    "political": "Political campaigns",
    "adult": "Adult content",
    "non_veg": "Non-vegetarian food",
    "nonveg": "Non-vegetarian food",
    "non_vegetarian": "Non-vegetarian food",
    "meat": "Non-vegetarian food",
    "liquor": "Alcohol",
    "alcoholic_beverages": "Alcohol",
    "beer": "Alcohol",
    "smoking": "Tobacco",
    "cigarettes": "Tobacco",
    "vaping": "Tobacco",
    "casino": "Gambling",
}


def normalise_sensitive(value: str | None) -> str | None:
    """'alcohol' / 'ALCOHOL' / 'weight_loss_supplements' -> the canonical tag, else None."""
    key = _key(value)
    if not key:
        return None
    return _SENSITIVE_BY_KEY.get(key) or _SENSITIVE_ALIASES.get(key)


def normalise_sensitive_list(values: Iterable[str] | None) -> list[str]:
    """Canonical tags first, in order; values we cannot place are kept as the creator typed
    them (a creator's own words are never thrown away)."""
    out: list[str] = []
    for raw in values or []:
        tag = normalise_sensitive(raw) or (raw or "").strip()
        if tag and tag not in out:
            out.append(tag)
    return out


SENSITIVE_TAGS_VERSION = "sensitive-tags-v1"

# Words in a campaign's title, product and brand industry that place it under a sensitive
# tag. Deliberately narrow: "millet chips" is not Junk food, "weight loss" alone is
# fitness content, "brightening" is ordinary skincare. Every pattern is a whole word.
_SENSITIVE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (tag, re.compile(rf"\b(?:{words})\b", re.IGNORECASE))
    for tag, words in (
        ("Alcohol", r"alcohol(?:ic)?|beer|lager|wine|whisk(?:e)?y|vodka|rum|gin|tequila|brandy"
                    r"|liquor|brewer(?:y|ies)|cocktails?|breezer|spirits brand"),
        ("Adult content", r"adult (?:content|toys?|products?|entertainment)|18\+|sex toys?"
                          r"|sexual wellness|intimate wellness|condoms?|lubricants?"
                          r"|pornograph\w*|onlyfans"),
        ("Tobacco", r"tobacco|cigarettes?|cigars?|vapes?|vaping|e-?cigarettes?|hookah"
                    r"|nicotine|gutka|pan masala"),
        ("Gambling", r"gambling|casinos?|poker|roulette|slot machines?|teen patti|satta"),
        ("Betting apps", r"betting|sports ?books?|wagers?|wagering|bet365|betway"),
        ("Crypto", r"crypto|cryptocurrenc(?:y|ies)|bitcoin|ethereum|nfts?|memecoins?"
                   r"|altcoins?|crypto exchange"),
        ("Real-money gaming", r"rummy|fantasy (?:cricket|sports|league|games?|apps?)"
                              r"|real[- ]money|cash games?|ludo (?:cash|money)|dream11|winzo"
                              r"|play and earn|win cash"),
        ("Loan apps", r"loan apps?|instant loans?|personal loans?|payday|credit line"
                      r"|buy now,? pay later|bnpl|micro-?loans?|quick loans?|easy loans?"
                      r"|cash advance"),
        ("Political campaigns", r"elections?|political|politicians?|vote for|manifesto"
                                r"|campaign rally|candidate for|party worker"),
        ("Junk food", r"junk food|fast food|burgers?|pizzas?|fried chicken|french fries"
                      r"|colas?|sodas?|soft drinks?|sugary drinks?|energy drinks?|cand(?:y|ies)"
                      r"|instant noodles|deep[- ]fried|do(?:ugh)?nuts?"),
        ("Weight-loss pills", r"fat burners?|weight[- ]loss (?:pills?|capsules?|supplements?"
                              r"|tablets?|teas?|powders?|shots?)|slimming (?:pills?|capsules?"
                              r"|teas?|belts?)|diet pills?|keto pills?|appetite suppressants?"),
        ("Fairness creams", r"fairness(?: creams?| soaps?| lotions?)?|skin[- ]whitening"
                            r"|skin[- ]lightening|whitening creams?|lightening creams?"
                            r"|complexion[- ]lightening"),
        ("Non-vegetarian food", r"non[- ]?veg(?:etarian)?|chicken|mutton|meat|beef|pork"
                                r"|seafood|prawns?|kebabs?|fish (?:curry|fry|tikka)|eggs?"),
        ("Fast fashion", r"fast[- ]fashion|shein"),  # a "try-on haul" is a format, not a tag
    )
)  # fmt: skip


def sensitive_tags(*texts: str | None) -> set[str]:
    """R6: the sensitive tags a campaign falls under, from what it sells: the title, the
    product name / category / description and the brand industry. A beer campaign filed under
    the vertical 'food' still returns {'Alcohol'}. Empty when nothing matches.

    Never pass the brief: briefs carry the brand's own restrictions ("no alcohol", "no
    political controversy", "no fairness messaging"), and on the research data 40 % of
    campaigns would be tagged by their own rules."""
    blob = " ".join(t for t in texts if t)
    if not blob.strip():
        return set()
    return {tag for tag, pattern in _SENSITIVE_PATTERNS if pattern.search(blob)}


# ---- reach bands ---------------------------------------------------------------------------

REACH_BANDS: tuple[tuple[str, int], ...] = (
    ("nano", 10_000),
    ("micro", 100_000),
    ("mid", 500_000),
    ("macro", 1_000_000),
    ("mega", 2**63),
)


def reach_band(reach: int | None) -> str | None:
    """reach = max(followers, subscribers). nano < 10k, micro < 100k, mid < 500k,
    macro < 1M, mega otherwise. None when unknown."""
    if reach is None or reach < 0:
        return None
    for band, upper in REACH_BANDS:
        if reach < upper:
            return band
    return "mega"


# ---- eligibility and labels ----------------------------------------------------------------


class RuleOutcome(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"


class PairStatus(StrEnum):
    ELIGIBLE = "ELIGIBLE"
    REVIEW = "REVIEW"
    EXCLUDED = "EXCLUDED"


def pair_status(outcomes: Iterable[str | RuleOutcome]) -> PairStatus:
    """match_scores.eligibility_status from the rule outcomes of one pair:
    any FAIL -> EXCLUDED; else any REVIEW_REQUIRED -> REVIEW; else ELIGIBLE (UNKNOWN passes)."""
    values = {str(o) for o in outcomes}
    if RuleOutcome.FAIL in values:
        return PairStatus.EXCLUDED
    if RuleOutcome.REVIEW_REQUIRED in values:
        return PairStatus.REVIEW
    return PairStatus.ELIGIBLE


# eligibility_exclusions.rule_code. The names are the code's (services/eligibility.Rule);
# NOT_DISCOVERABLE is reserved for the R0 pre-filter.
RULE_CODES: tuple[str, ...] = (
    "NOT_DISCOVERABLE",
    "GEOGRAPHY",
    "PLATFORM",
    "CONTENT_TYPE",
    "FOLLOWERS",
    "LANGUAGE",
    "BUDGET",
    "CREATOR_BLOCK",
    "AVAILABILITY",
    "COMPETITOR",
)

LABEL_SOURCES: tuple[str, ...] = ("HUMAN", "RUBRIC", "SYNTHETIC")  # pair_labels.label_source
TEXT_SOURCES: tuple[str, ...] = ("PRODUCT", "BRAND_FALLBACK")  # campaign_representations
GENDERS: tuple[str, ...] = ("MALE", "FEMALE", "NON_BINARY", "PREFER_NOT_TO_SAY")
DATA_PROVENANCE: tuple[str, ...] = (
    "CREATOR_PROVIDED",
    "AUTHORIZED_API",
    "PUBLIC_OBSERVABLE",
    "AI_DERIVED",
    "SYNTHETIC",
)
