"""Where a combined-view gain comes from (M48, diagnostic): within-source ranking vs cross-source ordering. Pure.

The combined view ranks a campaign's v4 and v5 pairs in one list. A configuration can gain there by
ranking better within each source, or by moving one source's pairs above the other's (the sources have
different judges, sampling and positive rates). Two decompositions per campaign:

* top-k changes: the pairs entering and leaving the top k from A to B, by source; a change is
  within-source when a pair is replaced by one of the same source, cross-source otherwise;
* a hybrid ranking that keeps A's sequence of sources (which positions hold v4 / v5 pairs) and fills each
  source's positions in B's order: hybrid - A is the within-source gain, B - hybrid the cross-source one.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from app.ml.evaluation import metrics as hm
from app.ml.training.matching_experiment import metrics as mx


def source_of(row: Mapping[str, Any], sources: Sequence[str]) -> str | None:
    """The one label source of the row among `sources` (None if none)."""
    found = [s for s in (row["label_sources"] or "").split(";") if s in sources]
    return found[0] if found else None


def topk_changes(a: Sequence[tuple[str, str]], b: Sequence[tuple[str, str]], k: int) -> dict[str, int]:
    """Changes of the top k from A to B ((key, source) lists in rank order): total, within- and cross-source."""
    top_a, top_b = dict(a[:k]), dict(b[:k])
    entering = Counter(top_b[key] for key in top_b if key not in top_a)
    leaving = Counter(top_a[key] for key in top_a if key not in top_b)
    total = sum(entering.values())
    within = sum(min(entering[s], leaving[s]) for s in set(entering) | set(leaving))
    return {"changes": total, "within": within, "cross": total - within}


def hybrid_order(a: Sequence[tuple[str, str]], b: Sequence[tuple[str, str]]) -> list[tuple[str, str]]:
    """A's sequence of sources, each source's slots filled in B's order."""
    queues: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for item in b:
        queues[item[1]].append(item)
    return [queues[source].pop(0) for _, source in a]


def campaign_decomposition(items_a: Sequence[tuple[Mapping[str, Any], mx.Rating]],
                           items_b: Sequence[tuple[Mapping[str, Any], mx.Rating]], sources: Sequence[str],
                           k: int) -> dict[str, Any]:
    """Mutual NDCG@k of A, the hybrid and B, and the top-k changes, for one campaign's labelled pairs."""
    def ranked(items: Sequence[tuple[Mapping[str, Any], mx.Rating]]) -> list[tuple[str, str]]:
        return [((row["campaign_id"], row["creator_pid"]), source_of(row, sources))
                for row, _ in sorted(items, key=lambda it: mx.rank_key(it[0]))]

    gains = {(row["campaign_id"], row["creator_pid"]): rating.mutual for row, rating in items_a}
    order_a, order_b = ranked(items_a), ranked(items_b)
    hybrid = hybrid_order(order_a, order_b)

    def ndcg(order: Sequence[tuple[str, str]]) -> float | None:
        return hm.ndcg_at_k([gains[key] for key, _ in order], k)

    return {"a": ndcg(order_a), "hybrid": ndcg(hybrid), "b": ndcg(order_b), **topk_changes(order_a, order_b, k),
            "a_first_source_share": {s: sum(src == s for _, src in order_a[:k]) for s in sources},
            "b_first_source_share": {s: sum(src == s for _, src in order_b[:k]) for s in sources}}


def decomposition(rows_a: Sequence[Mapping[str, Any]], rows_b: Sequence[Mapping[str, Any]],
                  ratings: Mapping[tuple[str, str, str], mx.Rating], sources: Sequence[str], k: int,
                  resamples: int) -> dict[str, Any]:
    """Combined-view decomposition over campaigns: bootstrap of within (hybrid - A), cross (B - hybrid) and total
    (B - A) mutual NDCG@k, the top-k change counts, the top-k share of each source, and each source's positive rate."""
    by_a = mx.labelled_rows(rows_a, sources, ratings, "all")
    by_b = mx.labelled_rows(rows_b, sources, ratings, "all")
    per = {c: campaign_decomposition(by_a[c], by_b[c], sources, k) for c in sorted(by_a)}
    defined = {c: v for c, v in per.items() if v["a"] is not None}

    def diff(x: str, y: str) -> dict[str, Any]:
        return hm.bootstrap({c: v[y] - v[x] for c, v in defined.items()}, resamples=resamples).as_dict()

    changes = Counter()
    top_share_a, top_share_b = Counter(), Counter()
    for v in per.values():
        changes.update({key: v[key] for key in ("changes", "within", "cross")})
        top_share_a.update(v["a_first_source_share"])
        top_share_b.update(v["b_first_source_share"])
    positives = {s: [r.mutual >= hm.POSITIVE for (_, _, src), r in ratings.items() if src == s] for s in sources}
    return {"campaigns": len(defined), "within_source": diff("a", "hybrid"), "cross_source": diff("hybrid", "b"),
            "total": diff("a", "b"), "topk_changes": dict(changes),
            "topk_share": {"a": dict(top_share_a), "b": dict(top_share_b)},
            "mutual_positive_rate": {s: round(sum(v) / len(v), 4) if v else None for s, v in positives.items()}}
