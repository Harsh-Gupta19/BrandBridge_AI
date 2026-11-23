"""Extractive fallback (docs/rag/README.md §7, §15): when generation fails a grounding check
or the model is unavailable, quote the best 1–3 sentences from the retrieved chunks, with a
citation. Pure; no model.

Units are scored across ALL retrieved chunks by overlap with the question's content words
(intent words such as "use", "book", "price" included; words of the product title are left
out, since every chunk of that product contains them). Words match when they are equal or
one is a prefix of the other with at least 4 letters ("book" / "booking").

- A FAQ question line ("How do I book?") followed by its answer is one unit: it scores by the
  question line (plus the answer) and is preferred on a tie, and the ANSWER is quoted.
- Any other sentence or bullet line is a unit; up to two later sentences of the same chunk
  that also share words with the question follow it (three at most).
- Ties go to the higher-ranked chunk, then the earlier unit.
- Minimum match (F6.1, 23 Nov 2026): the quote is given only when the question shares at
  least ``min_overlap`` (2) content words with the chosen unit(s) — for a FAQ, its question
  line and answer. Content words leave out stopwords, the document titles' words and
  ``exclude`` (the brands' names); intent words count. Otherwise None (the caller answers
  NOT_COVERED). With ``min_overlap=0`` and no overlap at all, the first two sentences of the
  top chunk are quoted (the F4.1 behaviour).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.ai.rag.retrieve import WORD, keyword_query

SENTENCE = re.compile(r"(?<=[.!?।])\s+")
PREFIX = re.compile(r"^[^\n:]{1,200}?: ")  # "<title> — <section>: " added by the chunker
FAQ_BONUS = 0.5
MIN_OVERLAP = 2


@dataclass(frozen=True)
class ExtractiveAnswer:
    answer: str
    citations: list[str]
    fallback: str = "extractive"


def _words(text: str) -> set[str]:
    return {w.lower().strip("#@₹_") for w in WORD.findall(text)} - {""}


def _match(word: str, term: str) -> bool:
    if word == term:
        return True
    short, long_ = sorted((word, term), key=len)
    return len(short) >= 4 and long_.startswith(short)


def _overlap(text: str, terms: set[str]) -> int:
    words = _words(text)
    return sum(any(_match(w, t) for w in words) for t in terms)


def _lines(text: str) -> list[str]:
    body = PREFIX.sub("", text, count=1)
    out = []
    for line in body.split("\n"):
        line = re.sub(r"^[•\-\*]\s*", "", line.strip())
        if len(line) >= 3:
            out.append(line)
    return out


def _sentences(line: str) -> list[str]:
    return [s.strip() for s in SENTENCE.split(line) if len(s.strip()) >= 3]


@dataclass(frozen=True)
class _Unit:
    key: tuple[float, int, int]  # (score, -chunk_rank, -position)
    rank: int
    sentences: tuple[str, ...]
    faq: bool
    line_index: int
    matched: str  # the text the unit was scored on (FAQ: question line + answer)


def extract(question: str, chunks: list[tuple[str, str]], *,
            titles: list[str] | None = None, max_sentences: int = 3,
            exclude: list[str] | None = None, min_overlap: int = MIN_OVERLAP
            ) -> ExtractiveAnswer | None:
    """``chunks``: (citation id, chunk text) in rank order; ``titles``: the document title
    of each chunk and ``exclude`` other names (brands); their words don't count. None when
    there is nothing to quote or the best match shares fewer than ``min_overlap`` words."""
    if not chunks:
        return None
    title_words: set[str] = set()
    for title in [*(titles or []), *(exclude or [])]:
        title_words |= _words(title)
    query = keyword_query(question)
    terms = {t for t in (query.split(" or ") if query else []) if t not in title_words}

    units: list[_Unit] = []
    for rank, (_, text) in enumerate(chunks):
        lines = _lines(text)
        position = 0
        for i, line in enumerate(lines):
            nxt = lines[i + 1] if i + 1 < len(lines) else None
            if line.endswith("?") and nxt is not None and not nxt.endswith("?"):
                score = _overlap(line, terms)
                if score:
                    units.append(_Unit((score + _overlap(nxt, terms) + FAQ_BONUS, -rank,
                                        -position), rank,
                                       tuple(_sentences(nxt)[:max_sentences]), True, i,
                                       f"{line} {nxt}"))
                position += 1
                continue
            if line.endswith("?"):
                continue
            for sentence in _sentences(line):
                units.append(_Unit((float(_overlap(sentence, terms)), -rank, -position), rank,
                                   (sentence,), False, i, sentence))
                position += 1
    if not units:
        return None
    best = max(units, key=lambda u: u.key)
    cid = chunks[best.rank][0]
    if min_overlap and best.key[0] < min_overlap - (FAQ_BONUS if best.faq else 0):
        return None  # cheap early exit; the exact check is below
    if best.key[0] == 0:
        top = [u for u in units if u.rank == 0 and not u.faq] or [best]
        return ExtractiveAnswer(" ".join(s for u in top[:2] for s in u.sentences), [cid])
    if best.faq:
        if _overlap(best.matched, terms) < min_overlap:
            return None
        return ExtractiveAnswer(" ".join(best.sentences), [cid])
    chosen = list(best.sentences)
    for unit in units:
        if len(chosen) >= max_sentences:
            break
        if (unit.rank == best.rank and not unit.faq and unit.key[2] < best.key[2]
                and unit.key[0] > 0 and unit.sentences[0] not in chosen):
            chosen.append(unit.sentences[0])
    if _overlap(" ".join(chosen), terms) < min_overlap:
        return None
    return ExtractiveAnswer(" ".join(chosen), [cid])
