"""The gold brief sheet (Matching v2 P1-A, RQ1; plan spec sections 9 and 11) and the checks on its marks. Pure.

Each item shows exactly what Claude had: the raw brief, the declared categories as production reads them, the required
language codes and the stored deal type; never Claude's annotations. Fields: the six dimensions from taxonomy v1.1
(names, one-line definitions on hover; limits as guide v2.1), each with "not stated", plus optional unmapped terms and
a note. Marks are checked like the Claude validator: ids of the right kind, selectable, within the count limits, no
repeats. The guide's required-language rule is reported as a warning (the gold annotator may disagree with it; the
import never changes a mark).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.ml.training.campaign_annotation import validate as va
from app.ml.training.campaign_annotation.config import DIMENSIONS, AnnotationConfig

NOT_STATED = va.NOT_STATED
LABELS = {"subcategories": "Subcategories", "subject_tags": "Subject tags", "editorial_formats": "Editorial formats",
          "intent": "Intent", "commercial_intent": "Commercial intent", "language_groups": "Language groups"}
HELP = {
    "subcategories": "What the wanted posts are about. Declared categories are listed first.",
    "subject_tags": "Specific topics the brief names or clearly implies. Product words with no tag go to unmapped terms.",
    "editorial_formats": "The kind of post asked for, most important first.",
    "intent": "What the post should do for the viewer.",
    "commercial_intent": "The promotion style wanted in the post (codes / links -> affiliate; paid, gifted, barter -> sponsored).",
    "language_groups": "Every required language's group, plus Hinglish only when the brief asks for it or is written in it "
                       "with Hindi in play.",
}
HOW_TO = [
    "Use Chrome or Firefox.",
    "Always open this page from the same file location: the saved marks belong to this file's place on disk.",
    "Press Export at the end of every session and keep the downloaded file.",
    "For each brief, mark every dimension, or tick \"not stated\" when the brief and its context give nothing. Follow guide "
    "v2.1 (key rules in the panel below).",
    "Hover an option to see its definition. Editorial formats keep the order you click them in (first = most important).",
    "Unmapped terms: phrases the taxonomy has no term for, separated by commas. The note is optional.",
    "A brief counts as done when all six dimensions are marked or not stated.",
]
GUIDE_RULES = [
    "Annotate the content the brand wants creators to post: what the posts are about and how they promote; not the brand, "
    "its catalogue or its audience.",
    "Declared categories say whom the brand targets; subcategories say what the content is about. They may differ.",
    "Never guess: when the brief and its context give nothing, tick not stated.",
    "Minimal briefs (only a product with numbers, platforms, places, dates): editorial formats and intent are not stated.",
    "A deliverable type (Reel, Story, video) is a placement, not an editorial format.",
    "Commercial intent = the promotion style wanted in the post: codes, link stickers, tracking or affiliate links -> "
    "affiliate / marketplace; paid partnership, gifted, barter, #ad -> brand-sponsored; both when the brief clearly asks for "
    "both. Organic and self-promotion do not describe a brand's campaign.",
    "When the brief says nothing about promotion, the stored deal type may decide commercial intent (PAID, BARTER, GIFTING -> "
    "brand-sponsored; AFFILIATE -> affiliate / marketplace).",
    "Languages: every required code's group (en -> English, hi -> Hindi, regional codes -> other Indian languages); Hinglish "
    "only when the brief asks for it, or is written in Hinglish and Hindi is required or named.",
    "Cross-category tags (daily life, festivals, storytelling, family, nutrition, shopping...) only when they say more than "
    "the subcategory.",
    "Formats or products the taxonomy has no term for: choose the closest value (or none) and write the phrase in unmapped "
    "terms; a product is recorded only when no chosen subcategory or tag covers it.",
]


def taxonomy_options(taxonomy: Mapping[str, Any], kind: str) -> list[dict[str, str]]:
    """Selectable options of one kind, in taxonomy order, grouped under their category's (or home category's) name."""
    names = {t["id"]: t["name"] for t in taxonomy["terms"] if t["kind"] == "category"}
    out = []
    for t in taxonomy["terms"]:
        if t["kind"] != kind or not t["rules"].get("selectable", True):
            continue
        group = names.get(t.get("parent_id") or "", "") if kind == "subcategory" else ""
        if kind == "subject_tag":
            group = names.get(t.get("parent_id") or "", t["rules"].get("home_category", ""))
        out.append({"value": t["id"], "label": t["name"], "group": group, "hint": t.get("definition", "")})
    return out


def fields(taxonomy: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The six dimension fields (limits as guide v2.1) and the two optional text fields."""
    out = []
    for dimension, (kind, _, high) in DIMENSIONS.items():
        out.append({"name": dimension, "label": LABELS[dimension], "help": HELP[dimension],
                    "kind": "ranked" if dimension == "editorial_formats" else "multi", "max": high,
                    "allow_not_stated": True, "required": True, "options": taxonomy_options(taxonomy, kind)})
    out.append({"name": "unmapped_terms", "label": "Unmapped terms", "kind": "text", "required": False, "max_len": 300,
                "help": "Optional. Phrases the taxonomy has no term for, separated by commas."})
    out.append({"name": "note", "label": "Note", "kind": "text", "required": False, "max_len": 300, "help": "Optional."})
    return out


def item(campaign: Mapping[str, Any], category_names: Mapping[str, str]) -> dict[str, Any]:
    """One brief as Claude saw it (no annotation). `campaign` is the exported campaign input."""
    declared = [category_names.get(c, c) for c in campaign["declared_category_ids"]]
    return {"ref": campaign["campaign_id"],
            "blocks": [{"label": "Brief", "text": campaign["brief"]},
                       {"label": "Declared categories (as production reads them)", "text": ", ".join(declared) or "none"},
                       {"label": "Required languages (ISO codes)", "text": ", ".join(campaign.get("languages", [])) or "none"},
                       {"label": "Stored deal type", "text": campaign.get("collaboration_model") or "none"}],
            "group_first": {"subcategories": declared}}


def spec(campaigns: Sequence[Mapping[str, Any]], taxonomy: Mapping[str, Any], sheet_id: str, seed: str) -> dict[str, Any]:
    """The human_sheets spec of the gold brief sheet."""
    names = {t["id"]: t["name"] for t in taxonomy["terms"] if t["kind"] == "category"}
    return {"sheet_id": sheet_id, "title": "Matching v2 · gold briefs (RQ1)", "seed": seed, "how_to": HOW_TO,
            "panels": [{"title": "Guide v2.1: key rules", "lines": GUIDE_RULES}],
            "fields": fields(taxonomy), "items": [item(c, names) for c in campaigns]}


def mark_problems(marks: Mapping[str, Any], terms: Mapping[str, va.Term]) -> list[str]:
    """Problems of one item's dimension marks, as the Claude validator checks them (ids, kinds, selectability,
    limits, repeats). An unmarked dimension is not a problem here (partial exports are allowed)."""
    out = []
    for dimension, (kind, low, high) in DIMENSIONS.items():
        value = marks.get(dimension)
        if value is None or value == NOT_STATED:
            continue
        if not isinstance(value, list):
            out.append(f"{dimension}: must be not_stated or a list")
            continue
        if not low <= len(value) <= high:
            out.append(f"{dimension}: {len(value)} values, allowed {low}-{high}")
        if len(set(value)) != len(value):
            out.append(f"{dimension}: repeated value")
        for v in value:
            term = va.lookup(terms, kind, v)
            if term is None:
                out.append(f"{dimension}: unknown {kind} id {v!r}")
            elif not term.selectable:
                out.append(f"{dimension}: {v} is not selectable")
    return out


def warnings(marks: Mapping[str, Any], campaign: Mapping[str, Any], config: AnnotationConfig) -> list[str]:
    """Guide v2.1 rules the gold annotator may knowingly differ from: required language groups."""
    value = marks.get("language_groups")
    if value is None or value == NOT_STATED:
        return []
    required = va.required_groups(campaign.get("languages", []), config.language_map)
    return [f"language_groups: required group {g} not marked" for g in required if g not in value]
