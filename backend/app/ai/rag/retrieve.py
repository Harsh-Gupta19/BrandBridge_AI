"""Hybrid retrieval, pure parts: keyword query building, reciprocal-rank fusion, dedupe,
neighbour expansion and the result type. No database, no model.

Reciprocal-rank fusion (Cormack et al. 2009): score(d) = sum over lists of 1 / (k + rank).
Ties are broken by the best single-list rank, then by the vector rank, then by id, so the
order is deterministic.
"""

from __future__ import annotations

import re
from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass, replace
from uuid import UUID

# Question words and fillers that carry no topic (English, Hinglish, Hindi). The 'simple'
# text-search config keeps every word, so without this a question ANDs/ORs on "how", "the".
# Intent words stay searchable: use / istemal / इस्तेमाल, price, cost, size, ingredients.
STOPWORDS = frozenset("""
a an and are as at be been but by can could do does did for from had has have how i if in
into is it its me my of on or our should so tell than that the their them then there these
they this to us was we what when where which who whom whose why will with would you your
about any all also am get got give just know make many may much need please some such
want
hai hain kya ka ki ke ko se me mein par pe aur ya kaise kaisa kaisi kitna kitni kitne kab
kahan kaun kaunsa kaunse kis kise kisko kiske liye bhi toh to tha thi the ho hota hoti karna
karein karen kare karo kar sakte sakta sakti chahiye batao bataiye
है हैं क्या का की के को से में पर और या कैसे कैसा कैसी कितना कितनी कितने कब कहाँ कौन
किस किसके लिए भी तो था थी थे हो होता होती करना करें करे करो कर सकते सकता सकती चाहिए
बताइए बताओ यह ये वह वे इस उस
""".split())
# \w misses Devanagari vowel signs (matras), which would split कीमत into pieces.
WORD = re.compile(r"[\wऀ-ॿ₹#@]+", re.UNICODE)


def keyword_query(question: str, *, max_terms: int = 12) -> str:
    """Content words of ``question`` joined with "or", for ``websearch_to_tsquery``.

    'simple' (the tsv config) has no stopwords and no stemming, and websearch_to_tsquery
    ANDs plain words, so a natural question would match nothing; OR-ing the content words
    lets ts_rank_cd rank by how many of them a chunk contains."""
    terms: list[str] = []
    for raw in WORD.findall(question.lower()):
        word = raw.strip("#@₹_")
        if len(word) < 2 or word in STOPWORDS:
            continue
        if word not in terms:
            terms.append(word)
    return " or ".join(terms[:max_terms])


def dedupe[K: Hashable](ids: Iterable[K]) -> list[K]:
    """Keep the first occurrence of each id, in order."""
    seen: set[K] = set()
    out: list[K] = []
    for item in ids:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def rrf_fuse[K: Hashable](
    lists: Sequence[Sequence[K]], k: int = 60
) -> list[tuple[K, float]]:
    """Fuse ranked id lists; returns (id, score) best first. Duplicates inside one list
    count once (at their first, best rank)."""
    scores: dict[K, float] = {}
    best: dict[K, int] = {}
    first_list_rank: dict[K, int] = {}
    for list_index, ranked in enumerate(lists):
        for rank, item in enumerate(dedupe(ranked), start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
            best[item] = min(best.get(item, rank), rank)
            if list_index == 0:
                first_list_rank[item] = rank
    return sorted(
        scores.items(),
        key=lambda kv: (-kv[1], best[kv[0]], first_list_rank.get(kv[0], 10**9), str(kv[0])),
    )


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: UUID
    document_id: UUID
    title: str
    section_title: str | None
    page_from: int | None
    page_to: int | None
    text: str
    fused_score: float
    vector_rank: int | None = None
    vector_score: float | None = None
    keyword_rank: int | None = None
    neighbour_of: UUID | None = None  # set when added by neighbour expansion


def expand_neighbours(
    ranked: list[RetrievedChunk],
    neighbours: dict[UUID, list[RetrievedChunk]],
    *,
    limit: int,
) -> list[RetrievedChunk]:
    """After each retrieved chunk, insert its adjacent chunks (same document and section,
    supplied by the caller) that aren't already in the list; at most ``limit`` results.
    A neighbour inherits the fused score of the chunk it was added for."""
    out: list[RetrievedChunk] = []
    present = {c.chunk_id for c in ranked}
    for chunk in ranked:
        if len(out) >= limit:
            break
        out.append(chunk)
        for neighbour in neighbours.get(chunk.chunk_id, []):
            if len(out) >= limit:
                break
            if neighbour.chunk_id in present:
                continue
            present.add(neighbour.chunk_id)
            out.append(replace(neighbour, fused_score=chunk.fused_score,
                               neighbour_of=chunk.chunk_id))
    return out
