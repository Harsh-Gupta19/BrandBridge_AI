"""Stage 5: fairness and diversity re-ranking (MMR with a relevance floor).

    score_i = λ · Sr_i − (1 − λ) · max_j∈selected sim(i, j)
    sim     = 0.7 · cosine(creator vectors) + 0.3 · [same follower band]

Off by default, controlled per campaign by ``campaign_discovery_policy.enable_fairness_rerank``
and ``diversity_lambda``. The relevance floor is mandatory: no creator below
``min_transferable_fit`` enters the list for diversity's sake. Both the reciprocal score and
the re-ranked score are stored, so "relevance lost to re-ranking" is a subtraction. Pure.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

VECTOR_WEIGHT = 0.7
BAND_WEIGHT = 0.3
MMR_WINDOW = 30


@dataclass(frozen=True)
class RerankItem:
    item_id: Any
    relevance: float  # Sr
    vector: Sequence[float] | None
    reach_band: str | None


def cosine(a: Sequence[float] | None, b: Sequence[float] | None) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def similarity(a: RerankItem, b: RerankItem) -> float:
    same_band = 1.0 if a.reach_band and a.reach_band == b.reach_band else 0.0
    return VECTOR_WEIGHT * max(0.0, cosine(a.vector, b.vector)) + BAND_WEIGHT * same_band


def mmr(
    items: Sequence[RerankItem],
    *,
    lam: float = 0.3,
    floor: float = 0.0,
    window: int = MMR_WINDOW,
) -> list[tuple[Any, float]]:
    """Re-order the top ``window`` items by MMR; the rest keep their relevance order after
    them. Returns (item_id, reranked_score) in the new order. Items under ``floor`` are
    never promoted: they stay behind every item above the floor, in relevance order."""
    ordered = sorted(items, key=lambda i: -i.relevance)
    head = [i for i in ordered[:window] if i.relevance >= floor]
    tail = [i for i in ordered if i not in head]
    selected: list[tuple[Any, float]] = []
    chosen: list[RerankItem] = []
    pool = list(head)
    while pool:
        best, best_score = None, -math.inf
        for cand in pool:
            redundancy = max((similarity(cand, s) for s in chosen), default=0.0)
            score = lam * cand.relevance - (1.0 - lam) * redundancy
            if score > best_score:
                best, best_score = cand, score
        assert best is not None
        pool.remove(best)
        chosen.append(best)
        selected.append((best.item_id, round(best_score, 5)))
    # The tail keeps its relevance order and its relevance as the "reranked" value scaled by
    # λ, so it never overtakes the re-ranked head.
    selected.extend((i.item_id, round(lam * i.relevance - 1.0, 5)) for i in tail)
    return selected
