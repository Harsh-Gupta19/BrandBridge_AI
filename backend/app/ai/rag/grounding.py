"""Grounding checks on a generated answer (docs/rag/README.md §4). Pure; no model.

``check(answer, citations, chunks, status)`` returns violations:

    UNKNOWN_CITATION     a cited id that isn't one of the excerpts sent to the model
    NO_CITATION          an ANSWERED reply that cites nothing
    NUMBER_NOT_IN_CITED  a number in an ANSWERED reply that no cited excerpt contains

Numbers are compared by value after normalising: ₹ / Rs / INR, Western and Indian comma
grouping (1,299 and 1,29,900), decimals (499.00 = 499), percentages, both ends of a range
("2-3", "2–3", "2 to 3"), lakh / crore / k multipliers, Devanagari digits, and units, which
are ignored (100 ml, 40 g, SPF 50, 7 days). A number that appears only in the question
gets no special pass: if the answer asserts it, it must be in a cited excerpt.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
CITATION_TOKEN = re.compile(r"\[?\bc\d+\b\]?", re.IGNORECASE)
UUID_LIKE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
                       re.IGNORECASE)
# A number with optional thousands grouping and decimals, then an optional multiplier word.
NUMBER = re.compile(
    r"(?<![\d.])(\d+(?:,\d+)*(?:\.\d+)?)(?:\s*(lakhs?|lacs?|crores?|cr|k)\b)?",
    re.IGNORECASE,
)
WESTERN_GROUPS = re.compile(r"^\d{1,3}(?:,\d{3})+$")
INDIAN_GROUPS = re.compile(r"^\d{1,2}(?:,\d{2})*,\d{3}$")
MULTIPLIERS = {"lakh": 100_000, "lakhs": 100_000, "lac": 100_000, "lacs": 100_000,
               "crore": 10_000_000, "crores": 10_000_000, "cr": 10_000_000, "k": 1_000}


@dataclass(frozen=True)
class Violation:
    code: str
    detail: str = ""


def _canonical(value: Decimal) -> str:
    normalised = value.normalize()
    return format(normalised, "f") if normalised == normalised.to_integral() else str(normalised)


def numbers(text: str) -> set[str]:
    """Canonical values of the numbers in ``text`` (see the module docstring)."""
    text = text.translate(DEVANAGARI_DIGITS)
    text = UUID_LIKE.sub(" ", CITATION_TOKEN.sub(" ", text))
    found: set[str] = set()
    for match in NUMBER.finditer(text):
        raw, word = match.group(1), (match.group(2) or "").lower()
        integer = raw.split(".")[0]
        if "," in integer and not (WESTERN_GROUPS.match(integer) or INDIAN_GROUPS.match(integer)):
            parts = raw.split(",")  # "1,2,3": a list, not grouping
        else:
            parts = [raw.replace(",", "")]
        for part in parts:
            try:
                value = Decimal(part)
            except InvalidOperation:
                continue
            if word in MULTIPLIERS and len(parts) == 1:
                value *= MULTIPLIERS[word]
            found.add(_canonical(value))
    return found


def check(answer: str, citations: list[str], chunks: dict[str, str],
          status: str = "ANSWERED") -> list[Violation]:
    """``chunks``: excerpt id ("c1") -> text, for the excerpts sent to the model."""
    violations: list[Violation] = []
    known = {cid.lower(): text for cid, text in chunks.items()}
    cited = [c.strip().lower() for c in citations]
    for cid in cited:
        if cid not in known:
            violations.append(Violation("UNKNOWN_CITATION", cid))
    if status != "ANSWERED":
        return violations
    valid = [cid for cid in cited if cid in known]
    if not valid:
        violations.append(Violation("NO_CITATION"))
        return violations
    allowed: set[str] = set()
    for cid in valid:
        allowed |= numbers(known[cid])
    for value in sorted(numbers(answer) - allowed):
        violations.append(Violation("NUMBER_NOT_IN_CITED", value))
    return violations


# ---- Evidence quotes (run 3, FIX 2; knowledge_answer_v2) -----------------------------------
# An ANSWERED reply must carry at least one evidence quote, and every quote must appear word
# for word in one of the CITED excerpts. Compared after a light normalisation only: case,
# whitespace, curly quotes / apostrophes, dashes and list bullets; an ellipsis splits a quote
# into parts that must each be found. No fuzzy matching: a reworded or translated quote fails.

_QUOTES = str.maketrans({"‘": "'", "’": "'", "‚": "'", "“": '"', "”": '"', "„": '"',
                         "–": "-", "—": "-", "‑": "-", "•": " ", "·": " "})
_ELLIPSIS = re.compile(r"\.{3,}|…")
_EDGE = " \t\n\"'.,;:!?।-"


def _norm(text: str) -> str:
    return " ".join(text.translate(_QUOTES).casefold().split())


def evidence_violations(quotes: list[str], citations: list[str],
                        chunks: dict[str, str]) -> list[Violation]:
    """Violations for an ANSWERED reply's evidence quotes: NO_EVIDENCE (no usable quote) or
    QUOTE_NOT_IN_CITED (a quote, or a part of one around an ellipsis, found in no cited
    excerpt). ``chunks``: excerpt id -> text, as for ``check``."""
    known = {cid.lower(): _norm(text) for cid, text in chunks.items()}
    cited = [known[c.strip().lower()] for c in citations if c.strip().lower() in known]
    parts = [p.strip(_EDGE) for q in quotes for p in _ELLIPSIS.split(_norm(q))]
    parts = [p for p in parts if p]
    if not parts:
        return [Violation("NO_EVIDENCE")]
    return [Violation("QUOTE_NOT_IN_CITED", p[:60]) for p in parts
            if not any(p in text for text in cited)]
