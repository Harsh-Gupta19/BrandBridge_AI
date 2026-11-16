"""Mask brand and competitor names before a text is embedded (Build Manual v1.2, F5b).

A campaign vector must describe *what the campaign wants*, not *who runs it*: "Aurum Diwali
gifting box" and "Nourish Bites Diwali gifting box" should land on the same creators. So the
brand's own names and handles become ``[BRAND]`` and listed competitors become
``[COMPETITOR]``; ``@handles`` and hashtags that carry a brand token are dropped.

Pure string functions, no database.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

BRAND_TOKEN = "[BRAND]"
COMPETITOR_TOKEN = "[COMPETITOR]"

# Legal and generic suffixes that do not identify a brand on their own.
_SUFFIXES = (
    "private limited", "pvt ltd", "pvt. ltd.", "pvt. ltd", "pvt", "ltd", "limited", "llp",
    "inc", "co", "company", "india", "official", "the",
)  # fmt: skip
_HANDLE = re.compile(r"(?<!\w)@\w+")
_HASHTAG = re.compile(r"#(\w+)")
_SPACES = re.compile(r"[ \t]+")
_TOKEN_RUNS = re.compile(r"(\[(?:BRAND|COMPETITOR)\])(?:\s*\1)+")


def _clean_name(name: str) -> str:
    text = re.sub(r"[^\w\s&'.-]", " ", name).strip()
    words = [w for w in re.split(r"\s+", text) if w]
    while words and words[-1].lower().strip(".") in {s.strip(".") for s in _SUFFIXES}:
        words.pop()
    return " ".join(words)


def name_variants(names: Iterable[str | None]) -> list[str]:
    """The spellings to mask for a brand: the full name, the name without legal suffixes, and
    its first word when that word is distinctive (4+ letters, not a plain English word).

    'Alexandra Spice & Beverages Pvt Ltd' -> ['alexandra spice & beverages pvt ltd',
    'alexandra spice & beverages', 'alexandra']. Longest first, so the full name wins.
    """
    out: list[str] = []
    for raw in names:
        if not raw or not raw.strip():
            continue
        full = raw.strip()
        short = _clean_name(full)
        first = short.split(" ")[0] if short else ""
        for candidate in (full, short, first if len(first) >= 4 and first.isalpha() else ""):
            key = candidate.lower()
            if key and key not in out and key not in {s.lower() for s in _SUFFIXES}:
                out.append(key)
    return sorted(out, key=len, reverse=True)


def _pattern(variants: Iterable[str]) -> re.Pattern[str] | None:
    parts = [re.escape(v) for v in variants if v]
    if not parts:
        return None
    # Word boundaries around names; "&" and "." inside a name are escaped above. A name may
    # also appear glued to a hashtag or handle, which other rules remove first.
    return re.compile(r"(?<!\w)(?:" + "|".join(parts) + r")(?:'s)?(?!\w)", re.IGNORECASE)


def mask_names(
    text: str | None,
    *,
    brand_names: Iterable[str | None] = (),
    competitor_names: Iterable[str | None] = (),
) -> str:
    """Replace the brand's names with [BRAND] and competitors' with [COMPETITOR]; drop handles
    and brand hashtags. Whitespace is collapsed; newlines are kept."""
    if not text:
        return ""
    brand = name_variants(brand_names)
    competitors = name_variants(competitor_names)
    tokens = {v.replace(" ", "") for v in brand + competitors}

    def drop_brand_hashtag(match: re.Match[str]) -> str:
        tag = match.group(1).lower()
        return "" if any(t and t in tag for t in tokens) else match.group(1)

    out = _HANDLE.sub("", text)
    out = _HASHTAG.sub(drop_brand_hashtag, out)
    competitor_pattern = _pattern(competitors)
    if competitor_pattern is not None:
        out = competitor_pattern.sub(COMPETITOR_TOKEN, out)
    brand_pattern = _pattern(brand)
    if brand_pattern is not None:
        out = brand_pattern.sub(BRAND_TOKEN, out)
    out = _TOKEN_RUNS.sub(r"\1", out)
    out = _SPACES.sub(" ", out)
    return "\n".join(line.strip() for line in out.split("\n")).strip()
