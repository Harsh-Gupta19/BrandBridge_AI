"""Matching v3 P2 (spec v1.1 sections 6-8): CA for every sampled pair, the arms in both conditions, the P2 report.

Files only: the P0 sample, requirements and eligibility runs, the P2 DB run (warm / cold content-off features and the
price_check asks), the NEW-bundle predictions and v1's post vectors (each checked against its recorded SHA-256), and
the pinned encoder for the gold requirement texts. No labels are read. Writes one private run folder.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from itertools import combinations
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from app.ml.training.matching_experiment.metrics import rank_key
from app.ml.training.matching_v2.posts import quantiles
from app.ml.training.matching_v3 import arms as ar
from app.ml.training.matching_v3 import content_alignment as ca
from app.ml.training.matching_v3 import eligibility as el

CONDITIONS = ("warm", "cold")
TOP_K = 10
GATE_2_COMPONENTS = ("sub", "best_post")
GATE_2_THRESHOLD = 0.80
DA_FLAG = 0.80


# ---- statistics ------------------------------------------------------------------------------------------------------
def average_ranks(values: Sequence[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return ranks


def spearman(x: Sequence[float], y: Sequence[float]) -> float | None:
    """Spearman's rho (Pearson on average ranks); None with < 3 pairs or a constant side."""
    if len(x) != len(y):
        raise ValueError("x and y differ in length")
    if len(x) < 3:
        return None
    rx, ry = average_ranks(x), average_ranks(y)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    sxy = math.fsum((a - mx) * (b - my) for a, b in zip(rx, ry, strict=True))
    sxx = math.fsum((a - mx) ** 2 for a in rx)
    syy = math.fsum((b - my) ** 2 for b in ry)
    return None if sxx == 0 or syy == 0 else sxy / math.sqrt(sxx * syy)


def jaccard(a: Sequence[str], b: Sequence[str]) -> float:
    sa, sb = set(a), set(b)
    return 1.0 if not sa and not sb else len(sa & sb) / len(sa | sb)


def median(values: Sequence[float]) -> float | None:
    s = sorted(values)
    if not s:
        return None
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


# ---- per campaign ----------------------------------------------------------------------------------------------------
def pool(rows: Sequence[Mapping[str, Any]], floors: Mapping[str, float | None], offered: float | None) -> list[dict]:
    """The campaign's eligible pool: scored, ELIGIBLE / REVIEW under the 13 rules, and past the budget filter."""
    return [dict(r) for r in rows if r["scored"] and r["status"] in el.POOL_STATUSES
            and el.budget_pass(floors.get(r["creator_pid"]), offered)]


def campaign_alignment(pids: Sequence[str], evidence: Mapping[str, Mapping[str, list]],
                       post_vectors: Mapping[str, np.ndarray], fields: Mapping[str, Sequence[str]],
                       requirement: np.ndarray) -> dict[str, dict[str, Any]]:
    """Per pool creator: the six components, CA and CA without format / intent."""
    empty = {d: [] for d in ca.DIMENSION.values()}
    raw = {p: ca.best_post_raw(post_vectors.get(p), requirement) for p in pids}
    pct = ca.best_post_pool(raw)
    out = {}
    for p in pids:
        parts = ca.components(evidence.get(p, empty), fields, pct[p])
        out[p] = {"parts": parts, "best_post_raw": raw[p], "ca": ca.combine(parts),
                  "ca_fi": ca.combine(parts, ca.WITHOUT_FI), "ca_nc": ca.combine(parts, ca.WITHOUT_COMMERCIAL)}
    return out


def score_arms(row: Mapping[str, Any], ca_value: float, ca_fi: float, ca_nc: float, da_value: float,
               weights: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {"B0": ar.score_b0(row, weights),
            "CF1": ar.score_cf(row, ca_value, da_value, weights, ar.CF1_BRAND),
            "CF2": ar.score_cf(row, ca_value, da_value, weights, ar.CF2_BRAND),
            "HY": ar.score_hy(row, ca_value, weights),
            "CF1-FI": ar.score_cf(row, ca_fi, da_value, weights, ar.CF1_BRAND),
            "CF1-NC": ar.score_cf(row, ca_nc, da_value, weights, ar.CF1_BRAND)}


def ranked(rows: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The harness order (gate-passing first, Sr high first, tie order)."""
    return sorted(rows, key=rank_key)


def by_sr(rows: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Sr alone (production Discover: below-gate creators keep their place and get a badge)."""
    return sorted(rows, key=lambda r: rank_key(r, gate=False))


def gate_stats(per_campaign: Sequence[Sequence[Mapping[str, Any]]], k: int = TOP_K) -> dict[str, Any]:
    """Gate pass share over pool pairs, and in the top k under the harness order and under Sr alone, with the mean
    Sb / Sc of those top k. `per_campaign`: one list of scored rows (sb, sc, sr, gate_pass, tie_order) per campaign."""
    rows = [r for c in per_campaign for r in c]
    out: dict[str, Any] = {"pool_pass_share": round(sum(r["gate_pass"] for r in rows) / len(rows), 4)}
    for name, order in (("top10_harness", ranked), ("top10_sr_only", by_sr)):
        top = [r for c in per_campaign for r in order(c)[:k]]
        out[name] = {"pass_share": round(sum(r["gate_pass"] for r in top) / len(top), 4),
                     "mean_sb": round(math.fsum(r["sb"] for r in top) / len(top), 4),
                     "mean_sc": round(math.fsum(r["sc"] for r in top) / len(top), 4)}
    return out


def commercial_profile(evidence: Mapping[str, Mapping[str, list]],
                       requirements: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Campaigns' derived commercial_intent values, and creators' confidence-weighted post shares per value."""
    values = Counter(v for r in requirements.values() for v in r["derived"]["commercial_intents"])
    sets = Counter("+".join(sorted(r["derived"]["commercial_intents"])) for r in requirements.values())
    shares: dict[str, list[float]] = defaultdict(list)
    creators = [e["commercial_intent"] for e in evidence.values() if e["commercial_intent"]]
    names = sorted({v for items in creators for v, _ in items})
    for items in creators:
        for v in names:
            shares[v].append(ca.weighted_share(items, [v]))
    return {"campaigns": len(requirements), "campaign_values": dict(values.most_common()),
            "campaign_value_sets": dict(sets.most_common()),
            "creators": len(creators),
            "creator_post_share_by_value": {v: quantiles(shares[v]) for v in names},
            "creators_with_any_non_organic_post": sum(any(v != "organic" for v, _ in items) for items in creators)}


# ---- report pieces ---------------------------------------------------------------------------------------------------
def component_coverage(pairs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Share of pairs where each component is present, and where none is (CA = 0.5)."""
    n = len(pairs)
    out = {k: round(sum(p["parts"][k] is not None for p in pairs) / n, 4) if n else None for k in ca.COMPONENTS}
    out["none_present"] = round(sum(all(v is None for v in p["parts"].values()) for p in pairs) / n, 4) if n else None
    out["pairs"] = n
    return out


def field_coverage(fields_by_campaign: Mapping[str, Mapping[str, Sequence[str]]]) -> dict[str, Any]:
    """Share of campaigns with a non-empty field per CA dimension."""
    n = len(fields_by_campaign)
    keys = ("subcategories", "formats_wanted", "formats_not_wanted", "intents", "commercial_intents", "subject_tags")
    return {"campaigns": n, **{k: round(sum(bool(f.get(k)) for f in fields_by_campaign.values()) / n, 4)
                               for k in keys}}


def da_distribution(values: Sequence[tuple[float, bool]]) -> dict[str, Any]:
    """(DA, missing) pairs: quantiles, share exactly 1, share missing (DA = 0.5 by rule)."""
    n = len(values)
    if not n:
        return {"pairs": 0}
    exactly_one = sum(v == 1.0 for v, _ in values) / n
    return {"pairs": n, "share_exactly_1": round(exactly_one, 4),
            "share_missing": round(sum(m for _, m in values) / n, 4),
            "flag_over_80pct_exactly_1": exactly_one > DA_FLAG,
            "quantiles": quantiles([v for v, _ in values])}


def mean_jaccard(lists: Mapping[str, Mapping[str, list[str]]], k: int = TOP_K) -> dict[str, float]:
    """Mean top-k Jaccard per arm pair over campaigns; `lists` = campaign -> arm -> ranked pids."""
    arm_names = sorted({a for per in lists.values() for a in per}, key=ar.ARMS.index)
    out = {}
    for a, b in combinations(arm_names, 2):
        vals = [jaccard(per[a][:k], per[b][:k]) for per in lists.values()]
        out[f"{a}|{b}"] = round(sum(vals) / len(vals), 4)
    return out


def write_parquet(rows: Sequence[Mapping[str, Any]], path: Path) -> None:
    pq.write_table(pa.Table.from_pylist(list(rows)), path, compression="zstd")


# ---- run -------------------------------------------------------------------------------------------------------------
def build(*, sample: Sequence[Mapping[str, Any]], requirements: Mapping[str, Mapping[str, Any]],
          requirement_vectors: np.ndarray, gold_vectors: Mapping[str, np.ndarray],
          features: Mapping[str, Sequence[Mapping[str, Any]]], asks: Mapping[str, Mapping[str, float | None]],
          floors: Mapping[str, float | None], offers: Mapping[str, float | None],
          evidence: Mapping[str, Mapping[str, list]], post_vectors: Mapping[str, np.ndarray],
          weights: Mapping[str, Any], log: Callable[[str], None] = lambda _: None) -> dict[str, Any]:
    """Everything P2 computes, in memory: pair rows, ranked rows and the report."""
    by_campaign = {c: defaultdict(list) for c in CONDITIONS}
    for cond in CONDITIONS:
        for r in features[cond]:
            by_campaign[cond][r["campaign_id"]].append(r)
    entries = {e["campaign_id"]: e for e in sample}
    pair_rows, ranked_rows, lists = [], [], {c: {} for c in CONDITIONS}
    spearman_pairs: list[tuple[float, float]] = []
    spearman_by_campaign: list[float] = []
    gold_agreement: list[tuple[float, float]] = []
    da_by_objective: dict[str, list[tuple[float, bool]]] = defaultdict(list)
    pairs_by_objective: dict[str, list[dict]] = defaultdict(list)
    all_pairs: list[dict] = []
    pool_sizes = []
    ca_identical = 0
    gate_rows: dict[str, dict[str, list]] = {c: defaultdict(list) for c in CONDITIONS}
    for i, cid in enumerate(sorted(entries)):
        entry, req = entries[cid], requirements[cid]
        offered = offers.get(cid)
        warm = pool(by_campaign["warm"][cid], floors, offered)
        cold = {r["creator_pid"]: r for r in pool(by_campaign["cold"][cid], floors, offered)}
        if {r["creator_pid"] for r in warm} != set(cold):
            raise ValueError(f"campaign {i}: the pool differs between conditions")
        pids = [r["creator_pid"] for r in warm]
        pool_sizes.append(len(pids))
        derived = campaign_alignment(pids, evidence, post_vectors, req["derived"],
                                     requirement_vectors[req["text_vector_ref"]])
        derived_cold = campaign_alignment(sorted(cold), evidence, post_vectors, req["derived"],
                                          requirement_vectors[req["text_vector_ref"]])
        ca_identical += sum(derived_cold[p]["ca"] == derived[p]["ca"] and derived_cold[p]["ca_fi"] == derived[p]["ca_fi"]
                            for p in pids)
        gold = (campaign_alignment(pids, evidence, post_vectors, req["gold"], gold_vectors[cid])
                if "gold" in req else None)
        objective = warm[0]["objective"] if warm else None
        scored = {c: [] for c in CONDITIONS}
        for r in warm:
            p = r["creator_pid"]
            a = derived[p]
            ask = asks.get(cid, {}).get(p)
            da_value = ar.da(offered, ask)
            da_missing = offered is None or ask is None or ask <= 0
            da_by_objective[objective].append((da_value, da_missing))
            pair = {"campaign_id": cid, "split": entry["split"], "gold": entry["gold"], "objective": objective,
                    "creator_pid": p, **{f"c_{k}": v for k, v in a["parts"].items()},
                    "best_post_raw": a["best_post_raw"], "ca": a["ca"], "ca_fi": a["ca_fi"], "ca_nc": a["ca_nc"],
                    "ca_gold": gold[p]["ca"] if gold else None, "da": da_value, "da_missing": da_missing,
                    "offered": offered, "ask": ask}
            pair_rows.append(pair)
            all_pairs.append(a)
            pairs_by_objective[objective].append(a)
            if gold:
                gold_agreement.append((a["ca"], gold[p]["ca"]))
            for cond, row in (("warm", r), ("cold", cold[p])):
                for arm, s in score_arms(row, a["ca"], a["ca_fi"], a["ca_nc"], da_value, weights).items():
                    scored[cond].append({"arm": arm, "creator_pid": p, "scored": True, "tie_order": row["tie_order"],
                                         **s})
        b0 = {s["creator_pid"]: s["sb"] for s in scored["warm"] if s["arm"] == "B0"}
        xs = [derived[p]["ca"] for p in pids]
        ys = [b0[p] for p in pids]
        spearman_pairs.extend(zip(xs, ys, strict=True))
        rho = spearman(xs, ys)
        if rho is not None:
            spearman_by_campaign.append(rho)
        for cond in CONDITIONS:
            per_arm: dict[str, list[str]] = {}
            for arm in ar.ARMS:
                order = ranked([s for s in scored[cond] if s["arm"] == arm])
                per_arm[arm] = [s["creator_pid"] for s in order]
                ranked_rows.extend({"condition": cond, "campaign_id": cid, "split": entry["split"], "arm": arm,
                                    "rank": n + 1, "creator_pid": s["creator_pid"], "sb": s["sb"], "sc": s["sc"],
                                    "sr": s["sr"], "gate_pass": s["gate_pass"]} for n, s in enumerate(order))
            lists[cond][cid] = per_arm
            for arm in ar.ARMS:
                gate_rows[cond][arm].append([s for s in scored[cond] if s["arm"] == arm])
        log(f"campaign {i + 1}/{len(entries)}: pool {len(pids)}")

    coverage = component_coverage(all_pairs)
    by_objective = {o: component_coverage(v) for o, v in sorted(pairs_by_objective.items(), key=lambda kv: str(kv[0]))}
    gate_2 = {"threshold": GATE_2_THRESHOLD, "coverage": {k: coverage[k] for k in GATE_2_COMPONENTS}}
    gate_2["passed"] = all(v >= GATE_2_THRESHOLD for v in gate_2["coverage"].values())
    ca_values = [a["ca"] for a in all_pairs]
    report = {
        "campaigns": len(entries), "pairs": len(all_pairs),
        "pool_size": {"min": min(pool_sizes), "median": median(pool_sizes), "max": max(pool_sizes)},
        "component_coverage": coverage,
        "component_coverage_by_objective": by_objective,
        "field_coverage_derived": field_coverage({c: requirements[c]["derived"] for c in entries}),
        "field_coverage_gold": field_coverage({c: requirements[c]["gold"] for c in entries
                                               if "gold" in requirements[c]}),
        "ca_distribution": {"all": quantiles(ca_values), "without_format_intent": quantiles([a["ca_fi"]
                                                                                            for a in all_pairs]),
                            "share_exactly_0_5": round(sum(v == 0.5 for v in ca_values) / len(ca_values), 4),
                            "components": {k: quantiles([a["parts"][k] for a in all_pairs if a["parts"][k] is not None])
                                           for k in ca.COMPONENTS}},
        "spearman_ca_vs_b0_sb": {"pooled_pairs": spearman([x for x, _ in spearman_pairs],
                                                          [y for _, y in spearman_pairs]),
                                 "per_campaign_median": median(spearman_by_campaign),
                                 "per_campaign_quantiles": quantiles(spearman_by_campaign),
                                 "campaigns": len(spearman_by_campaign)},
        "ca_derived_vs_gold": {"pairs": len(gold_agreement),
                               "spearman": spearman([x for x, _ in gold_agreement], [y for _, y in gold_agreement]),
                               "mean_abs_difference": round(math.fsum(abs(x - y) for x, y in gold_agreement)
                                                            / len(gold_agreement), 4) if gold_agreement else None},
        "top10_jaccard": {cond: mean_jaccard(lists[cond]) for cond in CONDITIONS},
        "top10_jaccard_warm_vs_cold": {arm: round(sum(jaccard(lists["warm"][c][arm][:TOP_K],
                                                              lists["cold"][c][arm][:TOP_K]) for c in entries)
                                                      / len(entries), 4) for arm in ar.ARMS},
        "da_distribution": {"all": da_distribution([x for v in da_by_objective.values() for x in v]),
                            "by_objective": {str(o): da_distribution(v) for o, v in sorted(da_by_objective.items(),
                                                                                           key=lambda kv: str(kv[0]))}},
        "gate_2": gate_2,
        "gate_0_5": {cond: {arm: gate_stats(gate_rows[cond][arm]) for arm in ar.ARMS} for cond in CONDITIONS},
        "commercial": commercial_profile(evidence, {c: requirements[c] for c in entries}),
        "ca_distribution_without_commercial": quantiles([a["ca_nc"] for a in all_pairs]),
        "ca_identical_in_both_conditions": {"pairs": len(all_pairs), "identical": ca_identical},
    }
    report["campaigns_by_objective"] = dict(sorted(Counter(
        str(next((r["objective"] for r in by_campaign["warm"][c] if r["scored"]), None)) for c in entries).items()))
    return {"pairs": pair_rows, "ranked": ranked_rows, "report": report}
