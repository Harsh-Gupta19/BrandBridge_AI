"""Matching v3 P4 + P5 (spec v1.1 section 10): validation metrics of every arm with both judges, the pre-registered
selection rule, RQ2-RQ4, the commercial ablation and the gold check. Pure, seeded; validation labels only.

- Each campaign's labelled pool (P3-A) is ordered by the arm's harness order in that condition (P2 ranked lists).
- NDCG@10 per campaign and question with gain = rating - 1 (v1's `ndcg_at_k`, i.e. DCG term 2^g - 1 as in v1 / v2);
  undefined (every rating 1) campaigns are left out and counted. P@5 = share of the top 5 rated >= 4; top-3 mean
  rating; rank (1-based, in the pool order) of the first creator with the campaign's highest rating.
- Paired bootstrap over campaigns (v1's `paired_difference`), 2,000 resamples, seed 20261202, 95 % percentile CI.
- Source (owner's choice, R06): the campaign's gold flag (gold / non-gold), the strata the sample and split used; v2's
  v4 / v5 / pool are pair label sets that do not exist for v3 labels.
- Selection (validation, X vs B0, normal = warm): (1) content_fit NDCG gain CI low > 0; (2) brand_overall and
  creator_accept gain CI high > 0; (3) no source with an NDCG drop > 0.01 whose CI excludes 0 (any question); (4) 1-3
  for Judge A and Judge B separately; (5) rule 1 in the cold condition, or a larger cold than normal gain (point
  estimates), for each judge. Several pass: largest Judge A content_fit gain; within 0.005 the simpler arm
  (CF2 > CF1 > HY). None: B0.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from app.ml.evaluation.metrics import bootstrap, ndcg_at_k, paired_difference
from app.ml.training.matching_experiment.scoring import combine
from app.ml.training.matching_v3.p3b import QUESTIONS

ARMS = ("B0", "CF1", "CF2", "HY", "CF1-FI", "CF1-NC")
CANDIDATES = ("CF1", "CF2", "HY")  # CF1-FI and CF1-NC are descriptive only
SIMPLER = ("CF2", "CF1", "HY")  # tie order, simplest first
CONDITIONS = ("warm", "cold")  # warm = the normal condition
NORMAL, COLD = CONDITIONS
JUDGES = ("A", "B")
METRICS = ("ndcg10", "p5", "top3", "best_rank")
K = 10
P_K = 5
TOP = 3
POSITIVE = 4
RESAMPLES = 2000
SEED = 20261202
TIE = 0.005
SOURCE_DROP = 0.01

Labels = Mapping[tuple[str, str], Mapping[str, int]]  # (campaign, creator) -> {question: rating}
Orders = Mapping[str, Sequence[str]]  # campaign -> creators in the arm's order


def question_metrics(ratings: Sequence[int]) -> dict[str, float | None]:
    """The four metrics of one ranked list of 1-5 ratings."""
    top5 = ratings[:P_K]
    best = max(ratings)
    return {"ndcg10": ndcg_at_k([r - 1 for r in ratings], K),
            "p5": sum(r >= POSITIVE for r in top5) / len(top5),
            "top3": math.fsum(ratings[:TOP]) / len(ratings[:TOP]),
            "best_rank": float(ratings.index(best) + 1)}


def per_campaign(orders: Orders, labels: Labels) -> dict[str, dict[str, dict[str, float | None]]]:
    """{campaign: {question: metrics}} over each campaign's labelled creators, in the arm's order."""
    out = {}
    for cid in sorted(orders):
        pool = [pid for pid in orders[cid] if (cid, pid) in labels]
        if pool:
            out[cid] = {q: question_metrics([labels[(cid, p)][q] for p in pool]) for q in QUESTIONS}
    return out


def values(per: Mapping[str, Mapping[str, Mapping[str, float | None]]], q: str, metric: str,
           campaigns: Iterable[str] | None = None) -> dict[str, float | None]:
    keep = set(per) if campaigns is None else set(campaigns)
    return {c: v[q][metric] for c, v in per.items() if c in keep}


def summary(per, q: str, metric: str, campaigns: Iterable[str] | None = None) -> dict[str, Any]:
    vals = values(per, q, metric, campaigns)
    return bootstrap(vals, resamples=RESAMPLES, seed=SEED).as_dict() | {
        "undefined": sum(v is None for v in vals.values())}


def diff(per_a, per_b, q: str, metric: str, campaigns: Iterable[str] | None = None) -> dict[str, Any]:
    """b - a, paired over campaigns where both are defined."""
    return paired_difference(values(per_a, q, metric, campaigns), values(per_b, q, metric, campaigns),
                             resamples=RESAMPLES, seed=SEED).as_dict()


def gain_of_gains(per: Mapping[str, Mapping[str, Any]], arm: str, base: str, q: str, metric: str = "ndcg10",
                  campaigns: Iterable[str] | None = None) -> dict[str, Any]:
    """Cold gain minus normal gain of arm over base, paired over campaigns (RQ4); per = {(arm, cond): per_campaign}."""
    def gain(cond: str) -> dict[str, float | None]:
        a, b = values(per[(base, cond)], q, metric, campaigns), values(per[(arm, cond)], q, metric, campaigns)
        return {c: (None if a[c] is None or b.get(c) is None else b[c] - a[c]) for c in a}
    return paired_difference(gain(NORMAL), gain(COLD), resamples=RESAMPLES, seed=SEED).as_dict()


# ---- selection rule -----------------------------------------------------------------------------------------------
def _low(d: Mapping[str, Any]) -> float | None:
    return d["ci95"][0]


def _high(d: Mapping[str, Any]) -> float | None:
    return d["ci95"][1]


def judge_rules(per: Mapping[tuple[str, str], Mapping[str, Any]], arm: str,
                sources: Mapping[str, Sequence[str]]) -> dict[str, Any]:
    """Rules 1, 2, 3 and 5 for one judge; per = {(arm, cond): per_campaign}."""
    base_w, arm_w = per[("B0", NORMAL)], per[(arm, NORMAL)]
    gains = {q: diff(base_w, arm_w, q, "ndcg10") for q in QUESTIONS}
    cold = diff(per[("B0", COLD)], per[(arm, COLD)], "content_fit", "ndcg10")
    r1 = _low(gains["content_fit"]) is not None and _low(gains["content_fit"]) > 0
    r2 = all(_high(gains[q]) is not None and _high(gains[q]) > 0 for q in ("brand_overall", "creator_accept"))
    drops = {}
    for name, campaigns in sources.items():
        for q in QUESTIONS:
            d = diff(base_w, arm_w, q, "ndcg10", campaigns)
            drops[f"{name}:{q}"] = {**d, "significant_drop": (d["mean"] is not None and d["mean"] < -SOURCE_DROP
                                                              and _high(d) is not None and _high(d) < 0)}
    r3 = not any(x["significant_drop"] for x in drops.values())
    r5_cold_ci = _low(cold) is not None and _low(cold) > 0
    r5_larger = (cold["mean"] is not None and gains["content_fit"]["mean"] is not None
                 and cold["mean"] > gains["content_fit"]["mean"])
    return {"gains": gains, "cold_content_fit_gain": cold, "per_source": drops,
            "rule1": r1, "rule2": r2, "rule3": r3, "rule5": r5_cold_ci or r5_larger,
            "rule5_cold_ci_above_0": r5_cold_ci, "rule5_cold_gain_larger": r5_larger}


def arm_rules(per_by_judge: Mapping[str, Mapping[tuple[str, str], Mapping[str, Any]]], arm: str,
              sources: Mapping[str, Sequence[str]]) -> dict[str, Any]:
    """Every rule for one arm: per judge, rule 4 (1-3 for both judges), rule 5 for both judges, passed."""
    by = {j: judge_rules(per_by_judge[j], arm, sources) for j in JUDGES}
    rule4 = all(by[j][r] for j in JUDGES for r in ("rule1", "rule2", "rule3"))
    rule5 = all(by[j]["rule5"] for j in JUDGES)
    return {"judges": by, "rule4": rule4, "rule5": rule5, "passed": rule4 and rule5}


def select(rules: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """The selected arm: among passing candidates the largest Judge A content_fit gain; within TIE of it, the
    simplest (CF2 > CF1 > HY). None passing: B0."""
    passing = [a for a in CANDIDATES if rules[a]["passed"]]
    if not passing:
        return {"selected": "B0", "passing": [], "reason": "no arm passes every rule; B0 stays (no change)"}
    gain = {a: rules[a]["judges"]["A"]["gains"]["content_fit"]["mean"] for a in passing}
    best = max(gain.values())
    tied = [a for a in passing if best - gain[a] < TIE]
    chosen = min(tied, key=SIMPLER.index)
    return {"selected": chosen, "passing": passing, "judge_a_content_fit_gain": gain, "tied_within": tied,
            "reason": "largest Judge A content_fit gain" + (" (tie -> simpler arm)" if len(tied) > 1 else "")}


# ---- gold check ---------------------------------------------------------------------------------------------------
def harmonic(sb: float, sc: float) -> float:
    """Sr as production combines it (scoring-v2 `combine: harmonic`)."""
    return combine(sb, sc, "harmonic", 0.6)


def gold_order(rows: Sequence[Mapping[str, Any]], ca: Mapping[str, float], ca_gold: Mapping[str, float],
               ca_weight: float, sr: Callable[[float, float], float] = harmonic) -> list[str]:
    """CF1's order with derived CA replaced by gold CA: Sb + w * (gold - derived), the same Sc and gate; ties keep the
    derived order. `rows`: the campaign's CF1 rows (creator_pid, sb, sc, gate_pass) in CF1 rank order."""
    scored = []
    for i, r in enumerate(rows):
        pid = r["creator_pid"]
        g = ca_gold.get(pid)
        sb = r["sb"] + (ca_weight * (g - ca[pid]) if g is not None else 0.0)
        scored.append((not r["gate_pass"], -sr(sb, r["sc"]), i, pid))
    return [pid for *_, pid in sorted(scored)]


def overlap(a: Sequence[str], b: Sequence[str], k: int = K) -> dict[str, float]:
    sa, sb = set(a[:k]), set(b[:k])
    return {"shared": len(sa & sb), "jaccard": len(sa & sb) / len(sa | sb) if sa | sb else 1.0}


# ---- descriptive helpers ------------------------------------------------------------------------------------------
def rank_moves(orders_a: Orders, orders_b: Orders) -> dict[tuple[str, str], tuple[int, int]]:
    """{(campaign, creator): (rank under a, rank under b)}, 1-based, over the full lists."""
    out = {}
    for cid in orders_a:
        ra = {p: i + 1 for i, p in enumerate(orders_a[cid])}
        rb = {p: i + 1 for i, p in enumerate(orders_b[cid])}
        out.update({(cid, p): (ra[p], rb[p]) for p in ra if p in rb})
    return out
