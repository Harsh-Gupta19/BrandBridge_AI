"""The content taxonomy: one JSON file in git is the single definition.

`brandbridge_taxonomy.json` holds every term (id, kind, parent, name, definition, rules). The
`taxonomy_terms` table is a deployed copy seeded from this file by migration. Stored labels are
always term ids (snake_case). Output02/03 runtimes emit display names; `to_id` maps them once at
the boundary (see docs/taxonomy_audit/id_renames.csv).
"""

from __future__ import annotations

import json
from functools import cache, lru_cache
from pathlib import Path

PATH = Path(__file__).with_name("brandbridge_taxonomy.json")
KINDS = (
    "category",
    "subcategory",
    "subject_tag",
    "editorial_format",
    "intent",
    "commercial_intent",
    "language",
)
# Display spellings found in runtimes and older storage that are not the term's current name.
ALIASES = {
    ("commercial_intent", "Affiliate-marketplace"): "affiliate_marketplace",
    ("language", "Other Indian languages & dialects"): "other_indian_languages_and_dialects",
}


@lru_cache(maxsize=1)
def load() -> dict:
    return json.loads(PATH.read_text(encoding="utf-8"))


def version() -> str:
    return load()["taxonomy_version"]


@cache
def ids(kind: str) -> frozenset[str]:
    if kind not in KINDS:
        raise ValueError("Unknown taxonomy kind")
    return frozenset(t["id"] for t in load()["terms"] if t["kind"] == kind)


@cache
def _names(kind: str) -> dict[str, str]:
    return {t["name"]: t["id"] for t in load()["terms"] if t["kind"] == kind}


def to_id(kind: str, value: str) -> str:
    """Return the term id for an id, a display name or a known alias; reject anything else."""
    if value in ids(kind):
        return value
    term = _names(kind).get(value) or ALIASES.get((kind, value))
    if term is None:
        raise ValueError("Value is not a " + kind + " term")
    return term


def iso_codes(language_group: str) -> list[str]:
    for t in load()["terms"]:
        if t["kind"] == "language" and t["id"] == language_group:
            return list(t["rules"].get("iso_codes", []))
    raise ValueError("Unknown language group")


def seed_rows() -> list[dict]:
    """Rows for `taxonomy_terms`, in file order (sort_order is the position within a kind)."""
    data = load()
    position: dict[str, int] = {}
    rows = []
    for term in data["terms"]:
        kind = term["kind"]
        position[kind] = position.get(kind, -1) + 1
        rules = term.get("rules") or {}
        rows.append(
            {
                "taxonomy_version": data["taxonomy_version"],
                "kind": kind,
                "term_id": term["id"],
                "parent_kind": "category" if term.get("parent_id") else None,
                "parent_id": term.get("parent_id"),
                "name": term["name"],
                "definition": term.get("definition") or None,
                "iso_codes": list(rules.get("iso_codes", [])),
                "selectable": bool(rules.get("selectable", True)),
                "sort_order": position[kind],
            }
        )
    return rows
