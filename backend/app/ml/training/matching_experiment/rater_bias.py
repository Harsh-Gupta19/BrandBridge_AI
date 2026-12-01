"""MQ8 rater bias, label-only statistics (M20): rater leniency per side, and the Stage 4 judge vs the human
test raters (mean signed difference per side, and where they disagree). No ranking is scored here.

Human test ratings come from the frozen label file (raters pseudonymised there); the judge's Stage 4 test
ratings are read only after their sealed SHA-256 is checked (M15). One rating per rater and pair: the
first in file order, as the noise ceiling takes it (M38).
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

POSITIVE = 2
SIDES = ("brand", "creator")


class SealError(ValueError):
    """The judge's test ratings differ from the sealed file."""


def leniency(ratings: Sequence[tuple[float, float]]) -> dict[str, Any]:
    """Count, mean rating and positive rate (>= 2) per side, and the mutual positive rate."""
    n = len(ratings)
    if not n:
        return {"n": 0}

    def mean(values: Sequence[float]) -> float:
        return round(math.fsum(values) / n, 3)

    return {"n": n, "brand_mean": mean([b for b, _ in ratings]), "creator_mean": mean([c for _, c in ratings]),
            "brand_positive": mean([float(b >= POSITIVE) for b, _ in ratings]),
            "creator_positive": mean([float(c >= POSITIVE) for _, c in ratings]),
            "mutual_positive": mean([float(min(b, c) >= POSITIVE) for b, c in ratings])}


def leniency_table(test_rows: Sequence[Mapping[str, Any]], rated: Sequence[Any],
                   judge: Mapping[tuple[str, str], Mapping[str, Any]]) -> dict[str, Any]:
    """Leniency per test source and rater, per AI label source (usable train + validation), and the judge
    on the Stage 4 pairs."""
    groups: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for r in test_rows:
        pair = (r["brand_rating"], r["creator_rating"])
        groups[f"{r['label_source']} | all raters"].append(pair)
        groups[f"{r['label_source']} | {r['rater']}"].append(pair)
    for r in rated:
        groups[f"{r.label_source} (usable)"].append((r.brand_rating, r.creator_rating))
    groups["Stage 4 judge (test pairs)"] = [(float(v["brand_rating"]), float(v["creator_rating"])) for v in judge.values()]
    return {name: leniency(values) for name, values in sorted(groups.items())}


def first_per_rater(test_rows: Sequence[Mapping[str, Any]], source: str) -> dict[tuple[str, str], dict[str, tuple]]:
    """{(campaign, creator): {rater: (brand, creator)}}, each rater's first rating in file order."""
    out: dict[tuple[str, str], dict[str, tuple]] = defaultdict(dict)
    for r in test_rows:
        if r["label_source"] == source:
            out[(r["campaign_id"], r["creator_id"])].setdefault(r["rater"], (r["brand_rating"], r["creator_rating"]))
    return out


def signed(judge: Mapping[tuple[str, str], Mapping[str, Any]], human: Mapping[tuple[str, str], Mapping[str, tuple]],
           side: str) -> dict[str, Any]:
    """Judge - human on one side over every (pair, human rater): mean signed difference, the share of
    disagreements where the judge is higher, and the mean judge rating at each human rating."""
    index = SIDES.index(side)
    diffs, by_rater, by_level = [], defaultdict(list), defaultdict(list)
    for pair, raters in human.items():
        if pair not in judge:
            continue
        j = float(judge[pair][f"{side}_rating"])
        for rater, ratings in raters.items():
            h = float(ratings[index])
            diffs.append(j - h)
            by_rater[rater].append(j - h)
            by_level[int(h)].append(j)
    disagree = [d for d in diffs if d != 0]

    def mean(values: Sequence[float]) -> float | None:
        return round(math.fsum(values) / len(values), 3) if values else None

    return {"comparisons": len(diffs), "mean_signed_difference": mean(diffs),
            "disagreements": len(disagree), "disagreement_share": round(len(disagree) / len(diffs), 3) if diffs else None,
            "judge_higher_share_of_disagreements": round(sum(d > 0 for d in disagree) / len(disagree), 3) if disagree else None,
            "mean_signed_difference_when_disagreeing": mean(disagree),
            "by_rater": {r: {"n": len(v), "mean_signed_difference": mean(v)} for r, v in sorted(by_rater.items())},
            "judge_mean_by_human_rating": {str(level): {"n": len(v), "judge_mean": mean(v)}
                                           for level, v in sorted(by_level.items())}}


def sealed_judge(folder: Path) -> dict[tuple[str, str], dict[str, Any]]:
    """The Stage 4 judge ratings by (campaign, creator), refused unless the file matches its sealed SHA-256."""
    folder = Path(folder)
    sealed = (folder / "ratings.sha256").read_text().split()[0]
    if hashlib.sha256((folder / "ratings.json").read_bytes()).hexdigest() != sealed:
        raise SealError("the judge's test ratings differ from the sealed file (M15)")
    plan = json.loads((folder / "plan.json").read_text())
    ratings = json.loads((folder / "ratings.json").read_text())
    return {tuple(plan["pairs"][card]): r for card, r in ratings.items()}


def report(test_rows: Sequence[Mapping[str, Any]], rated: Sequence[Any], judge: Mapping[tuple[str, str], Mapping[str, Any]],
           human_source: str) -> dict[str, Any]:
    """The leniency table and the judge-vs-human comparison on the double-rated test pairs."""
    human = {p: v for p, v in first_per_rater(test_rows, human_source).items() if p in judge}
    return {"leniency": leniency_table(test_rows, rated, judge),
            "judge_vs_human": {"pairs": len(human), "campaigns": len({c for c, _ in human}),
                               **{side: signed(judge, human, side) for side in SIDES}}}
