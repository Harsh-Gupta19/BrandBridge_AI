"""Ranking metrics for Part 10 of the Build Manual.

Every function takes a ranked list of ids and a ``grades`` mapping (id -> relevance grade,
0 = not relevant). Ids that are missing from ``grades`` count as grade 0. Pure functions over
plain lists; never a database.

    precision_at_k, recall_at_k, ndcg_at_k, average_precision, hit_at_k
    summarise(per_query) -> mean of every metric over the queries
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any


def _grade(grades: Mapping[Any, int], item: Any) -> int:
    return int(grades.get(item, 0) or 0)


def relevant_set(grades: Mapping[Any, int]) -> set[Any]:
    return {item for item, g in grades.items() if g and g > 0}


def precision_at_k(ranked: Sequence[Any], grades: Mapping[Any, int], k: int) -> float:
    """Share of the top-k that is relevant (grade > 0). 0.0 when k is 0."""
    if k <= 0:
        return 0.0
    top = list(ranked[:k])
    return sum(1 for item in top if _grade(grades, item) > 0) / k


def recall_at_k(ranked: Sequence[Any], grades: Mapping[Any, int], k: int) -> float:
    """Share of all relevant items found in the top-k. 0.0 when nothing is relevant."""
    relevant = relevant_set(grades)
    if not relevant:
        return 0.0
    found = sum(1 for item in ranked[:k] if item in relevant)
    return found / len(relevant)


def hit_at_k(ranked: Sequence[Any], grades: Mapping[Any, int], k: int) -> float:
    """1.0 when at least one relevant item is in the top-k."""
    return 1.0 if any(_grade(grades, item) > 0 for item in ranked[:k]) else 0.0


def dcg_at_k(gains: Sequence[int | float], k: int) -> float:
    return sum(g / math.log2(i + 2) for i, g in enumerate(gains[:k]))


def ndcg_at_k(ranked: Sequence[Any], grades: Mapping[Any, int], k: int) -> float:
    """Graded NDCG with linear gains (grade 0..3). 0.0 when nothing is relevant."""
    ideal = sorted((g for g in grades.values() if g and g > 0), reverse=True)
    if not ideal or k <= 0:
        return 0.0
    actual = [_grade(grades, item) for item in ranked[:k]]
    best = dcg_at_k(ideal, k)
    return dcg_at_k(actual, k) / best if best > 0 else 0.0


def average_precision(
    ranked: Sequence[Any], grades: Mapping[Any, int], k: int | None = None
) -> float:
    """AP over the ranking (optionally cut at k): mean of precision at each relevant hit,
    divided by the number of relevant items (not only the ones found)."""
    relevant = relevant_set(grades)
    if not relevant:
        return 0.0
    items = list(ranked if k is None else ranked[:k])
    hits = 0
    total = 0.0
    for i, item in enumerate(items, start=1):
        if item in relevant:
            hits += 1
            total += hits / i
    return total / len(relevant)


def query_metrics(
    ranked: Sequence[Any], grades: Mapping[Any, int], *, k: int = 5, top_n: int = 75
) -> dict[str, float]:
    """The standard set for one query: P@k, R@k, NDCG@k, hit@k, AP@top_n, R@top_n."""
    return {
        f"p@{k}": precision_at_k(ranked, grades, k),
        f"r@{k}": recall_at_k(ranked, grades, k),
        f"ndcg@{k}": ndcg_at_k(ranked, grades, k),
        f"hit@{k}": hit_at_k(ranked, grades, k),
        f"map@{top_n}": average_precision(ranked, grades, top_n),
        f"r@{top_n}": recall_at_k(ranked, grades, top_n),
        "relevant": float(len(relevant_set(grades))),
    }


def summarise(per_query: Iterable[Mapping[str, float]]) -> dict[str, float]:
    """Mean of every metric over the queries, plus ``queries`` (the count)."""
    rows = list(per_query)
    if not rows:
        return {"queries": 0.0}
    keys = sorted({key for row in rows for key in row})
    out = {key: sum(float(row.get(key, 0.0)) for row in rows) / len(rows) for key in keys}
    out["queries"] = float(len(rows))
    return out
