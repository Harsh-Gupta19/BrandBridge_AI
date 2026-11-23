"""RAG extraction: PDF or text guideline -> pages with cleaned text and detected headings.

Returns plain data (``ExtractedDoc``); never touches the database. Never logs document
text, only counts.

pypdf gives no font information, so headings are detected from the text alone: a short
line (<= 8 words, <= 60 chars, not ending in '.', not the document title) that is followed
by body text, a bullet or another short label (not a value such as "₹510" or "100 ml"),
and is Title Case, ALL CAPS, sentence case, ends with ':' or looks like a numbered section
("2. Usage"). Sentence case is optional (``sentence_case_headings``); its default is the
RAG_SENTENCE_CASE_HEADINGS setting (false), so every caller chunks the same way. Names in
``KNOWN_SECTIONS`` would be headings in any case; the set is empty (see its comment).

Lines that only carry an internal ID (a bare UUID, or "Product ID" followed by one) are
dropped; brand name, price and category lines are kept.
"""

from __future__ import annotations

import io
import logging
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

MIN_TEXT_CHARS = 20
REPEAT_SHARE = 0.5  # a line on more than half of the pages is a header or footer
MAX_HEADING_WORDS = 8
MAX_HEADING_CHARS = 60
BULLETS = "•●▪◦‣∙·-–*"
SMALL_WORDS = {"a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the",
               "to", "with", "vs", "via", "per"}
# "2. Usage" or "2.1 Usage"; a bare "1 Cleanse" is a numbered step, not a section.
NUMBERED_SECTION = re.compile(r"^\d+\.(\d+\.?)*\s+\S")
MARKDOWN_HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*$")
SENTENCE_END = re.compile(r"[.!?…]$")
# Section names that are always headings, whatever their case (compared casefolded).
# Empty by decision (docs/rag/README.md §14, F3.2, dev only): the product-sheet template's
# 14 section names (F3.1) split sheets into small chunks and cut dev recall@5 to 0.946, and
# {"how to use"} alone lowered how_to_use r@1 (0.386 -> 0.315). The spec heading rule alone
# scored best. The template names, for reference: Overview, Who it is for, Key features,
# Specifications, How to use, Creator content guide, Content ideas that work, What to show
# on camera, You can say, Do not say, Disclosure and tags, Frequently asked questions,
# Campaigns featuring this product, Brand contact.
KNOWN_SECTIONS: frozenset[str] = frozenset()
# A numbered step ("1 Cleanse and pat dry"), not a value ("40 g", "1 year warranty").
NUMBERED_STEP = re.compile(r"^\d{1,2}[.)]?\s+[A-Z]")
UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
UUID_LINE = re.compile(rf"^{UUID}$")
ID_LABEL = re.compile(r"^(?:[A-Za-z]+ ){0,2}I[Dd]:?$")  # "Product ID", "ID", "Brand Id:"
LABEL_WITH_ID = re.compile(rf"^(?:[A-Za-z]+ ){{0,2}}I[Dd]:?\s*{UUID}$")
# A field value, not a heading's body: "100 ml", "₹510", "(illustrative)", "cream".
VALUE_LIKE = re.compile(r"[0-9₹@%$€£]|^[a-z(\[]")


class NoTextLayer(Exception):
    """The PDF has (almost) no extractable text, e.g. a scan."""


@dataclass
class Page:
    number: int
    text: str
    headings: list[str] = field(default_factory=list)


@dataclass
class ExtractedDoc:
    title: str
    pages: list[Page]
    source: str  # "pdf" or "text"


# ---- line cleaning -------------------------------------------------------------------


def _normalise(line: str) -> str:
    line = unicodedata.normalize("NFKC", line).replace(" ", " ").replace("­", "")
    return re.sub(r"[ \t\f\v]+", " ", line).strip()


def _join_fragments(lines: list[str]) -> list[str]:
    """Rejoin what PDF layout split: a bullet or step number alone on its line, words
    hyphenated across a line break, and wrapped lines of one sentence."""
    out: list[str] = []
    for line in lines:
        if not line:
            if out and out[-1] != "":
                out.append("")  # paragraph break
            continue
        if out and out[-1] and ((len(out[-1]) == 1 and out[-1] in BULLETS)
                                or re.fullmatch(r"\d{1,2}[.)]?", out[-1])):
            out[-1] = f"{out[-1]} {line}"  # "•" / "1" + its text
            continue
        if out and re.search(r"[A-Za-z]-$", out[-1]) and line[:1].islower():
            out[-1] = out[-1][:-1] + line  # "hyphen-\nated" -> "hyphenated"
            continue
        if (out and out[-1] and not SENTENCE_END.search(out[-1])
                and not out[-1].endswith(":") and line[:1].islower()
                and len(out[-1].split()) > MAX_HEADING_WORDS):
            out[-1] = f"{out[-1]} {line}"  # a wrapped line of the same sentence
            continue
        out.append(line)
    while out and out[-1] == "":
        out.pop()
    return out


def _drop_internal_ids(lines: list[str]) -> tuple[list[str], int]:
    """Remove lines that only carry an internal ID: a bare UUID, "Product ID: <uuid>", and
    an ID label ("Product ID") whose next non-empty line is a UUID."""
    out: list[str] = []
    dropped = 0
    for i, line in enumerate(lines):
        if UUID_LINE.match(line) or LABEL_WITH_ID.match(line):
            dropped += 1
            continue
        if ID_LABEL.match(line):
            following = next((x for x in lines[i + 1:] if x), "")
            if UUID_LINE.match(following):
                dropped += 1
                continue
        out.append(line)
    return out, dropped


def _mask_digits(line: str) -> str:
    return re.sub(r"\d+", "#", line)


def _remove_repeated(pages: list[list[str]]) -> tuple[list[list[str]], int]:
    """Drop lines (compared with digits masked, so "Page 2" matches "Page 3") that appear
    on more than half of the pages. Needs at least 2 pages. Only lines of two or more words
    count, so a lone bullet or a one-word label repeated on every page is kept."""
    if len(pages) < 2:
        return pages, 0
    counts: Counter[str] = Counter()
    for page in pages:
        counts.update({_mask_digits(line) for line in page if len(line.split()) >= 2})
    repeated = {line for line, n in counts.items() if n / len(pages) > REPEAT_SHARE}
    removed = 0
    cleaned = []
    for page in pages:
        kept = [line for line in page if not (line and _mask_digits(line) in repeated)]
        removed += len(page) - len(kept)
        cleaned.append(kept)
    return cleaned, removed


# ---- headings ------------------------------------------------------------------------


def _words(line: str) -> list[str]:
    return [w for w in re.split(r"\s+", line.strip(" :")) if w]


def _is_title_case(words: list[str]) -> bool:
    letters = [w for w in words if any(c.isalpha() for c in w)]
    if not letters:
        return False
    for i, word in enumerate(letters):
        first = next(c for c in word if c.isalpha())
        if i and word.lower() in SMALL_WORDS:
            continue
        if not first.isupper():
            return False
    return True


def _is_all_caps(line: str) -> bool:
    letters = [c for c in line if c.isalpha()]
    return len(letters) >= 2 and all(c.isupper() for c in letters)


def _is_sentence_case(words: list[str]) -> bool:
    first = next((c for c in words[0] if c.isalpha()), "") if words else ""
    return first.isupper()


def _looks_like_body(line: str | None) -> bool:
    if not line:
        return False
    return (line[0] in BULLETS or len(line.split()) > MAX_HEADING_WORDS
            or bool(SENTENCE_END.search(line)) or bool(NUMBERED_STEP.match(line)))


def _can_follow_heading(line: str | None, after: str | None) -> bool:
    """Body text or a bullet; or a short label that itself leads to a value or body text
    ("Specifications" -> "Pack sizes" -> "100 ml", "You can say" -> "Do not say" -> "•").
    A value line ("₹510", "100 ml", "cream") follows a field label, not a heading, and a
    label followed by another label is a field value ("Industry" -> "Beauty products" ->
    "Product type")."""
    if not line:
        return False
    if _looks_like_body(line):
        return True
    if VALUE_LIKE.search(line):
        return False
    return bool(after) and (_looks_like_body(after) or bool(VALUE_LIKE.search(after)))


def _is_label(line: str | None) -> bool:
    """A short field label such as "Product type" or "Storage" (not body, not a value)."""
    return bool(line) and not _looks_like_body(line) and not VALUE_LIKE.search(line)


def _same_text(a: str, b: str) -> bool:
    return " ".join(a.casefold().split()) == " ".join(b.casefold().split())


def is_heading(
    line: str,
    next_line: str | None,
    *,
    sentence_case: bool | None = None,
    title: str | None = None,
    after_next: str | None = None,
    previous: str | None = None,
    previous_is_heading: bool = False,
) -> bool:
    words = _words(line)
    if (not words or len(words) > MAX_HEADING_WORDS or len(line) > MAX_HEADING_CHARS
            or line.endswith(".") or ";" in line or "₹" in line or "@" in line
            or line[0] in BULLETS or not any(c.isalpha() for c in line)):
        return False
    if title and _same_text(line, title):
        return False  # the document's own title line is not a section
    if " ".join(line.strip(" :").split()).casefold() in KNOWN_SECTIONS:
        return True  # a template section name, whatever its case or what follows
    if sentence_case is None:
        sentence_case = _sentence_case_default()
    if _is_label(previous) and not previous_is_heading and not _looks_like_body(next_line):
        return False  # right after a field label and not leading into body text: a value
    if not _can_follow_heading(next_line, after_next):
        return False
    return (_is_title_case(words) or _is_all_caps(line) or line.endswith(":")
            or bool(NUMBERED_SECTION.match(line))
            or (sentence_case and _is_sentence_case(words)))


def _sentence_case_default() -> bool:
    from app.core.config import settings

    return settings.rag_sentence_case_headings


def _headings(lines: list[str], *, sentence_case: bool, title: str) -> list[str]:
    body = [line for line in lines if line]
    found: list[str] = []
    previous_is_heading = False
    for i, line in enumerate(body):
        previous_is_heading = is_heading(
            line, body[i + 1] if i + 1 < len(body) else None,
            sentence_case=sentence_case, title=title,
            after_next=body[i + 2] if i + 2 < len(body) else None,
            previous=body[i - 1] if i else None, previous_is_heading=previous_is_heading,
        )
        if previous_is_heading:
            found.append(line)
    return found


# ---- public API ----------------------------------------------------------------------


def _page(number: int, lines: list[str], *, sentence_case: bool, title: str) -> Page:
    return Page(number=number, text="\n".join(lines),
                headings=_headings(lines, sentence_case=sentence_case, title=title))


def extract_pdf(
    data: bytes | Path, title: str, *, sentence_case_headings: bool | None = None
) -> ExtractedDoc:
    """Text per page with repeated headers/footers removed and headings detected.
    ``sentence_case_headings=None`` uses the RAG_SENTENCE_CASE_HEADINGS setting."""
    if sentence_case_headings is None:
        sentence_case_headings = _sentence_case_default()
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data) if isinstance(data, bytes | bytearray) else data)
    raw = [(page.extract_text() or "") for page in reader.pages]
    if sum(len(text.strip()) for text in raw) < MIN_TEXT_CHARS:
        raise NoTextLayer(f"{len(raw)} page(s) with no readable text")
    pages = [[_normalise(line) for line in text.splitlines()] for text in raw]
    pages, removed = _remove_repeated(pages)
    ids = 0
    cleaned = []
    for lines in pages:
        kept, dropped = _drop_internal_ids(lines)
        ids += dropped
        cleaned.append(_join_fragments(kept))
    doc = ExtractedDoc(
        title=title,
        pages=[_page(n, lines, sentence_case=sentence_case_headings, title=title)
               for n, lines in enumerate(cleaned, start=1)],
        source="pdf",
    )
    logger.info("rag.extract pdf pages=%d chars=%d repeated_lines_removed=%d "
                "id_lines_removed=%d headings=%d", len(doc.pages),
                sum(len(p.text) for p in doc.pages), removed, ids,
                sum(len(p.headings) for p in doc.pages))
    return doc


def extract_text(text: str, title: str) -> ExtractedDoc:
    """A .txt / .md guideline: one page; headings are '#' lines or "1. Section" lines."""
    lines, _ = _drop_internal_ids([_normalise(line) for line in text.splitlines()])
    lines = _join_fragments(lines)
    headings: list[str] = []
    cleaned: list[str] = []
    for line in lines:
        match = MARKDOWN_HEADING.match(line)
        if match:
            line = match.group(1)
            headings.append(line)
        elif (NUMBERED_SECTION.match(line) and len(_words(line)) <= MAX_HEADING_WORDS
              and not line.endswith(".")):
            headings.append(line)
        cleaned.append(line)
    if sum(len(line) for line in cleaned) < MIN_TEXT_CHARS:
        raise NoTextLayer("the guideline has no text")
    logger.info("rag.extract text chars=%d headings=%d", sum(map(len, cleaned)), len(headings))
    return ExtractedDoc(title=title, pages=[Page(1, "\n".join(cleaned), headings)],
                        source="text")
