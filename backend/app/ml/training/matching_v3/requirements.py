"""Matching v3 campaign requirements (spec section 4) and Gate 1. Pure.

Fields per campaign: categories (declared, as is), subcategories, subject_tags, formats_wanted, formats_not_wanted
(empty: not derived), intents, commercial_intents, language_groups; "not stated" = empty. Primary = derived (as
annotated under guide v2.1); gold kept as `gold` for the gold campaigns. The requirement text follows v2's arm C
template with all 7 dimensions; it is encoded with the v1 search encoder recipe in the query role ("query: ").
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

DERIVED_KEYS = {"subcategories": "subcategories", "subject_tags": "subject_tags", "formats_wanted": "editorial_formats",
                "intents": "intent", "commercial_intents": "commercial_intent", "language_groups": "language_groups"}
GOLD_KEYS = DERIVED_KEYS
PLATFORMS = {"INSTAGRAM": "Instagram", "YOUTUBE": "YouTube"}
FORMAT_WORDS = {"STORY": "stories", "REEL": "reels", "POST": "posts", "VIDEO": "videos", "SHORT": "shorts",
                "CAROUSEL": "carousels"}
COMMERCIAL = {"brand_sponsored": "brand-sponsored promotion",
              "affiliate_marketplace": "affiliate or marketplace promotion with codes or links",
              "organic": "organic content", "self_promotion": "self-promotion"}


def _ids(value: Any) -> list[str]:
    if value in (None, "not_stated"):
        return []
    return [v["id"] if isinstance(v, Mapping) else str(v) for v in value]


def fields(record: Mapping[str, Any], categories: Sequence[str], keys: Mapping[str, str] = DERIVED_KEYS) -> dict:
    """The 8 requirement fields from an annotation (or gold marks) record."""
    out = {"categories": list(categories)}
    for name, key in keys.items():
        out[name] = _ids(record.get(key))
    out["formats_not_wanted"] = []
    return out


def gate_1(f: Mapping[str, Sequence[str]]) -> str | None:
    """None when the campaign has >= 1 category and >= 1 subcategory, else the reason."""
    if not f["categories"]:
        return "no category"
    if not f["subcategories"]:
        return "no subcategory"
    return None


def _join(words: Sequence[str]) -> str:
    words = [w for w in words if w]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1] if words else ""


def text(inputs: Mapping[str, Any], f: Mapping[str, Sequence[str]], names: Mapping[str, str]) -> str:
    """The structured requirement text (v2 arm C template with all 7 dimensions); empty parts are left out."""
    platforms = _join([PLATFORMS.get(p, str(p).title()) for p in inputs.get("platforms", [])])
    formats = []
    for ct in inputs.get("content_types", []):
        w = FORMAT_WORDS.get(str(ct).split("_")[-1].upper())
        if w and w not in formats:
            formats.append(w)
    head = " ".join(x for x in (platforms, _join(formats) or "posts") if x)
    if f["categories"]:
        head += " in " + _join([names.get(c, c) for c in f["categories"]])
    if f["subcategories"]:
        head += " about " + _join([names.get(s, s) for s in f["subcategories"]])
    parts = [head]
    if f["subject_tags"]:
        parts.append("topics: " + _join([names.get(t, t) for t in f["subject_tags"]]))
    if f["formats_wanted"]:
        parts.append("style: " + _join([names.get(t, t) for t in f["formats_wanted"]]))
    if f["formats_not_wanted"]:
        parts.append("not: " + _join([names.get(t, t) for t in f["formats_not_wanted"]]))
    if f["intents"]:
        parts.append("purpose: " + _join([names.get(t, t) for t in f["intents"]]))
    commercial = [COMMERCIAL.get(v, v) for v in f["commercial_intents"]]
    if commercial:
        parts.append(_join(commercial))
    if f["language_groups"]:
        parts.append("language: " + _join([names.get(v, v) for v in f["language_groups"]]))
    return "; ".join(parts) + "."
