"""Minimal Unicode cleaning and dependency-free word/emoji tokenisation."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from sklearn.base import BaseEstimator, TransformerMixin

URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
MENTION = re.compile(r"(?<![\w@])@[\w.]+", re.UNICODE)


def clean_caption(text: str) -> str:
    """NFC, URL/mention placeholders and collapsed whitespace; retain all scripts."""
    text = unicodedata.normalize("NFC", text)
    text = URL.sub(" BBURL ", text)
    text = MENTION.sub(" BBMENTION ", text)
    return " ".join(text.split())


def _emoji_start(char: str) -> bool:
    n = ord(char)
    return 0x1F000 <= n <= 0x1FAFF or 0x2600 <= n <= 0x27BF or char in "©®™"


def unicode_tokens(text: str, *, include_emoji: bool = True) -> list[str]:
    """Keep letters/numbers plus combining marks, hashtags, and practical emoji clusters.

    Handles skin tones, variation selectors, ZWJ sequences, flag pairs and keycaps.
    This is a conservative range-based tokenizer, not a complete Unicode grapheme or
    emoji-property implementation. Arbitrary punctuation never becomes a word token.
    """
    tokens: list[str] = []
    i = 0
    while i < len(text):
        start = i
        char = text[i]
        if _emoji_start(char):
            i += 1
            if 0x1F1E6 <= ord(char) <= 0x1F1FF:
                if i < len(text) and 0x1F1E6 <= ord(text[i]) <= 0x1F1FF:
                    i += 1
            else:
                while i < len(text):
                    if text[i] in "\ufe0f\ufe0e" or 0x1F3FB <= ord(text[i]) <= 0x1F3FF:
                        i += 1
                    elif text[i] == "\u200d" and i + 1 < len(text) and _emoji_start(text[i + 1]):
                        i += 2
                    else:
                        break
            if include_emoji:
                tokens.append(text[start:i])
        elif char in "#*0123456789" and re.match(r"[#*0-9]\ufe0f?\u20e3", text[i:]):
            match = re.match(r"[#*0-9]\ufe0f?\u20e3", text[i:])
            i += len(match.group())
            if include_emoji:
                tokens.append(text[start:i])
        elif char.isalnum() or (char == "#" and i + 1 < len(text) and text[i + 1].isalnum()):
            i += 1
            while i < len(text) and (
                text[i].isalnum() or unicodedata.category(text[i]).startswith("M") or text[i] == "_"
            ):
                i += 1
            tokens.append(text[start:i])
        else:
            i += 1
    return tokens


class CaptionCleaner(TransformerMixin, BaseEstimator):
    """Pickle-safe shared cleaning stage; lowercasing remains a feature setting."""

    def fit(self, captions: Iterable[str], y: object = None) -> CaptionCleaner:
        return self

    def transform(self, captions: Iterable[str]) -> list[str]:
        return [clean_caption(caption) for caption in captions]


class WordTokenizer:
    def __init__(self, include_emoji: bool = True):
        self.include_emoji = include_emoji

    def __call__(self, text: str) -> list[str]:
        return unicode_tokens(text, include_emoji=self.include_emoji)
