"""Stage 6 of the dataset: freeze the pair labels into dataset v1 (export, flags, aggregates).

Per-pair labels use the evaluation harness's own `labels_for` (ratings averaged per pair; on test
an adjudicated pairs-v2-human-adj label replaces the pair's pairs-v1-human ratings), so the counts
match what the harness and NDCG see. Human rater ids are pseudonymised (H1..Hn, sorted order).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.services.matching_evaluation import labels_for

POSITIVE = 2
UNSURE_MARK = "[unsure]"
V5_SOURCES = ("pairs-v5-ai-val", "pairs-v5-ai-train")
EXCLUDED_USE = "excluded by eligibility: not for ranker training or ranking evaluation"
DEFAULT_USE = "usable"
AI_PREFIX = "claude-code:"


def coverage(labels: Sequence[Any]) -> dict[str, int]:
    """Pairs and the campaigns with at least one positive of each kind (the ones NDCG counts)."""
    by: dict[Any, list[Any]] = defaultdict(list)
    for lb in labels:
        by[lb.campaign_id].append(lb)

    def any_(f) -> int:
        return sum(any(f(x) for x in g) for g in by.values())

    return {"pairs": len(labels), "campaigns": len(by),
            "creators": len({lb.creator_id for lb in labels}),
            "brand_positive_pairs": sum(lb.brand_rating >= POSITIVE for lb in labels),
            "creator_positive_pairs": sum(lb.creator_rating >= POSITIVE for lb in labels),
            "mutual_positive_pairs": sum(min(lb.brand_rating, lb.creator_rating) >= POSITIVE for lb in labels),
            "campaigns_with_mutual_positive": any_(lambda x: min(x.brand_rating, x.creator_rating) >= POSITIVE),
            "campaigns_with_brand_positive": any_(lambda x: x.brand_rating >= POSITIVE),
            "campaigns_with_creator_positive": any_(lambda x: x.creator_rating >= POSITIVE)}


def per_source(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Coverage per (split, source), each source on its own (no override across sources)."""
    keys = sorted({(r["ml_split"], r["label_source"]) for r in rows})
    out = []
    for split, src in keys:
        mine = [r for r in rows if r["label_source"] == src and r["ml_split"] == split]
        labels = labels_for(mine, split, sources=[src])
        out.append({"split": split, "label_source": src, "ratings": len(mine), **coverage(labels)})
    return out


def harness_view(rows: Sequence[Mapping[str, Any]], split: str) -> dict[str, Any]:
    """What the harness uses for a split today (its default sources)."""
    labels = labels_for(rows, split)
    return {"split": split, "sources": sorted({s for lb in labels for s in lb.sources}), **coverage(labels)}


def rater_aliases(rows: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """Human raters of pairs-v1-human -> H1..Hn (as in Stage 4); other non-AI raters -> R1..Rn."""
    rows = list(rows)
    people = {str(r["rater_id"]) for r in rows if not str(r["rater_id"]).startswith(AI_PREFIX)}
    humans = sorted({str(r["rater_id"]) for r in rows if r["label_source"] == "pairs-v1-human"} & people)
    alias = {r: f"H{i}" for i, r in enumerate(humans, 1)}
    alias.update({r: f"R{i}" for i, r in enumerate(sorted(people - set(humans)), 1)})
    return alias


def export_rows(rows: Sequence[Mapping[str, Any]], v5_status: Mapping[tuple[str, str], str]
                ) -> list[dict[str, Any]]:
    """One row per pair_labels row: ids, ratings, flags; no rationale text, raters pseudonymised."""
    alias = rater_aliases(rows)
    out = []
    for r in sorted(rows, key=lambda r: str(r["id"])):
        key = (str(r["campaign_id"]), str(r["creator_id"]))
        status = v5_status.get(key) if r["label_source"] in V5_SOURCES else None
        rater = str(r["rater_id"])
        out.append({"label_id": str(r["id"]), "label_source": r["label_source"], "ml_split": r["ml_split"],
                    "campaign_id": key[0], "creator_id": key[1],
                    "rater": rater if rater.startswith(AI_PREFIX) else alias[rater],
                    "rubric_version": r["rubric_version"],
                    "brand_rating": r["brand_rating"], "creator_rating": r["creator_rating"],
                    "mutually_relevant": bool(r["brand_rating"] >= POSITIVE and r["creator_rating"] >= POSITIVE),
                    "unsure": str(r.get("rationale") or "").startswith(UNSURE_MARK),
                    "v5_eligibility_status": status or "",
                    "use": EXCLUDED_USE if status == "EXCLUDED" else DEFAULT_USE})
    return out


def status_table(plans: Mapping[str, Mapping[str, Any]], ratings: Mapping[str, Mapping[str, Any]]
                 ) -> dict[str, dict[str, dict[str, int]]]:
    """{stage: {status: {pairs, brand_pos, creator_pos, mutual}}} on original cards."""
    out: dict[str, dict[str, dict[str, int]]] = {}
    for stage, doc in plans.items():
        t: dict[str, dict[str, int]] = defaultdict(lambda: {"pairs": 0, "brand_positive": 0,
                                                            "creator_positive": 0, "mutual_positive": 0})
        for cid, st in doc["status"].items():
            r = ratings[stage][cid]
            t[st]["pairs"] += 1
            t[st]["brand_positive"] += r["brand_rating"] >= POSITIVE
            t[st]["creator_positive"] += r["creator_rating"] >= POSITIVE
            t[st]["mutual_positive"] += min(r["brand_rating"], r["creator_rating"]) >= POSITIVE
        out[stage] = {k: dict(v) for k, v in sorted(t.items())}
    return out
