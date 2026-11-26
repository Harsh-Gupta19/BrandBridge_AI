"""Hashtags: extract and merge, classify disclosure -> generic -> content (pure).

Stored tags that are cut-off prefixes of a caption tag are dropped (counted).

Inline vs trailing follows Output01: a hashtag before the last real word of the text is inline
(it stays in the sentence as words, without "#"); after it, or only in the stored list, trailing.
Disclosure tags are never dropped; generic tags are dropped from the model text (counted);
trailing disclosure and content tags form the Tags section.
"""

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import regex

from app.ml.training.content_understanding.preprocess.text import (
    HASHTAG,
    TAG_CHARS,
    URL,
    replace_spans,
)

WORD = regex.compile(r"[\p{L}\p{M}\p{N}_]+")
TAG_OK = regex.compile(TAG_CHARS)

DISCLOSURE, GENERIC, CONTENT = "disclosure", "generic", "content"


def norm_tag(tag: str) -> str:
    return unicodedata.normalize("NFC", tag.lstrip("#")).lower()


@dataclass
class TagSet:
    ordered: list[str] = field(default_factory=list)  # normalised, unique, caption order first
    original: dict[str, str] = field(default_factory=dict)  # normalised -> first original form
    classes: dict[str, str] = field(default_factory=dict)
    inline_spans: list[tuple[int, int, str]] = field(default_factory=list)  # in the text
    trailing: list[str] = field(default_factory=list)  # normalised, order kept
    stored_truncated: int = 0  # stored tags dropped as cut-off prefixes of a caption tag


class HashtagClassifier:
    def __init__(
        self, output01_asset: dict[str, Any], cfg: dict[str, Any], generic_extra: Iterable[str] = ()
    ) -> None:
        self.disclosure_re = regex.compile(output01_asset["patterns"]["DISCLOSURE"])
        self.disclosure_extra = {t.lower() for t in cfg["disclosure_hashtags_extra"]}
        self.generic = {t.lower() for t in output01_asset["reach_list"]}
        self.generic |= {t.lower() for t in cfg["generic_seed_extra"]}
        self.generic |= {t.lower() for t in generic_extra}

    def classify(self, tag: str) -> str:
        if tag in self.disclosure_extra or self.disclosure_re.search(tag):
            return DISCLOSURE
        if tag in self.generic:
            return GENERIC
        return CONTENT


def extract(text: str, stored: list[str] | None, classifier: HashtagClassifier) -> TagSet:
    """Hashtags of `text` (outside URLs) merged with the stored list; inline vs trailing."""
    url_spans = [(m.start(), m.end()) for m in URL.finditer(text)]
    found = [m for m in HASHTAG.finditer(text) if not any(a <= m.start() < b for a, b in url_spans)]
    ts = TagSet()
    caption_tags = [norm_tag(m[1]) for m in found]
    for i, raw in enumerate([m[1] for m in found] + list(stored or [])):
        if not isinstance(raw, str):
            continue
        tag = norm_tag(raw)
        if not tag or not TAG_OK.fullmatch(tag) or tag in ts.classes:
            continue
        if i >= len(found) and any(t != tag and t.startswith(tag) for t in caption_tags):
            # Platform-stored lists cut Devanagari tags at the first vowel sign ("#महाकाल" ->
            # "मह"); such a prefix of a caption tag is a fragment, not a tag.
            ts.stored_truncated += 1
            continue
        ts.ordered.append(tag)
        ts.original[tag] = raw.lstrip("#")
        ts.classes[tag] = classifier.classify(tag)
    blanked = replace_spans(
        text, [(m.start(), m.end(), " " * (m.end() - m.start())) for m in found]
    )
    blanked = replace_spans(blanked, [(a, b, " " * (b - a)) for a, b in url_spans])
    words = list(WORD.finditer(blanked))
    last_word_end = words[-1].end() if words else 0
    in_caption = set()
    for m in found:
        tag = norm_tag(m[1])
        in_caption.add(tag)
        if m.start() < last_word_end:
            ts.inline_spans.append((m.start(), m.end(), tag))
        elif tag not in ts.trailing:
            ts.trailing.append(tag)
    inline = {t for _, _, t in ts.inline_spans}
    for tag in ts.ordered:  # stored-only tags are trailing
        if tag not in in_caption and tag not in ts.trailing and tag not in inline:
            ts.trailing.append(tag)
    return ts
