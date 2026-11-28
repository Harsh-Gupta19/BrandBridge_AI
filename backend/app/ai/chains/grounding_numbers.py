"""Numbers in model text must come from the facts the model was given.

A chain writes words around stored numbers (scores, prices, followers, dates); it never makes one
up. ``ungrounded_numbers(text, facts)`` lists the numbers in ``text`` that do not appear in
``facts``; a non-empty list means the caller drops the model text and uses its template.

"₹1,20,000", "120000" and "1.2 lakh" are not treated as the same number: the prompt asks the model
to copy numbers exactly as written in the facts, and anything else is rejected.
"""

from __future__ import annotations

import re

# A number: digits with optional thousands separators (Indian or Western) and decimals.
NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")


def _normalise(token: str) -> str:
    value = token.replace(",", "").rstrip(".")
    if "." in value:
        value = value.rstrip("0").rstrip(".")
    return value.lstrip("0") or "0"


def numbers_in(text: str) -> set[str]:
    return {_normalise(m.group(0)) for m in NUMBER.finditer(text or "")}


def ungrounded_numbers(text: str, facts: str) -> list[str]:
    allowed = numbers_in(facts)
    return sorted(n for n in numbers_in(text) if n not in allowed)
