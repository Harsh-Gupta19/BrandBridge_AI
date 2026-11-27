"""One reading of a category value, for creators, campaigns and brands.

Stored values are either taxonomy ids (new writes) or legacy strings such as ``food`` or
``fitness`` (older rows). Nothing is migrated: every read goes through ``normalise_category``,
which returns the taxonomy category (and subcategory, when there is one) through
``legacy_crosswalk.json``. Matching compares ``TaxonomyRef`` values with ``related`` and never
raw strings.

* a taxonomy category id or subcategory id is returned as it is;
* a legacy string goes through the crosswalk (case- and space-insensitive);
* ``unclear``, an unknown word or an empty value is ``None`` and never a match;
* an ambiguous legacy value (``entertainment``) comes back with ``needs_confirmation`` and its
  ``options``; with hints (a campaign's preferred categories) it is resolved, otherwise it
  matches nothing.

Writes use ``to_stored_id`` / ``to_stored_ids``: an id is kept, an unambiguous legacy value is
stored as its id, and an ambiguous or unknown value, or a word with no term of its own (pets,
sports, sustainability), raises ``TaxonomyInputError`` (HTTP 422, "pick one of ...").

The relatedness values are not here: they are ``category_relatedness`` in scoring-v1.yaml.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

from app.core import taxonomy

CROSSWALK_PATH = Path(__file__).with_name("legacy_crosswalk.json")
UNCLEAR = "unclear"
CATCH_ALL_CATEGORY = "other"
CATCH_ALL_SUBCATEGORY = "other__other_other"

UNRELATED = 0.0  # no reading on either side: never a match, whatever the config says


class TaxonomyInputError(ValueError):
    """A category value that cannot be stored: ambiguous or not in the taxonomy."""


@dataclass(frozen=True)
class TaxonomyRef:
    category_id: str
    subcategory_id: str | None = None
    legacy_value: str | None = None  # the stored word, when it was not already an id
    needs_confirmation: bool = False  # ambiguous: category_id is only the default guess
    options: tuple[str, ...] = ()
    # Where the category came from: stored | preferred | brief | majority | default.
    source: str = "stored"

    @property
    def id(self) -> str:
        """The most specific id: what a new write stores."""
        return self.subcategory_id or self.category_id

    @property
    def was_legacy(self) -> bool:
        return self.legacy_value is not None


def _fold(value: str) -> str:
    return re.sub(r"\s+", "", value).casefold()


@lru_cache(maxsize=1)
def _terms() -> tuple[dict[str, dict], dict[str, dict]]:
    categories, subcategories = {}, {}
    for term in taxonomy.load()["terms"]:
        if term["kind"] == "category":
            categories[term["id"]] = term
        elif term["kind"] == "subcategory":
            subcategories[term["id"]] = term
    return categories, subcategories


def _selectable(term: dict) -> bool:
    return bool((term.get("rules") or {}).get("selectable", True))


PREFERENCE_CROSSWALK_PATH = Path(__file__).with_name("preference_crosswalk.json")


@lru_cache(maxsize=1)
def preference_crosswalk() -> dict[str, tuple[str, ...]]:
    """accepted-category word (case-folded) -> taxonomy ids; () for a word that maps to nothing.
    Read time only (category_pref); nothing stored is changed."""
    data = json.loads(PREFERENCE_CROSSWALK_PATH.read_text(encoding="utf-8"))
    return {_fold(word): tuple(entry.get("taxonomy_ids") or ())
            for word, entry in data["accepted_to_taxonomy"].items()}


def preference_refs(words: Iterable[str]) -> tuple[list[TaxonomyRef], list[str]]:
    """Her accepted-category words as taxonomy readings, and the words that do not map cleanly
    (not in the crosswalk, or listed with no taxonomy id). A word that is already a taxonomy
    category or an older category word is read directly."""
    table = preference_crosswalk()
    refs: list[TaxonomyRef] = []
    unmapped: list[str] = []
    for word in words:
        if not word or not str(word).strip():
            continue
        ids = table.get(_fold(word))
        if ids is None:
            direct = normalise_category(word)
            if direct is not None and not direct.needs_confirmation:
                refs.append(direct)
            else:
                unmapped.append(word)
            continue
        found = [r for r in (normalise_category(i) for i in ids) if r is not None]
        if found:
            refs.extend(found)
        else:
            unmapped.append(word)
    return refs, unmapped


@lru_cache(maxsize=1)
def crosswalk() -> dict:
    return json.loads(CROSSWALK_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _legacy() -> dict[str, tuple[str, dict]]:
    return {_fold(word): (word, entry) for word, entry in crosswalk()["legacy_to_taxonomy"].items()}


def category_ids() -> tuple[str, ...]:
    """Selectable category ids, in taxonomy order (never ``unclear``)."""
    return tuple(i for i, t in _terms()[0].items() if _selectable(t) and i != UNCLEAR)


def subcategory_ids(category_id: str | None = None) -> tuple[str, ...]:
    return tuple(
        i for i, t in _terms()[1].items()
        if _selectable(t) and (category_id is None or t["parent_id"] == category_id)
    )


def display_name(term_id: str) -> str:
    """"Food & cooking" or "Food & cooking / Recipes"; the id itself when it is not a term."""
    categories, subcategories = _terms()
    if term_id in categories:
        return categories[term_id]["name"]
    if term_id in subcategories:
        sub = subcategories[term_id]
        return f"{categories[sub['parent_id']]['name']} / {sub['name']}"
    return term_id


def _from_id(value: str) -> TaxonomyRef | None:
    categories, subcategories = _terms()
    key = value.strip().lower()
    if key in categories:
        return TaxonomyRef(key) if key != UNCLEAR and _selectable(categories[key]) else None
    if key in subcategories and _selectable(subcategories[key]):
        parent = subcategories[key]["parent_id"]
        return TaxonomyRef(parent, key) if parent != UNCLEAR else None
    return None


def _resolve(options: Sequence[str], hints: Iterable[object]) -> str | None:
    """The option most of the hints point at; ties go to the earlier option."""
    counts = Counter()
    for hint in hints:
        ref = hint if isinstance(hint, TaxonomyRef) else normalise_category(hint)
        if ref is not None and not ref.needs_confirmation and ref.category_id in options:
            counts[ref.category_id] += 1
    if not counts:
        return None
    best = max(counts.values())
    return next(o for o in options if counts[o] == best)


def normalise_category(value: object, hints: Iterable[object] = ()) -> TaxonomyRef | None:
    """The taxonomy reading of one stored or submitted value; ``None`` when it has none.

    ``hints`` (other category values of the same campaign) resolve an ambiguous legacy value.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    ref = _from_id(value)
    if ref is not None:
        return ref
    if value.strip().lower() in _terms()[0] or value.strip().lower() in _terms()[1]:
        return None  # a term that is not selectable (unclear)
    found = _legacy().get(_fold(value))
    if found is None:
        return None
    word, entry = found
    if entry.get("needs_confirmation"):
        options = tuple(entry.get("options") or ())
        resolved = _resolve(options, hints)
        if resolved is not None:
            return TaxonomyRef(resolved, None, word, source="preferred")
        return TaxonomyRef(entry["category_id"], entry.get("subcategory_id"), word, True, options)
    return TaxonomyRef(entry["category_id"], entry.get("subcategory_id"), word)


def normalise_categories(values: Iterable[object] | None,
                         hints: Iterable[object] = ()) -> list[TaxonomyRef]:
    """Every value that has a reading, in order, without repeats of the same id."""
    refs: list[TaxonomyRef] = []
    hints = list(hints)
    for value in values or ():
        ref = normalise_category(value, hints)
        if ref is not None and ref.id not in {r.id for r in refs}:
            refs.append(ref)
    return refs


def resolve_vertical(vertical: object, campaign_refs: Iterable[TaxonomyRef | None]) -> TaxonomyRef | None:
    """A brand's vertical. An ambiguous one becomes the majority of its campaigns' resolved
    categories, else the crosswalk default (film_and_tv), marked ``source = "default"``."""
    ref = normalise_category(vertical)
    if ref is None or not ref.needs_confirmation:
        return ref
    resolved = _resolve(ref.options, [r for r in campaign_refs if r is not None])
    if resolved:
        return TaxonomyRef(resolved, None, ref.legacy_value, source="majority")
    return TaxonomyRef(ref.category_id, None, ref.legacy_value, source="default")


@lru_cache(maxsize=1)
def _relatedness():
    # Imported here: the config loader imports the campaign schema, which imports this module.
    from app.core.matching.config import load_matching_config

    return load_matching_config().scoring.category_relatedness


def related(a: TaxonomyRef | object, b: TaxonomyRef | object) -> float:
    """How close two category values are, from scoring-v1.yaml ``category_relatedness``:
    the same category or subcategory, two subcategories of one category, or otherwise."""
    values = _relatedness()
    ra = a if isinstance(a, TaxonomyRef) else normalise_category(a)
    rb = b if isinstance(b, TaxonomyRef) else normalise_category(b)
    if ra is None or rb is None or ra.needs_confirmation or rb.needs_confirmation:
        return UNRELATED
    if ra.category_id != rb.category_id:
        return values.otherwise
    if ra.category_id == CATCH_ALL_CATEGORY:
        # "Other" holds unrelated things: only the same named subcategory counts.
        if ra.subcategory_id is None or ra.subcategory_id != rb.subcategory_id:
            return values.otherwise
        if ra.subcategory_id == CATCH_ALL_SUBCATEGORY:
            same_word = ra.legacy_value and rb.legacy_value and (
                _fold(ra.legacy_value) == _fold(rb.legacy_value))
            return values.same_subcategory if same_word else values.otherwise
        return values.same_subcategory
    if ra.subcategory_id and rb.subcategory_id and ra.subcategory_id != rb.subcategory_id:
        return values.sibling_subcategories
    if ra.subcategory_id and rb.subcategory_id:
        return values.same_subcategory
    return values.same_category


def best_related(wanted: Iterable[TaxonomyRef], made: Iterable[TaxonomyRef]) -> float:
    """The closest pair between two lists (0 when either is empty)."""
    made = list(made)
    return max((related(w, m) for w in wanted for m in made), default=UNRELATED)


# ---- writes ---------------------------------------------------------------------------------


def write_options(value: object) -> tuple[str, ...]:
    """Ids to offer when an older word may no longer be written (pets, sports, sustainability)."""
    if not isinstance(value, str) or _from_id(value) is not None:
        return ()
    found = _legacy().get(_fold(value))
    return tuple(found[1].get("write_options") or ()) if found else ()


def to_stored_id(value: str, *, what: str = "category",
                 level: Literal["any", "category"] = "any") -> str:
    """The id a new write stores for ``value``. ``level="category"`` drops the subcategory
    (brand vertical). Raises TaxonomyInputError for an ambiguous or unknown value."""
    ref = normalise_category(value)
    if ref is None:
        raise TaxonomyInputError(f"{value!r} is not a {what} we know. Pick one from the list.")
    if ref.needs_confirmation:
        names = ", ".join(display_name(o) for o in ref.options)
        raise TaxonomyInputError(f"{value!r} is too broad for a {what}: pick one of {names}.")
    suggestions = write_options(value)
    if suggestions:
        names = ", ".join(display_name(o) for o in suggestions)
        raise TaxonomyInputError(f"{value!r} has no {what} of its own: pick one of {names}.")
    return ref.category_id if level == "category" else ref.id


def to_stored_ids(values: Iterable[str], *, what: str = "category") -> list[str]:
    stored: list[str] = []
    for value in values:
        if isinstance(value, str) and not value.strip():
            continue
        term_id = to_stored_id(value, what=what)
        if term_id not in stored:
            stored.append(term_id)
    return stored


def legacy_rows() -> list[dict]:
    """The crosswalk in the GET /taxonomy shape, so pickers can show an older stored value."""
    rows = []
    for word, entry in crosswalk()["legacy_to_taxonomy"].items():
        ambiguous = bool(entry.get("needs_confirmation"))
        rows.append({
            "legacy_value": word,
            "category_id": None if ambiguous else entry["category_id"],
            "subcategory_id": None if ambiguous else entry.get("subcategory_id"),
            "needs_confirmation": ambiguous,
            "options": list(entry.get("options") or []),
            "write_options": list(entry.get("write_options") or []),
        })
    return rows
