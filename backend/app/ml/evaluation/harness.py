"""The experiment harness, pure part: score a set of rankings against a set of grades.

``evaluate_rankings`` is what every experiment (encoder, ranker, ablation) reports through,
so numbers in the report are comparable. The database side (loading campaigns, creators and
vectors from the work database, writing ``experiment_runs``) lives in
``app.modeldev.harness``; this module never touches a database.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.ml.evaluation.metrics import query_metrics, summarise


@dataclass
class Evaluation:
    k: int
    top_n: int
    per_query: dict[Any, dict[str, float]] = field(default_factory=dict)
    skipped: list[Any] = field(default_factory=list)  # queries with no relevant item

    @property
    def summary(self) -> dict[str, float]:
        out = summarise(self.per_query.values())
        out["skipped"] = float(len(self.skipped))
        return out

    def table_row(self, label: str) -> str:
        s = self.summary
        cells = [
            label,
            f"{int(s.get('queries', 0))}",
            f"{s.get(f'p@{self.k}', 0):.3f}",
            f"{s.get(f'r@{self.k}', 0):.3f}",
            f"{s.get(f'ndcg@{self.k}', 0):.3f}",
            f"{s.get(f'hit@{self.k}', 0):.3f}",
            f"{s.get(f'map@{self.top_n}', 0):.3f}",
            f"{s.get(f'r@{self.top_n}', 0):.3f}",
        ]
        return "| " + " | ".join(cells) + " |"

    @staticmethod
    def table_header(k: int, top_n: int) -> str:
        head = (
            f"| variant | queries | P@{k} | R@{k} | NDCG@{k} | hit@{k} | MAP@{top_n} | R@{top_n} |"
        )
        return head + "\n|---|---:|---:|---:|---:|---:|---:|---:|"


def evaluate_rankings(
    rankings: Mapping[Any, Sequence[Any]],
    grades: Mapping[Any, Mapping[Any, int]],
    *,
    k: int = 5,
    top_n: int = 75,
) -> Evaluation:
    """``rankings``: query id -> ranked candidate ids. ``grades``: query id -> {candidate id:
    grade}. Queries with no relevant candidate are skipped (they cannot be scored), and the
    count of skipped queries is reported so it is never hidden."""
    result = Evaluation(k=k, top_n=top_n)
    for query_id, ranked in rankings.items():
        query_grades = grades.get(query_id, {})
        if not any(g > 0 for g in query_grades.values()):
            result.skipped.append(query_id)
            continue
        result.per_query[query_id] = query_metrics(list(ranked), query_grades, k=k, top_n=top_n)
    return result
