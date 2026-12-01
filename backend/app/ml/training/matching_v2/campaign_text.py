"""Campaign fields W_d (plan spec section 5) and arm C's structured campaign text (section 6, as N06 narrows it). Pure.

`W_d(c)`: the campaign's values for dimension d with confidence >= 0.5; a commercial value whose evidence is
`inferred_from_deal_type` is dropped; empty or `not_stated` means missing. Arm C's text (N06) uses subcategories,
commercial intent, language groups, platforms and deliverable formats only (subject tags, editorial formats and
intent were dropped at Gate 1), with taxonomy names, and leaves out what is missing:
`"{platforms} {deliverable formats} about {subcategory names}; {commercial phrasing}; language: {language names}."`
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

DEAL_TYPE = "inferred_from_deal_type"
FIELDS = {"subcategory": "subcategories", "commercial_intent": "commercial_intent", "language": "language_groups"}
PLATFORMS = {"INSTAGRAM": "Instagram", "YOUTUBE": "YouTube"}
FORMAT_WORDS = {"STORY": "stories", "REEL": "reels", "POST": "posts", "VIDEO": "videos", "SHORT": "shorts",
                "CAROUSEL": "carousels"}
COMMERCIAL = {"brand_sponsored": "brand-sponsored promotion",
              "affiliate_marketplace": "affiliate or marketplace promotion with codes or links"}


def campaign_fields(record: Mapping[str, Any], min_confidence: float) -> dict[str, list[str]]:
    """W_d for the kept dimensions, in the annotation's order (missing = [])."""
    out = {}
    for dimension, key in FIELDS.items():
        value = record.get(key)
        kept = []
        if isinstance(value, list):
            for v in value:
                if float(v.get("confidence", 0)) < min_confidence:
                    continue
                if dimension == "commercial_intent" and v.get("evidence") == DEAL_TYPE:
                    continue
                kept.append(v["id"])
        out[dimension] = kept
    return out


def _join(words: Sequence[str]) -> str:
    words = list(words)
    if len(words) <= 1:
        return "".join(words)
    return ", ".join(words[:-1]) + " and " + words[-1]


def format_words(content_types: Sequence[str]) -> list[str]:
    """Deliverable formats as plural words, platform prefix removed, first-seen order, no repeats."""
    out = []
    for ct in content_types:
        word = FORMAT_WORDS.get(str(ct).split("_")[-1].upper())
        if word and word not in out:
            out.append(word)
    return out


def structured_text(inputs: Mapping[str, Any], fields: Mapping[str, Sequence[str]], names: Mapping[str, str]) -> str:
    """Arm C's campaign text from the campaign's inputs (platforms, content types) and its W_d fields."""
    platforms = _join([PLATFORMS.get(p, p.title()) for p in inputs.get("platforms", [])])
    formats = _join(format_words(inputs.get("content_types", []))) or "posts"
    head = " ".join(x for x in (platforms, formats) if x)
    if fields["subcategory"]:
        head += " about " + _join([names.get(s, s) for s in fields["subcategory"]])
    parts = [head]
    commercial = [COMMERCIAL[v] for v in fields["commercial_intent"] if v in COMMERCIAL]
    if commercial:
        parts.append(_join(commercial))
    if fields["language"]:
        parts.append("language: " + _join([names.get(v, v) for v in fields["language"]]))
    return "; ".join(parts) + "."
