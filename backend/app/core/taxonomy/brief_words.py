"""Words in a campaign brief -> taxonomy ids, with the words they came from.

Three sources, all data files (no model):

* an explicit synonym list, ``brief_synonyms.json`` (strong);
* the category and subcategory names of the taxonomy (strong);
* the ``subject_tags`` patterns of the taxonomy (detail only).

Subject-tag patterns were written for post captions, so many are everyday words in a brief
("budget", "market", "English"). A tag therefore never opens a category: it only adds detail
to a category the brief already names through a synonym or a taxonomy name.

``read_categories`` returns one match per category, most specific first seen, in the order the
words appear, so D08 can show: we read "millet snacks" -> Food & cooking.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from app.core import taxonomy
from app.core.taxonomy import normalise

SYNONYMS_PATH = Path(__file__).with_name("brief_synonyms.json")
MAX_CATEGORIES = 4


@dataclass
class CategoryMatch:
    category_id: str
    subcategory_id: str | None = None
    subject_tag_ids: list[str] = field(default_factory=list)
    words: list[str] = field(default_factory=list)  # as written in the brief
    position: int = 0

    @property
    def id(self) -> str:
        return self.subcategory_id or self.category_id

    @property
    def label(self) -> str:
        return normalise.display_name(self.id)


@lru_cache(maxsize=1)
def synonyms() -> dict:
    return json.loads(SYNONYMS_PATH.read_text(encoding="utf-8"))


def _phrase(words: str) -> str:
    """A whole-word pattern for a name or synonym: "&" also matches "and"; plural s allowed."""
    parts = [re.escape(p) for p in re.split(r"\s+", words.strip())]
    body = r"[\s-]+".join(r"(?:&|and)" if p in (r"\&", "and") else p for p in parts)
    return rf"(?<![\w]){body}(?:e?s)?(?![\w])"


@lru_cache(maxsize=1)
def _strong() -> tuple[tuple[re.Pattern[str], str, str | None], ...]:
    rules: list[tuple[re.Pattern[str], str, str | None]] = []
    for entry in synonyms()["synonyms"]:
        pattern = "|".join(_phrase(w) for w in sorted(entry["words"], key=len, reverse=True))
        rules.append((re.compile(pattern, re.I), entry["category_id"], entry.get("subcategory_id")))
    for term in taxonomy.load()["terms"]:
        selectable = (term.get("rules") or {}).get("selectable", True)
        if not selectable or term["id"] == normalise.UNCLEAR or term["id"] == "other":
            continue
        if term["kind"] == "category":
            rules.append((re.compile(_phrase(term["name"]), re.I), term["id"], None))
        elif term["kind"] == "subcategory" and ": other" not in term["name"]:
            rules.append((re.compile(_phrase(term["name"]), re.I), term["parent_id"], term["id"]))
    return tuple(rules)


@lru_cache(maxsize=1)
def _tags() -> tuple[tuple[re.Pattern[str], str, str], ...]:
    rules = []
    for term in taxonomy.load()["terms"]:
        regex = (term.get("rules") or {}).get("regex")
        if term["kind"] == "subject_tag" and regex and term.get("parent_id"):
            # Patterns anchored with ^...$ describe a whole label, never a word inside a brief.
            parts = [p for p in regex.split("|") if not p.startswith("^")]
            if parts:
                pattern = re.compile(r"(?<![\w])(?:" + "|".join(parts) + r")", re.I)
                rules.append((pattern, term["parent_id"], term["id"]))
    return tuple(rules)


def read_categories(text: str, *, limit: int = MAX_CATEGORIES) -> list[CategoryMatch]:
    """The categories a brief names, in the order their words appear."""
    found: dict[str, CategoryMatch] = {}

    def note(category_id: str, subcategory_id: str | None, match: re.Match[str]) -> None:
        entry = found.setdefault(category_id, CategoryMatch(category_id, position=match.start()))
        entry.position = min(entry.position, match.start())
        if subcategory_id and entry.subcategory_id is None:
            entry.subcategory_id = subcategory_id
        word = match[0].strip()
        if word.casefold() not in {w.casefold() for w in entry.words}:
            entry.words.append(word)

    for pattern, category_id, subcategory_id in _strong():
        for match in pattern.finditer(text):
            note(category_id, subcategory_id, match)

    for pattern, category_id, tag_id in _tags():
        entry = found.get(category_id)
        if entry is not None and tag_id not in entry.subject_tag_ids and pattern.search(text):
            entry.subject_tag_ids.append(tag_id)

    return sorted(found.values(), key=lambda m: m.position)[:limit]


def product_categories(product_category: str | None) -> list[str]:
    """Taxonomy ids for a brand product's category, when the brief names no category."""
    if not product_category:
        return []
    return list(synonyms()["product_category_to_category"].get(product_category.strip().lower(), []))
