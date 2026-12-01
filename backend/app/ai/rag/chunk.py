"""RAG chunking: ``ExtractedDoc`` -> chunks that each fit one E5 encoder window.

Sections first (a heading and its body, across pages if needed), then by size with an
overlap. Sentences are the unit; a sentence longer than the limit is split at word
boundaries. Sections shorter than ``MIN_SECTION_TOKENS`` merge into the next one (keeping
the first title) so there are no tiny chunks.

Every chunk's text starts with "<doc title> — <section title>: " (or "<doc title>: "),
and ``token_count`` counts that full text plus the "passage: " prefix, so a chunk is
encoded in one window without averaging (``HARD_LIMIT``).

Returns plain data; never touches the database or logs document text.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass

from app.ai.rag.extract import ExtractedDoc

logger = logging.getLogger(__name__)

PASSAGE_PREFIX = "passage: "
HARD_LIMIT = 380  # tokens per chunk including "passage: " (E5 window is 512 with specials)
MIN_SECTION_TOKENS = 40
SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])\s+(?=[\"'“(\[#@₹A-Z0-9])")


@dataclass(frozen=True)
class Chunk:
    index: int
    text: str
    page_from: int
    page_to: int
    section_title: str | None
    token_count: int
    text_sha256: str


@dataclass(frozen=True)
class _Unit:
    text: str
    page: int
    new_line: bool  # starts a new line in the chunk text


@dataclass
class _Section:
    title: str | None
    units: list[_Unit]


def _render(units: list[_Unit]) -> str:
    out = ""
    for i, unit in enumerate(units):
        out += unit.text if i == 0 else ("\n" if unit.new_line else " ") + unit.text
    return out


def _sections(doc: ExtractedDoc) -> list[_Section]:
    sections = [_Section(None, [])]
    for page in doc.pages:
        headings = Counter(page.headings)
        for line in page.text.split("\n"):
            if not line.strip():
                continue
            if headings[line] > 0:
                headings[line] -= 1
                sections.append(_Section(line.rstrip(":").strip(), []))
                continue
            for i, sentence in enumerate(s for s in SENTENCE_SPLIT.split(line) if s.strip()):
                sections[-1].units.append(_Unit(sentence.strip(), page.number, i == 0))
    return [s for s in sections if s.units or s.title]


def _merge_short(sections: list[_Section], count: Callable[[str], int]) -> list[_Section]:
    """A section under MIN_SECTION_TOKENS joins the next one; its title is kept and the
    next heading stays in the text. A short last section joins the previous one."""
    out: list[_Section] = []
    queue = deque(sections)
    while queue:
        section = queue.popleft()
        short = count(_render(section.units)) < MIN_SECTION_TOKENS
        if short and queue:
            nxt = queue.popleft()
            page = nxt.units[0].page if nxt.units else (section.units[-1].page
                                                        if section.units else 1)
            heading = [_Unit(nxt.title, page, True)] if nxt.title else []
            queue.appendleft(_Section(section.title or nxt.title,
                                      section.units + heading + nxt.units))
        elif short and out:
            prev = out[-1]
            if section.title and section.units:
                prev.units.append(_Unit(section.title, section.units[0].page, True))
            prev.units.extend(section.units)
        else:
            out.append(section)
    return [s for s in out if s.units]


def _hard_split(unit: _Unit, fits: Callable[[list[_Unit]], bool]) -> list[_Unit]:
    """Split one over-long sentence at word boundaries into pieces that each fit."""
    pieces: list[_Unit] = []
    words = unit.text.split()
    current: list[str] = []
    for word in words:
        trial = " ".join([*current, word])
        if current and not fits([_Unit(trial, unit.page, False)]):
            pieces.append(_Unit(" ".join(current), unit.page, False))
            current = [word]
        else:
            current.append(word)
    if current:
        pieces.append(_Unit(" ".join(current), unit.page, False))
    # A single word that alone doesn't fit (never seen in practice): cut by characters.
    final: list[_Unit] = []
    for piece in pieces:
        if fits([piece]):
            final.append(piece)
            continue
        text = piece.text
        while text:
            size = len(text)
            while size > 1 and not fits([_Unit(text[:size], unit.page, False)]):
                size //= 2
            final.append(_Unit(text[:size], unit.page, False))
            text = text[size:]
    if final:
        final[0] = _Unit(final[0].text, unit.page, unit.new_line)
    return final


def _overlap_tail(units: list[_Unit], overlap: int, count: Callable[[str], int]) -> list[_Unit]:
    """The last whole sentences that fit in ``overlap`` tokens, or, when the last sentence
    alone is longer, its last words."""
    if overlap <= 0 or not units:
        return []
    tail: list[_Unit] = []
    for unit in reversed(units):
        if count(_render([unit, *tail])) > overlap:
            break
        tail.insert(0, unit)
    if tail:
        return tail
    last = units[-1]
    words: list[str] = []
    for word in reversed(last.text.split()):
        if count(" ".join([word, *words])) > overlap:
            break
        words.insert(0, word)
    return [_Unit(" ".join(words), last.page, False)] if words else []


# T5_INGEST_LINEAR_CHUNK: a chunk's token count is estimated as the count of its first sentence
# with the prefixes plus each further sentence counted on its own (each text tokenised once).
# Only an estimate within LINEAR_MARGIN tokens of the limit is checked with the exact count, so
# every decision is the same as the exact path while |estimate - exact| <= LINEAR_MARGIN.
LINEAR_MARGIN = 8


def chunk(
    doc: ExtractedDoc,
    count_tokens: Callable[[str], int],
    max_tokens: int = 300,
    overlap: int = 50,
    *,
    linear: bool = False,
) -> list[Chunk]:
    limit = min(max_tokens, HARD_LIMIT)
    memo: dict[str, int] = {}

    def count_once(text: str) -> int:
        n = memo.get(text)
        if n is None:
            n = memo[text] = count_tokens(text)
        return n
    sections = _merge_short(_sections(doc), count_tokens)
    chunks: list[Chunk] = []

    for section in sections:
        prefix = f"{doc.title} — {section.title}: " if section.title else f"{doc.title}: "

        def measure(units: list[_Unit], prefix: str = prefix) -> int:
            return count_tokens(PASSAGE_PREFIX + prefix + _render(units))

        def fits(units: list[_Unit]) -> bool:
            return measure(units) <= limit

        def fits_fast(units: list[_Unit], prefix: str = prefix) -> bool:
            """``fits`` from the estimate; the exact count only near the limit."""
            if not linear:
                return fits(units)
            estimate = count_once(PASSAGE_PREFIX + prefix + units[0].text) + sum(
                count_once(u.text) for u in units[1:])
            if estimate <= limit - LINEAR_MARGIN:
                return True
            if estimate > limit + LINEAR_MARGIN:
                return False
            return fits(units)

        def emit(units: list[_Unit], section: _Section = section, prefix: str = prefix) -> None:
            text = prefix + _render(units)
            tokens = count_tokens(PASSAGE_PREFIX + text)
            if tokens > HARD_LIMIT:  # guarded by fits(); kept as a hard invariant
                raise ValueError(f"chunk has {tokens} tokens, over {HARD_LIMIT}")
            chunks.append(Chunk(
                index=len(chunks), text=text,
                page_from=min(u.page for u in units), page_to=max(u.page for u in units),
                section_title=section.title, token_count=tokens,
                text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            ))

        if not fits([_Unit("x", 1, False)]):
            raise ValueError("the document or section title alone is longer than a chunk")
        pending = deque(section.units)
        current: list[_Unit] = []
        fresh = 0  # units in ``current`` that aren't overlap from the previous chunk
        while pending:
            unit = pending[0]
            if fits_fast([*current, unit]):
                current.append(pending.popleft())
                fresh += 1
            elif fresh:
                emit(current)
                current, fresh = _overlap_tail(current, overlap, count_tokens), 0
                if current and not fits_fast([*current, unit]):
                    current = []
            elif current:
                current = []  # the overlap leaves no room for this unit
            else:
                pending.popleft()
                pending.extendleft(reversed(_hard_split(unit, fits)))
        if fresh:
            emit(current)

    logger.info("rag.chunk sections=%d chunks=%d max_tokens=%d",
                len(sections), len(chunks), max((c.token_count for c in chunks), default=0))
    return chunks
