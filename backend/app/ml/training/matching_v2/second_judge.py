"""The second, cross-family judge (N09): the paste-in file and the check of its answers. Pure.

The file holds the public rubric only (never the private worked examples) and the check cards exactly as the Claude
judge saw them, under the rating page's opaque keys and in its seeded order. The answer is a JSON list of
{key, brand, creator, unsure, reason}; it is validated against the sheet's keys, all or nothing.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

ANSWER_KEYS = {"key", "brand", "creator", "unsure", "reason"}
REASON_MAX = 300

INSTRUCTIONS = """You are rating how well campaigns and creators fit, for a research experiment. Below are the rating
rules, then {n} cards. Each card has a key (like {first}), a CAMPAIGN part and a CREATOR part.

RUBRIC
- Brand side: "Would this brand want this creator for this campaign?" 0 No, 1 Weak, 2 Good, 3 Excellent.
- Creator side: "Would this creator accept this campaign?" 0 Refuse, 1 Unlikely, 2 Likely, 3 Would jump at it.

HOW TO RATE
- Read the whole card on both sides and weigh everything it shows, as a person in that role would. No single fact
  decides a rating on its own; let the overall picture decide.
- Rate the two sides independently: the brand side is the brand's view, the creator side is the creator's view.
- Rate only what the card shows; do not guess facts that are not on it. Typos and informal writing in a brief are
  normal and say nothing about fit.
- Use the whole scale. A rating is about this pair only, not the campaign or the creator alone.
- Set "unsure" to true when the card does not give enough to rate with confidence; still give both ratings.
- Judge each card on its own.

ANSWER FORMAT
Answer with one JSON list and nothing else: one object per card, every card once, in any order:
[{{"key": "{first}", "brand": 2, "creator": 1, "unsure": false, "reason": "Brand: ... Creator: ..."}}]
Keys exactly key, brand (integer 0-3), creator (integer 0-3), unsure (true or false), reason (one line, at most
{reason_max} characters, no @handles, URLs, emails or names of people).
"""


def export_text(items: Sequence[tuple[str, Mapping[str, str]]], part: tuple[int, int] | None = None) -> str:
    """The paste-in text for (key, card) items; `part` = (i, of) adds a part note."""
    keys = [k for k, _ in items]
    head = INSTRUCTIONS.format(n=len(items), first=keys[0], reason_max=REASON_MAX)
    if part:
        head += (f"\nThis is part {part[0]} of {part[1]}: it holds {len(items)} cards ({keys[0]} to {keys[-1]}). "
                 "Answer for these cards only.\n")
    cards = [f"=== {k}\nCAMPAIGN\n{c['campaign']}\n\nCREATOR\n{c['creator']}\n" for k, c in items]
    return head + "\nCARDS\n\n" + "\n".join(cards)


def parse_answer(raw: str) -> Any:
    """The JSON list in an answer; a surrounding code fence or text before / after the list is ignored."""
    start, end = raw.find("["), raw.rfind("]")
    if start < 0 or end < start:
        raise ValueError("no JSON list found")
    return json.loads(raw[start:end + 1])


def from_page_export(export: Mapping[str, Any]) -> list[dict[str, Any]]:
    """A Rule H page export of the check sheet as answer items (unsure from the unsure box, reason from the note)."""
    out = []
    for key in sorted(export.get("items") or {}):
        marks = (export["items"][key] or {}).get("marks") or {}
        out.append({"key": key, "brand": marks.get("brand_rating"), "creator": marks.get("creator_rating"),
                    "unsure": "unsure" in (marks.get("unsure") or []), "reason": marks.get("note") or ""})
    return out


def detect(doc: Any) -> str:
    """'page_export' for a Rule H page export, 'answer_list' for the paste-in answer format, else 'unknown'."""
    if isinstance(doc, Mapping) and "sheet_id" in doc and isinstance(doc.get("items"), Mapping):
        return "page_export"
    if isinstance(doc, list):
        return "answer_list"
    return "unknown"


def coverage_problems(items: Sequence[Mapping[str, Any]], sheet_keys: set[str]) -> list[str]:
    """A complete answer: every sheet key exactly once."""
    keys = [it.get("key") for it in items if isinstance(it, Mapping)]
    missing = sorted(sheet_keys - set(keys))
    return [f"{len(missing)} keys missing (first: {missing[:5]})"] if missing else []


def answer_problems(items: Any, sheet_keys: set[str], done: set[str], require_reason: bool = True) -> list[str]:
    """Every reason the answer is refused (empty: accepted)."""
    if not isinstance(items, list) or not items:
        return ["the answer must be a non-empty JSON list"]
    errors, seen = [], set()
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            errors.append(f"item {i}: not an object")
            continue
        key = it.get("key")
        where = str(key or f"item {i}")
        if set(it) != ANSWER_KEYS:
            errors.append(f"{where}: keys must be exactly {sorted(ANSWER_KEYS)}")
        if key not in sheet_keys:
            errors.append(f"{where}: not a key of the check sheet")
        elif key in done:
            errors.append(f"{where}: already imported for this model")
        if key in seen:
            errors.append(f"{where}: twice in this answer")
        seen.add(key)
        for side in ("brand", "creator"):
            v = it.get(side)
            if not (isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 3):
                errors.append(f"{where}: {side} must be an integer 0-3")
        if not isinstance(it.get("unsure"), bool):
            errors.append(f"{where}: unsure must be true or false")
        reason = it.get("reason")
        if not isinstance(reason, str) or (require_reason and not reason.strip()):
            errors.append(f"{where}: reason missing")
        elif len(reason) > REASON_MAX:
            errors.append(f"{where}: reason longer than {REASON_MAX} characters")
    return errors
