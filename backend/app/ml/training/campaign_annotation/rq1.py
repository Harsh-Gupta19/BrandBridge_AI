"""RQ1: agreement of Claude's campaign fields (guide v2.1) with the gold briefs, and Gate 1 (plan spec sections 9, 11).
Pure.

Per dimension: set-valued F1, micro over campaigns (true positives, false positives and false negatives summed over
campaigns; `not_stated` = the empty set, so a campaign both sides leave not stated adds nothing), with a 95 %
percentile CI from resampling campaigns (micro F1 recomputed on each resample). Where values are ranked (editorial
formats), top-1 match: the first value agrees, `not_stated` counting as its own value, as a share of campaigns.
Disagreements are counted as aggregates (values Claude missed, values Claude added, top-1 swaps); never per campaign.
"""

from __future__ import annotations

import math
import random
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.ml.training.campaign_annotation.config import DIMENSIONS

NOT_STATED = "not_stated"
RANKED = ("editorial_formats",)
GATE_1_MIN_F1 = 0.6
RESAMPLES = 2000
SEED = 20261201


def claude_values(record: Mapping[str, Any], dimension: str) -> list[str]:
    """Claude's ids for a dimension, in order ([] for not stated)."""
    value = record.get(dimension)
    if value is None or value == NOT_STATED:
        return []
    return [v["id"] if isinstance(v, Mapping) else str(v) for v in value]


def gold_values(marks: Mapping[str, Any], dimension: str) -> list[str]:
    """The gold ids for a dimension, in order ([] for not stated). An unmarked dimension is refused."""
    value = marks.get(dimension)
    if value is None or value == [] or value == "":
        raise ValueError(f"gold mark missing for {dimension}")
    return [] if value == NOT_STATED else [str(v) for v in value]


@dataclass(frozen=True)
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    def __add__(self, other: Counts) -> Counts:
        return Counts(self.tp + other.tp, self.fp + other.fp, self.fn + other.fn)


def set_counts(predicted: Iterable[str], gold: Iterable[str]) -> Counts:
    p, g = set(predicted), set(gold)
    return Counts(len(p & g), len(p - g), len(g - p))


def micro_f1(counts: Iterable[Counts]) -> float | None:
    """Micro F1 of summed counts; None when both sides are empty everywhere (nothing to agree on)."""
    total = sum(counts, Counts())
    denominator = 2 * total.tp + total.fp + total.fn
    return None if denominator == 0 else 2 * total.tp / denominator


def top1(values: Sequence[str]) -> str:
    return values[0] if values else NOT_STATED


def percentile_ci(stats: Sequence[float]) -> tuple[float, float]:
    s = sorted(stats)
    return s[int(0.025 * (len(s) - 1))], s[math.ceil(0.975 * (len(s) - 1))]


def bootstrap_f1(per_campaign: Sequence[Counts], *, resamples: int = RESAMPLES, seed: int = SEED) -> tuple | None:
    """95 % CI of micro F1 from resampling campaigns (resamples with no positives on either side are skipped)."""
    if not per_campaign:
        return None
    rng = random.Random(seed)
    n = len(per_campaign)
    stats = []
    for _ in range(resamples):
        f1 = micro_f1(per_campaign[rng.randrange(n)] for _ in range(n))
        if f1 is not None:
            stats.append(f1)
    return percentile_ci(stats) if stats else None


def bootstrap_share(hits: Sequence[bool], *, resamples: int = RESAMPLES, seed: int = SEED) -> tuple | None:
    """95 % CI of a share from resampling campaigns."""
    if not hits:
        return None
    rng = random.Random(seed)
    n = len(hits)
    return percentile_ci([sum(hits[rng.randrange(n)] for _ in range(n)) / n for _ in range(resamples)])


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 3)


def agreement(pairs: Sequence[tuple[list[str], list[str]]], ranked: bool, *, resamples: int = RESAMPLES,
              seed: int = SEED) -> dict[str, Any]:
    """F1 (and top-1 where ranked) of (claude, gold) value lists, one pair per campaign."""
    counts = [set_counts(c, g) for c, g in pairs]
    total = sum(counts, Counts())
    ci = bootstrap_f1(counts, resamples=resamples, seed=seed)
    out: dict[str, Any] = {
        "n": len(pairs), "f1": _r(micro_f1(counts)), "f1_ci95": None if ci is None else [_r(ci[0]), _r(ci[1])],
        "precision": _r(total.tp / (total.tp + total.fp)) if total.tp + total.fp else None,
        "recall": _r(total.tp / (total.tp + total.fn)) if total.tp + total.fn else None,
        "tp": total.tp, "fp": total.fp, "fn": total.fn,
        "both_not_stated": sum(not c and not g for c, g in pairs),
        "not_stated_claude": sum(not c for c, _ in pairs), "not_stated_gold": sum(not g for _, g in pairs)}
    if ranked:
        hits = [top1(c) == top1(g) for c, g in pairs]
        ci1 = bootstrap_share(hits, resamples=resamples, seed=seed)
        out["top1"] = _r(sum(hits) / len(hits)) if hits else None
        out["top1_ci95"] = None if ci1 is None else [_r(ci1[0]), _r(ci1[1])]
    return out


def disagreements(pairs: Sequence[tuple[list[str], list[str]]], ranked: bool, top: int = 8) -> dict[str, Any]:
    """The most frequent disagreements, as counts over campaigns: values in gold that Claude missed, values Claude
    added, and (where ranked) top-1 swaps gold -> Claude."""
    missed, added, swaps = Counter(), Counter(), Counter()
    for c, g in pairs:
        missed.update(set(g) - set(c))
        added.update(set(c) - set(g))
        if not g and c:
            missed[NOT_STATED + " (gold)"] += 1
        if not c and g:
            added[NOT_STATED + " (claude)"] += 1
        if ranked and top1(c) != top1(g):
            swaps[f"{top1(g)} -> {top1(c)}"] += 1
    out = {"missed_by_claude": missed.most_common(top), "added_by_claude": added.most_common(top)}
    if ranked:
        out["top1_swaps_gold_to_claude"] = swaps.most_common(top)
    return out


def rq1(claude: Mapping[str, Mapping[str, Any]], gold: Mapping[str, Mapping[str, Any]],
        strata: Mapping[str, Mapping[str, str]], *, resamples: int = RESAMPLES, seed: int = SEED) -> dict[str, Any]:
    """The RQ1 report. `claude`: campaign -> annotation record; `gold`: campaign -> gold marks; `strata`: campaign ->
    {split, style}. Every gold campaign must have a Claude record and a stratum."""
    refs = sorted(gold)
    missing = [r for r in refs if r not in claude or r not in strata]
    if missing:
        raise ValueError(f"{len(missing)} gold campaigns have no Claude record or stratum")
    out: dict[str, Any] = {"campaigns": len(refs), "dimensions": {}, "by_split": {}, "by_style": {},
                           "disagreements": {}}
    groups = {"by_split": Counter(strata[r]["split"] for r in refs), "by_style": Counter(strata[r]["style"] for r in refs)}
    for dimension in DIMENSIONS:
        ranked = dimension in RANKED
        pairs = {r: (claude_values(claude[r], dimension), gold_values(gold[r], dimension)) for r in refs}
        out["dimensions"][dimension] = agreement([pairs[r] for r in refs], ranked, resamples=resamples, seed=seed)
        out["disagreements"][dimension] = disagreements([pairs[r] for r in refs], ranked)
        for view, key in (("by_split", "split"), ("by_style", "style")):
            out[view].setdefault(dimension, {})
            for group in sorted(groups[view]):
                chosen = [pairs[r] for r in refs if strata[r][key] == group]
                out[view][dimension][group] = agreement(chosen, ranked, resamples=resamples, seed=seed)
    out["group_sizes"] = {view: dict(sorted(c.items())) for view, c in groups.items()}
    return out


def gate_1(report: Mapping[str, Any], threshold: float = GATE_1_MIN_F1) -> dict[str, Any]:
    """Gate 1: a dimension passes when its F1 (point estimate) vs gold is >= threshold; the others are dropped from all
    arms. An undefined F1 (nothing on either side) fails."""
    f1 = {d: v["f1"] for d, v in report["dimensions"].items()}
    dropped = sorted(d for d, v in f1.items() if v is None or v < threshold)
    return {"threshold": threshold, "f1": f1, "passed": sorted(d for d in f1 if d not in dropped), "dropped": dropped}
