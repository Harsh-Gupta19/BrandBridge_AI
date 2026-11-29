"""Text normalisation for preprocess_v2 (pure, deterministic).

Reuses Output01's span-aware regexes and emoji helpers from the frozen experiments package
(unchanged): URL, EMOJI, collapse_emoji, replace_spans. HANDLE and HASHTAG are stricter here
(see below).
"""

import unicodedata

import regex

from app.ml.inference.repository_path import ensure_experiments_importable

ensure_experiments_importable()
from experiments.output_01.portable.brandbridge_output01.preprocessing import (  # noqa: E402
    EMOJI,
    URL,
    collapse_emoji,
    replace_spans,
)

__all__ = [
    "EMOJI",
    "HANDLE",
    "HASHTAG",
    "URL",
    "collapse_emoji",
    "has_letters",
    "normalise",
    "replace_spans",
    "split_lines",
]

# Zero-width and bidi controls. ZWJ/ZWNJ (U+200D/U+200C) are kept: Indic scripts and emoji
# sequences need them.
INVISIBLE = regex.compile(r"[​⁠﻿᠎‎‏‪-‮⁦-⁩]")
CONTROL = regex.compile(r"[\p{Cc}--[\n]]", flags=regex.V1)
SPACES = regex.compile(r"[^\S\n]+")
REPEATED_PUNCT = regex.compile(r"([!?,;:~*=_\-•|·])\1+")
LONG_DOTS = regex.compile(r"\.{4,}")
LETTER = regex.compile(r"\p{L}")

# Stricter than Output01's HASHTAG: the first character must be a letter or digit (so the keycap
# emoji "#️⃣" is not a tag); letters, combining marks (Devanagari matras, viramas), digits, "_" and
# ZWNJ/ZWJ continue the tag.
TAG_CHARS = r"[\p{L}\p{N}][\p{L}\p{M}\p{N}_\u200c\u200d]*"
HASHTAG = regex.compile(r"#(" + TAG_CHARS + r")")

# Stricter than Output01's HANDLE (which skips an "@" glued to a letter, e.g. "word@name" or
# "@a@b"): every email address, then every "@" + handle characters, wherever it appears.
EMAIL = regex.compile(r"[\p{L}\p{N}._%+-]+@[\p{L}\p{N}-]+(?:\.[\p{L}\p{N}-]+)+")
HANDLE = regex.compile(r"(?:" + EMAIL.pattern + r")|@[\p{L}\p{M}\p{N}_]+(?:\.[\p{L}\p{M}\p{N}_]+)*")


def normalise(text: str | None) -> str:
    """NFC; drop invisible and control characters; collapse spaces, punctuation and emoji runs.

    Case, numbers and line breaks are kept (line rules need the lines).
    """
    text = unicodedata.normalize("NFC", text or "")
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    text = INVISIBLE.sub("", text)
    text = CONTROL.sub("", text)
    text = REPEATED_PUNCT.sub(r"\1", text)
    text = LONG_DOTS.sub("...", text)
    text = collapse_emoji(text)
    lines = [SPACES.sub(" ", line).strip() for line in text.split("\n")]
    return "\n".join(lines).strip("\n")


def split_lines(text: str) -> list[str]:
    """Non-empty lines of normalised text."""
    return [line for line in text.split("\n") if line.strip()]


def has_letters(text: str) -> bool:
    return bool(LETTER.search(text))
