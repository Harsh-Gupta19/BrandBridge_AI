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

Run 3 (FIX 4, ``weighted=True``; README §17 "Run 3"):
- Words are weighted by how rare they are among the retrieved chunks (a word in every chunk
  of a brand's guideline, like "creators" or "Instagram", says little about which passage
  answers): weight = ln((n + 1) / df) / ln(n + 1), so a word in one chunk weighs 1 and a word
  in all of them weighs about 0. Units are ranked by the weighted overlap, and the minimum
  match is a weighted overlap of ``min_weight`` instead of ``min_overlap`` words.
- A bullet under a short list heading ("Never:", "Do not:", "Avoid:") is quoted WITH that
  heading, so a rule is not read as its opposite.
"""

from __future__ import annotations

import math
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


# Run 3: weighted overlap needed to quote. Chosen on dev only (scripts.rag_fallback_replay,
# 27 Nov 2026): 1.4–1.7 give the same dev result (status 31/37 vs 25/37 for f61, NOT_COVERED
# 18/18 vs 11/18, one fewer content hit); 1.5 is the middle of that plateau. Re-checked on the
# team-written dev questions before the freeze (README §17 "Run 3").
MIN_WEIGHT = 1.5
BULLET = re.compile(r"^[•\-\*]\s*")
LIST_HEADING = re.compile(r"^[^.?!:]{1,40}:$")  # "Never:", "Do not:", "Always include:"


def _lines(text: str) -> list[str]:
    return [line for line, _ in _lines_with_heading(text)]


def _lines_with_heading(text: str) -> list[tuple[str, str | None]]:
    """Lines without bullets; a bullet line under a short "Heading:" line carries it."""
    body = PREFIX.sub("", text, count=1)
    out: list[tuple[str, str | None]] = []
    heading: str | None = None
    for raw in body.split("\n"):
        raw = raw.strip()
        bullet = bool(BULLET.match(raw))
        line = BULLET.sub("", raw)
        if len(line) < 3:
            continue
        if not bullet and LIST_HEADING.match(line):
            heading = line
            out.append((line, None))
            continue
        if not bullet:
            heading = None
        out.append((line, heading if bullet else None))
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
    heading: str | None = None  # run 3: the list heading a bullet sits under


def _weights(terms: set[str], chunks: list[tuple[str, str]]) -> dict[str, float]:
    """Run 3: ln((n + 1) / df) / ln(n + 1) per term, df = retrieved chunks containing it."""
    n = len(chunks)
    words = [_words(PREFIX.sub("", text, count=1)) for _, text in chunks]
    out = {}
    for t in terms:
        df = sum(any(_match(w, t) for w in ws) for ws in words)
        out[t] = math.log((n + 1) / max(1, df)) / math.log(n + 1)
    return out


def _quote(unit: _Unit, sentence: str, previous: str | None) -> str:
    return f"{unit.heading} {sentence}" if unit.heading and unit.heading != previous else sentence


def extract(question: str, chunks: list[tuple[str, str]], *,
            titles: list[str] | None = None, max_sentences: int = 3,
            exclude: list[str] | None = None, min_overlap: int = MIN_OVERLAP,
            weighted: bool = False, min_weight: float = MIN_WEIGHT
            ) -> ExtractiveAnswer | None:
    """``chunks``: (citation id, chunk text) in rank order; ``titles``: the document title
    of each chunk and ``exclude`` other names (brands); their words don't count. None when
    there is nothing to quote or the best match shares fewer than ``min_overlap`` words
    (``weighted``: a weighted overlap below ``min_weight``)."""
    if not chunks:
        return None
    title_words: set[str] = set()
    for title in [*(titles or []), *(exclude or [])]:
        title_words |= _words(title)
    query = keyword_query(question)
    terms = {t for t in (query.split(" or ") if query else []) if t not in title_words}
    if weighted:
        weights = _weights(terms, chunks)

        def overlap(text: str) -> float:
            ws = _words(text)
            return sum(weights[t] for t in terms if any(_match(w, t) for w in ws))
        floor = min_weight
    else:
        def overlap(text: str) -> float:
            return float(_overlap(text, terms))
        floor = float(min_overlap)

    units: list[_Unit] = []
    for rank, (_, text) in enumerate(chunks):
        lines = _lines_with_heading(text)
        position = 0
        for i, (line, heading) in enumerate(lines):
            nxt = lines[i + 1][0] if i + 1 < len(lines) else None
            if line.endswith("?") and nxt is not None and not nxt.endswith("?"):
                score = overlap(line)
                if score:
                    units.append(_Unit((score + overlap(nxt) + FAQ_BONUS, -rank,
                                        -position), rank,
                                       tuple(_sentences(nxt)[:max_sentences]), True, i,
                                       f"{line} {nxt}"))
                position += 1
                continue
            if line.endswith("?"):
                continue
            for sentence in _sentences(line):
                units.append(_Unit((overlap(sentence), -rank, -position), rank,
                                   (sentence,), False, i, sentence,
                                   heading if weighted else None))
                position += 1
    if not units:
        return None
    best = max(units, key=lambda u: u.key)
    cid = chunks[best.rank][0]
    if floor and best.key[0] < floor - (FAQ_BONUS if best.faq else 0):
        return None  # cheap early exit; the exact check is below
    if best.key[0] == 0:
        top = [u for u in units if u.rank == 0 and not u.faq] or [best]
        return ExtractiveAnswer(" ".join(s for u in top[:2] for s in u.sentences), [cid])
    if best.faq:
        if overlap(best.matched) < floor:
            return None
        return ExtractiveAnswer(" ".join(best.sentences), [cid])
    picked = [best]
    for unit in units:
        if len(picked) >= max_sentences:
            break
        if (unit.rank == best.rank and not unit.faq and unit.key[2] < best.key[2]
                and unit.key[0] > 0 and unit.sentences[0] not in
                [p.sentences[0] for p in picked]):
            picked.append(unit)
    if overlap(" ".join(p.sentences[0] for p in picked)) < floor:
        return None
    quoted, previous = [], None
    for p in picked:
        quoted.append(_quote(p, p.sentences[0], previous))
        previous = p.heading
    return ExtractiveAnswer(" ".join(quoted), [cid])
