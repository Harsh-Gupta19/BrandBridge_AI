"""Matching v2 P5 (plan spec sections 6, 7, 10): validation comparisons under the v1 selection rule, V3, ablations,
RQ2 part 2. Validation only; v2 judge labels (N11). Pure functions over cache rows.

The v1 rule (PREREGISTRATION_v2 section 8; v1 `selection.decide`), with the v2 sources: a change B over A is adopted only
if, on combined validation (v4 + v5 + pool, all creators), the paired 95 % CI of mutual NDCG@5 (B - A) is above 0, B's
point estimate is not lower on any source (v4, v5, pool), and neither side's NDCG@5 drops significantly. v1's metric
functions are reused (`metrics`, `diagnostics.decomposition`); only the source sets are v2's.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from app.ml.training.matching_experiment import metrics as mx
from app.ml.training.matching_experiment.diagnostics import decomposition
from app.ml.training.matching_experiment.scoring import combine

V4, V5, POOL = "v2-v4", "v2-v5", "v2-pool"
SOURCE_OF = {"pairs-v4-ai-val": V4, "pairs-v5-ai-val": V5, "pool-v2-val": POOL,
             "pairs-v4-ai-train": "v2-v4-train", "pairs-v5-ai-train": "v2-v5-train"}
SOURCES = {"v4": (V4,), "v5": (V5,), "pool": (POOL,), "combined": (V4, V5, POOL)}
PER_SOURCE = ("v4", "v5", "pool")
SIDES = ("ndcg_brand", "ndcg_creator")
STRATIFIED = "stratified"
GATE = 0.5
K = 5


# ---- labels -------------------------------------------------------------------------------------------------------
def with_v2_labels(rows: Sequence[Mapping[str, Any]]) -> tuple[list[dict], dict[tuple[str, str, str], mx.Rating]]:
    """Rows with `label_sources` set to their v2 source, and the ratings keyed (campaign, creator, source)."""
    out, ratings = [], {}
    for r in rows:
        row = dict(r)
        src = SOURCE_OF.get(r.get("v2_source") or "") if r.get("v2_brand") is not None else None
        row["label_sources"] = src or ""
        if src:
            ratings[(r["campaign_id"], r["creator_pid"], src)] = mx.Rating(float(r["v2_brand"]), float(r["v2_creator"]))
        out.append(row)
    return out, ratings


def filter_ratings(ratings: Mapping[tuple, mx.Rating], keep: Callable[[tuple], bool]) -> dict:
    return {k: v for k, v in ratings.items() if keep(k)}


# ---- metrics with the v2 sources ----------------------------------------------------------------------------------
def per_source(rows, ratings, view: str) -> dict[str, dict]:
    out = {name: mx.per_campaign(rows, ratings, sources, view, K) for name, sources in SOURCES.items()}
    out[STRATIFIED] = mx.stratified(out, PER_SOURCE)
    return out


def evaluate(rows, ratings, resamples: int) -> tuple[dict, dict]:
    per = {view: per_source(rows, ratings, view) for view in mx.VIEWS}
    summ = {view: {name: mx.summarise(c, K, resamples) for name, c in p.items()} for view, p in per.items()}
    return per, summ


def differences(a, b, resamples: int) -> dict:
    return {name: {t: mx.paired(a[name], b[name], t, resamples) for t in ("ndcg_mutual", *SIDES, "mismatch")}
            for name in a}


def decide(diff, sum_a, sum_b, main: str = "combined") -> dict[str, Any]:
    low = diff[main]["ndcg_mutual"]["ci95"][0]
    above = low is not None and low > 0
    not_lower = {s: (sum_b[s]["ndcg_mutual"]["mean"] or 0) >= (sum_a[s]["ndcg_mutual"]["mean"] or 0)
                 for s in PER_SOURCE}
    drop = {t: (diff[main][t]["ci95"][1] is not None and diff[main][t]["ci95"][1] < 0) for t in SIDES}
    return {"main": main, "mutual_ci_above_zero": above, "not_lower_per_source": not_lower,
            "significant_side_drop": drop, "adopt": above and all(not_lower.values()) and not any(drop.values())}


def comparison(rows_a, rows_b, ratings, resamples: int, rule: bool = True) -> dict[str, Any]:
    """B vs A in every view and source set, the rule (combined; stratified secondary), the decomposition."""
    per_a, sum_a = evaluate(rows_a, ratings, resamples)
    per_b, sum_b = evaluate(rows_b, ratings, resamples)
    diffs = {view: differences(per_a[view], per_b[view], resamples) for view in mx.VIEWS}
    out = {"a": sum_a, "b": sum_b, "differences": diffs,
           "decomposition": decomposition(rows_a, rows_b, ratings, SOURCES["combined"], K, resamples)}
    if rule:
        out["decision"] = decide(diffs["all"], sum_a["all"], sum_b["all"])
        out["decision_stratified"] = decide(diffs["all"], sum_a["all"], sum_b["all"], main=STRATIFIED)
    return out


def headline(result: Mapping[str, Any]) -> dict[str, Any]:
    """The few numbers a table needs from a comparison."""
    d = result["differences"]["all"]
    return {"a_mutual": result["a"]["all"]["combined"]["ndcg_mutual"]["mean"],
            "b_mutual": result["b"]["all"]["combined"]["ndcg_mutual"]["mean"],
            "diff_mutual": d["combined"]["ndcg_mutual"], "diff_brand": d["combined"]["ndcg_brand"],
            "diff_creator": d["combined"]["ndcg_creator"], "diff_mismatch": d["combined"]["mismatch"],
            "per_source_b_minus_a": {s: round((result["b"]["all"][s]["ndcg_mutual"]["mean"] or 0) -
                                              (result["a"]["all"][s]["ndcg_mutual"]["mean"] or 0), 4)
                                     for s in PER_SOURCE},
            "stratified_diff": d[STRATIFIED]["ndcg_mutual"],
            "within_source": result["decomposition"]["within_source"],
            "cross_source": result["decomposition"]["cross_source"],
            "adopt": result.get("decision", {}).get("adopt"),
            "adopt_stratified": result.get("decision_stratified", {}).get("adopt")}


# ---- rescoring ------------------------------------------------------------------------------------------------------
def rescore(rows: Sequence[Mapping[str, Any]], brand: Mapping[str, Mapping[str, float]],
            missing: Sequence[str] = ()) -> list[dict]:
    """Rows rescored with brand weights per objective (creator side from the cache); signals in `missing` set to 0.5."""
    out = []
    for r in rows:
        row = dict(r)
        for s in missing:
            row[f"{s}__value"] = 0.5
        if row["scored"]:
            w = brand[row["objective"]]
            sb = math.fsum(v * float(row[f"{f}__value"]) for f, v in w.items())
            row.update(sb=sb, sr=combine(sb, row["sc"], "harmonic", 0.6), gate_pass=row["sc"] >= GATE)
        out.append(row)
    return out


def trainer_rows(rows: Sequence[Mapping[str, Any]], ratings, features: Sequence[str]) -> list[dict]:
    """v1 trainer rows for the scored labelled train rows (worked examples excluded, N12); missing flags passed as
    false (no missing indicator is fed to a model, M55)."""
    out = []
    for r in rows:
        if not r["scored"] or r.get("v2_exclude_from_training"):
            continue
        rating = ratings.get((r["campaign_id"], r["creator_pid"], r["label_sources"]))
        if rating is None:
            continue
        out.append({"objective": r["objective"], "brand_rating": rating.brand, "creator_rating": rating.creator,
                    "brand": {f: (float(r[f"{f}__value"]), False) for f in features}, "creator": {}})
    return out


def v3(train_rows, train_ratings, val_rows, val_ratings, hand: Mapping[str, Mapping[str, float]],
       resamples: int) -> dict[str, Any]:
    """Brand weights by the v1 trainer (non-negative L2 logistic regression, per objective where every objective has
    >= 150 labels, else pooled with objective interactions), L2 chosen on combined validation mutual NDCG@5."""
    from app.ml.training.weights import learn_brand
    from app.services.matching_training import L2_GRID, rows_for

    features = sorted({f for w in hand.values() for f in w})
    rows = rows_for(trainer_rows(train_rows, train_ratings, features), "brand")
    trials = []
    for l2 in L2_GRID:
        side = learn_brand(rows, features, l2)
        brand = {o: dict(w) for o, w in hand.items()}
        brand.update({o: dict(w) for o, w in side.weights.items()})
        per = mx.per_campaign(rescore(val_rows, brand), val_ratings, SOURCES["combined"], "all", K)
        score = mx.summarise(per, K, resamples)["ndcg_mutual"]["mean"]
        trials.append((l2, brand, side, score))
    l2, brand, side, _ = max(trials, key=lambda t: ((t[3] if t[3] is not None else -1.0), t[0]))
    from collections import Counter

    return {"l2": l2, "brand": brand, "mode": side.mode, "kept_hand": side.kept_hand, "rows": len(rows),
            "positives": sum(r.y for r in rows), "per_objective_rows": dict(Counter(r.objective for r in rows)),
            "grid": [{"l2": t[0], "ndcg_mutual": t[3], "mode": t[2].mode} for t in trials]}


# ---- signal separation ----------------------------------------------------------------------------------------------
def auc(pos: Sequence[float], neg: Sequence[float]) -> float | None:
    """Probability a positive scores above a negative (ties half)."""
    if not pos or not neg:
        return None
    import bisect

    s = sorted(neg)
    total = sum(bisect.bisect_left(s, x) + 0.5 * (bisect.bisect_right(s, x) - bisect.bisect_left(s, x)) for x in pos)
    return round(total / (len(pos) * len(neg)), 4)


def separation(rows, ratings, signal: str) -> dict[str, Any]:
    """Mutual positives vs negatives among labelled validation rows with the signal present."""
    pos, neg = [], []
    for r in rows:
        if not r["scored"] or r.get(f"{signal}__missing", True):
            continue
        rating = ratings.get((r["campaign_id"], r["creator_pid"], r["label_sources"]))
        if rating is None:
            continue
        (pos if rating.mutual >= 2 else neg).append(float(r[f"{signal}__value"]))
    mean = lambda v: round(sum(v) / len(v), 4) if v else None  # noqa: E731
    return {"positives": len(pos), "negatives": len(neg), "mean_pos": mean(pos), "mean_neg": mean(neg),
            "auc": auc(pos, neg)}


# ---- specialist slice (N12) -----------------------------------------------------------------------------------------
def specialist(subcategory_shares: Mapping[str, float]) -> bool | None:
    """Within the main category, the top subcategory holds >= 50 % of that category's share."""
    by: dict[str, dict[str, float]] = {}
    for sub, share in subcategory_shares.items():
        by.setdefault(sub.split("__")[0], {})[sub] = float(share)
    if not by:
        return None
    main = min(by, key=lambda c: (-sum(by[c].values()), c))
    total = sum(by[main].values())
    return total > 0 and max(by[main].values()) / total >= 0.5


# ---- arm G (RQ5): gold campaign fields --------------------------------------------------------------------------------
GOLD_KEYS = {"subcategory": "subcategories", "commercial_intent": "commercial_intent", "language": "language_groups"}
FIELD_SIGNALS = ("S1", "S5", "S6", "S10")


def gold_fields(marks: Mapping[str, Any]) -> dict[str, list[str]]:
    """W_d from gold marks (`not_stated` = empty; gold marks carry no confidence or evidence, so all are kept)."""
    out = {}
    for d, k in GOLD_KEYS.items():
        v = marks.get(k)
        out[d] = [] if v in (None, "not_stated") else list(v)
    return out


def with_fields(rows: Sequence[Mapping[str, Any]], fields: Mapping[str, Mapping[str, list[str]]],
                profiles: Mapping[tuple, Mapping[str, Any]]) -> list[dict]:
    """Rows of the campaigns in `fields` with S1, S5, S6, S10 recomputed from those fields (others unchanged)."""
    from app.ml.training.matching_v2 import signals as sg

    out = []
    for r in rows:
        row = dict(r)
        f = fields.get(r["campaign_id"])
        if f is not None and r["scored"]:
            pid = r["creator_pid"]
            values = {"S1": sg.share_signal(profiles.get((pid, "all", "subcategory")), f["subcategory"]),
                      "S5": sg.share_signal(profiles.get((pid, "all", "commercial_intent")), f["commercial_intent"]),
                      "S6": sg.share_signal(profiles.get((pid, "all", "language")), f["language"]),
                      "S10": sg.share_signal(profiles.get((pid, "last_90d", "subcategory")), f["subcategory"],
                                             sg.MIN_POSTS_WINDOW)}
            for s_, v in values.items():
                row[f"{s_}__value"], row[f"{s_}__missing"] = sg.value_or_neutral(v)
        out.append(row)
    return out


def paired_all(rows_a, rows_b, ratings, sources: Sequence[str], resamples: int) -> dict[str, Any]:
    """A vs B over the given sources (all creators): summaries and paired differences per NDCG target."""
    pa = mx.per_campaign(rows_a, ratings, sources, "all", K)
    pb = mx.per_campaign(rows_b, ratings, sources, "all", K)
    return {"campaigns": len(pa), "a": mx.summarise(pa, K, resamples), "b": mx.summarise(pb, K, resamples),
            "diff": {t: mx.paired(pa, pb, t, resamples) for t in ("ndcg_mutual", *SIDES, "mismatch")}}
