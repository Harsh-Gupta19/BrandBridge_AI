"""Matching v3 pair cards (spec v1.1 section 9, circularity guard as in v2). Pure.

- Full card = v2's card (`matching_v2.cards`: raw brief + confirmed logistics; creator profile fields + the 6 most
  recent captions by date only, with platform and format word) + a "Brand's requirements" box listing the campaign's
  derived requirement fields in words.
- Reduced card (content_fit) = the same with budget, rates, follower counts and location left out, and their direct
  proxies (creator tier, reach band, the platform statistics lines, deal / pay terms). The raw brief is shown as written.
Every fact is read through v2's whitelists; the requirement box reads only the eight requirement fields. No model
output, CA, score, rank, arm name, id, name or handle can reach a card.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.ml.training.matching_v2 import cards as v2
from app.ml.training.matching_v3.requirements import COMMERCIAL

REQUIREMENT_FIELDS = ("categories", "subcategories", "subject_tags", "formats_wanted", "formats_not_wanted", "intents",
                      "commercial_intents", "language_groups")
REQUIREMENT_LABELS = {"categories": "Categories", "subcategories": "Subcategories", "subject_tags": "Topics",
                      "formats_wanted": "Content styles wanted", "formats_not_wanted": "Content styles not wanted",
                      "intents": "Purpose of the content", "commercial_intents": "Kind of promotion",
                      "language_groups": "Languages"}
BOX_TITLE = "Brand's requirements"


def _word(value: str, names: Mapping[str, str]) -> str:
    return COMMERCIAL.get(value) or names.get(value) or value.replace("__", ": ").replace("_", " ")


def requirements_box(fields: Mapping[str, Sequence[str]], names: Mapping[str, str]) -> str:
    """The requirement fields in words; an empty field reads "not stated" (formats not wanted is left out when empty,
    since it is never derived)."""
    lines = [f"{BOX_TITLE}:"]
    for key in REQUIREMENT_FIELDS:
        values = list(fields.get(key) or [])
        if key == "formats_not_wanted" and not values:
            continue
        lines.append(f"- {REQUIREMENT_LABELS[key]}: " + (", ".join(_word(v, names) for v in values) or "not stated"))
    return "\n".join(lines)


def campaign_reduced(facts: Mapping[str, Any]) -> str:
    c = v2.pick(facts, v2.CAMPAIGN_KEYS)
    age = c.get("age") or []
    brief = c.get("raw_brief") or c.get("brief")
    return "\n".join([
        f"{c.get('title') or '-'} · brand {c.get('brand') or '-'} · vertical {c.get('vertical') or '-'} · "
        f"objective {c.get('objective') or '-'}",
        f"platforms {v2._list(c.get('platforms'))} · content {v2._list(c.get('content_types'))}",
        f"categories {v2._list(c.get('creator_categories'))} · languages {v2._list(c.get('languages'))}",
        f"audience age {'–'.join(str(a) for a in age) if age else '-'} · gender {c.get('gender') or '-'} · "
        f"product {c.get('product') or '-'}",
        f"constraints: {v2._list(c.get('constraints'))}",
        "",
        "Brief:",
        str(brief or "-").strip(),
    ])


def creator_reduced(facts: Mapping[str, Any], posts: Sequence[Mapping[str, Any]]) -> str:
    k = v2.pick(facts, v2.CREATOR_KEYS)
    lines = [
        f"{k.get('headline') or '-'}",
        f"categories {v2._list(k.get('categories'))} · languages {v2._list(k.get('languages'))}",
        f"topics: {v2._list(k.get('topics'))}",
        f"accepts: {v2._list(k.get('accepted_categories'))}",
        f"excludes: {v2._list(k.get('excluded_categories'))}",
        f"bio: {v2._one_line(k.get('bio'))}",
        f"values: {v2._one_line(k.get('values_statement'))}",
        "",
        f"{v2.RECENT_POSTS} most recent posts:",
    ]
    recent = v2.recent_posts(posts)
    for p in recent:
        lines.append(f"- [{str(p.get('platform') or '-').lower()} {str(p.get('format') or 'post').lower()}] "
                     f"{v2._one_line(p.get('caption'), v2.CAPTION_MAX)}")
    if not recent:
        lines.append("- none")
    return "\n".join(lines)


def cards(campaign: Mapping[str, Any], creator: Mapping[str, Any], posts: Sequence[Mapping[str, Any]],
          requirements: Mapping[str, Sequence[str]], names: Mapping[str, str]) -> dict[str, dict[str, str]]:
    """{"reduced": {campaign, creator}, "full": {campaign, creator}} for one pair."""
    box = requirements_box(requirements, names)
    return {"reduced": {"campaign": campaign_reduced(campaign) + "\n\n" + box,
                        "creator": creator_reduced(creator, posts)},
            "full": {"campaign": v2.campaign_card(campaign) + "\n\n" + box,
                     "creator": v2.creator_card(creator, posts)}}


def card_text(key: str, card: Mapping[str, str]) -> str:
    """One card in a judge batch."""
    return f"=== {key}\nCAMPAIGN\n{card['campaign']}\n\nCREATOR\n{card['creator']}\n"
