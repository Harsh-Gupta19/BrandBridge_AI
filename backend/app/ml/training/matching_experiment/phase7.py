"""Phase 7 / MQ8 (validation, descriptive; recommendations only) on the provisional configuration (M51:
content off, profile category_fit, scoring-v2 brand side, hand creator side, harmonic, gate 0.5).

Each variant is compared with the provisional configuration by `phase6.comparison` (combined, the
source-stratified view and the within / cross-source decomposition, M48); the pre-registered rule's
verdict is shown for reading only: nothing here is adopted. Pure functions over cache rows.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from app.ml.training.matching_experiment import metrics as mx
from app.ml.training.matching_experiment import phase5 as p5
from app.ml.training.matching_experiment import scoring as sc
from app.ml.training.matching_experiment.features_cache import (
    BRAND_FEATURES,
    FEATURES,
)
from app.ml.training.matching_experiment.phase6 import comparison

Ratings = Mapping[tuple[str, str, str], mx.Rating]
VAL_SETS = {"v4": ("pairs-v4-ai-val",), "v5": ("pairs-v5-ai-val",),
            "combined": ("pairs-v4-ai-val", "pairs-v5-ai-val")}
TRAIN_VAL_SOURCES = ("pairs-v4-ai-train", "pairs-v5-ai-train", "pairs-v4-ai-val", "pairs-v5-ai-val")


def table_row(result: Mapping[str, Any]) -> dict[str, Any]:
    """The numbers of one comparison (B - A) that the tables show."""
    d = result["differences"]["all"]
    dec = result["decomposition"]
    return {"campaigns": d["combined"]["ndcg_mutual"]["n"], "combined_mutual": d["combined"]["ndcg_mutual"],
            "v4_mutual": d["v4"]["ndcg_mutual"]["mean"], "v5_mutual": d["v5"]["ndcg_mutual"]["mean"],
            "stratified_mutual": d["stratified"]["ndcg_mutual"], "combined_brand": d["combined"]["ndcg_brand"]["mean"],
            "combined_creator": d["combined"]["ndcg_creator"]["mean"], "within_source": dec["within_source"],
            "cross_source": dec["cross_source"], "rule_met_for_reading_only": result["decision"]["adopt"]}


def compare(a: Sequence[Mapping[str, Any]], b: Sequence[Mapping[str, Any]], ratings: Ratings, *, k: int,
            resamples: int) -> dict[str, Any]:
    """`phase6.comparison` (no circular-pair split) plus its table row."""
    result = comparison(a, b, ratings, flagged=None, k=k, resamples=resamples)
    return {"table": table_row(result), "detail": result}


# ---- 1. one-feature ablations ------------------------------------------------------------------------------


def renormalised_without(weights: Mapping[str, float], feature: str) -> dict[str, float]:
    """The weights with `feature` at 0 and the rest scaled to the old total (unchanged when nothing is left)."""
    total = sum(weights.values())
    rest = sum(v for f, v in weights.items() if f != feature)
    if feature not in weights or rest <= 0:
        return dict(weights)
    return {f: 0.0 if f == feature else v * total / rest for f, v in weights.items()}


def without_feature(weights: sc.Weights, feature: str) -> sc.Weights:
    """The configuration with one feature dropped (every objective for a brand feature)."""
    if feature in BRAND_FEATURES:
        return sc.Weights({o: renormalised_without(w, feature) for o, w in weights.brand.items()}, dict(weights.creator))
    return sc.Weights({o: dict(w) for o, w in weights.brand.items()}, renormalised_without(weights.creator, feature))


def ablations(val: Sequence[Mapping[str, Any]], ratings: Ratings, weights: sc.Weights, *, gate: float, k: int,
              resamples: int) -> dict[str, Any]:
    """Each feature dropped (weight 0, renormalised) vs the provisional configuration."""
    base = sc.rescore(val, weights, gate_threshold=gate)
    return {f: compare(base, sc.rescore(val, without_feature(weights, f), gate_threshold=gate), ratings, k=k,
                       resamples=resamples) for f in FEATURES}


# ---- 2. thresholds -----------------------------------------------------------------------------------------


def gate_study(val: Sequence[Mapping[str, Any]], ratings: Ratings, weights: sc.Weights, *, gate: float,
               alternative: float, k: int, resamples: int) -> dict[str, Any]:
    """Gate `alternative` vs `gate`: the comparison and the share of creator positives / negatives cut."""
    base = sc.rescore(val, weights, gate_threshold=gate)
    alt = sc.rescore(val, weights, gate_threshold=alternative)
    return {**compare(base, alt, ratings, k=k, resamples=resamples),
            "sweep": p5.gate_sweep(base, ratings, VAL_SETS, (gate, alternative))}


def authenticity_with(rows: Sequence[Mapping[str, Any]], shares: Mapping[str, float | None],
                      tolerated: float) -> list[dict[str, Any]]:
    """Content-on rows with authenticity recomputed by production's formula at another tolerated sponsored share
    (rows whose creator has no sponsored share keep the prior)."""
    from app.ml.inference.reciprocal import authenticity

    out = []
    for r in rows:
        new = dict(r)
        share = shares.get(r["creator_pid"])
        if r["scored"] and share is not None:
            new["authenticity__value"] = authenticity(float(share), tolerated=tolerated)
        out.append(new)
    return out


def max_feature_difference(a: Sequence[Mapping[str, Any]], b: Sequence[Mapping[str, Any]], feature: str) -> float:
    """Largest |difference| of one feature's value over the scored rows (same order)."""
    return max((abs(x[f"{feature}__value"] - y[f"{feature}__value"]) for x, y in zip(a, b, strict=True)
                if x["scored"]), default=0.0)


def sponsored_study(caches: Mapping[str, Sequence[Mapping[str, Any]]], shares: Mapping[str, Mapping[str, Any]],
                    ratings: Ratings, weights: sc.Weights, *, tolerances: Sequence[float], production: float,
                    gate: float, k: int, resamples: int) -> dict[str, Any]:
    """Per content-on generation: authenticity at each tolerance vs production's (no effect with content off,
    where authenticity is missing for every pair)."""
    out: dict[str, Any] = {}
    for g, rows in caches.items():
        at = {t: authenticity_with(rows, shares[g], t) for t in tolerances}
        base = sc.rescore(at[production], weights, gate_threshold=gate)
        out[g] = {"reproduces_cache": max_feature_difference(rows, at[production], "authenticity"),
                  "creators_with_share": sum(v is not None for v in shares[g].values()),
                  "variants": {str(t): {"pairs_changed": sum(
                      x["scored"] and x["authenticity__value"] != y["authenticity__value"]
                      for x, y in zip(at[production], at[t], strict=True)),
                      **compare(base, sc.rescore(at[t], weights, gate_threshold=gate), ratings, k=k,
                                resamples=resamples)} for t in tolerances if t != production}}
    return out


# ---- 3. false exclusions per rule ----------------------------------------------------------------------------


def positives(rating: mx.Rating) -> dict[str, bool]:
    """Brand / creator / mutual positive (rating >= 2)."""
    return {"brand": rating.brand >= mx.m.POSITIVE, "creator": rating.creator >= mx.m.POSITIVE,
            "mutual": rating.mutual >= mx.m.POSITIVE}


def false_exclusions(rows: Sequence[Mapping[str, Any]], ratings: Ratings, sources: Sequence[str],
                     hard_codes: Sequence[str]) -> dict[str, Any]:
    """Per label source: labelled pairs and positives, and per hard rule the pairs it fails (any / alone) and
    the positives among them (each side and mutual)."""
    out: dict[str, Any] = {}
    for source in sources:
        items = [(r, ratings[(r["campaign_id"], r["creator_pid"], source)]) for r in rows
                 if source in (r["label_sources"] or "").split(";") and (r["campaign_id"], r["creator_pid"], source) in ratings]
        totals = Counter({"pairs": len(items), "excluded": sum(r["status"] == "EXCLUDED" for r, _ in items)})
        for _, rating in items:
            totals.update({f"{s}_positive": int(v) for s, v in positives(rating).items()})
        per_rule: dict[str, Any] = {}
        for code in hard_codes:
            c: Counter = Counter()
            for r, rating in items:
                failing = set(filter(None, (r["failing_rules"] or "").split(";")))
                if code not in failing:
                    continue
                c["fails"] += 1
                c["fails_alone"] += failing == {code}
                for s, v in positives(rating).items():
                    c[f"{s}_positive"] += v
                    c[f"{s}_positive_alone"] += v and failing == {code}
            per_rule[code] = dict(c)
        out[source] = {"totals": dict(totals), "rules": per_rule}
    return out


# ---- 4. slices -----------------------------------------------------------------------------------------------


def language_group(languages: str, en_hi: Sequence[str], regional: Sequence[str]) -> str:
    """The campaign's language slice: none required, en / hi only, any regional code, or other."""
    codes = set(filter(None, languages.split("+"))) - {"none"}
    if not codes:
        return "none required"
    if codes <= set(en_hi):
        return "en/hi only"
    return "regional" if codes & set(regional) else "other"


def regional_codes(language_map: Sequence[tuple[str, Sequence[str]]], group: str) -> list[str]:
    """The ISO codes the approved map sends to the regional group (M36)."""
    return [code for code, groups in language_map if group in groups]


def slice_report(rows: Sequence[Mapping[str, Any]], ratings: Ratings, *, k: int, resamples: int) -> dict[str, Any]:
    """Provisional-configuration metrics (per source set and view) plus the random-order expectation."""
    from app.ml.training.matching_experiment.baselines import random_report

    report = mx.evaluate(rows, ratings, VAL_SETS, k=k, resamples=resamples)
    rand = random_report(rows, ratings, VAL_SETS, mx.VIEWS, resamples, k)
    return {s: {v: {"campaigns": report[s][v]["campaigns"], "pairs": report[s][v]["pairs"],
                    **{t: report[s][v][t] for t in ("ndcg_mutual", "ndcg_brand", "ndcg_creator")},
                    "random_mutual": rand[s][v]["ndcg_mutual"]["mean"]} for v in mx.VIEWS} for s in VAL_SETS}


def slices(base: Sequence[Mapping[str, Any]], ratings: Ratings, campaigns: Mapping[str, Mapping[str, Any]],
           language_slice: Any, *, k: int, resamples: int) -> dict[str, Any]:
    """Metrics by objective, vertical, platform, required-language slice (campaign level) and follower band
    (pair level: each campaign's list restricted to the band)."""
    keys = {"objective": lambda r: r["objective"],
            "vertical": lambda r: campaigns[r["campaign_id"]]["vertical"],
            "platform": lambda r: campaigns[r["campaign_id"]]["platforms"],
            "language": lambda r: language_slice(campaigns[r["campaign_id"]]["languages"]),
            "follower_band": lambda r: mx.m.follower_band(r["followers"])}
    out: dict[str, Any] = {}
    for name, key in keys.items():
        groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for r in base:
            groups[str(key(r))].append(r)
        out[name] = {value: slice_report(rows, ratings, k=k, resamples=resamples) for value, rows in sorted(groups.items())}
    return out


# ---- 5. missingness (LambdaMART's budget_fit missing flag) ---------------------------------------------------


def missing_rates(rows: Sequence[Mapping[str, Any]], ratings: Ratings, sources: Sequence[str]) -> dict[str, Any]:
    """Missing rate of every feature over the scored labelled pairs, by source, by source x objective and by
    source x mutual label; and the mutual positive rate with budget_fit missing vs present."""
    groups: dict[str, list[tuple[Mapping[str, Any], mx.Rating]]] = defaultdict(list)
    for r in rows:
        if not r["scored"]:
            continue
        for s in (r["label_sources"] or "").split(";"):
            rating = ratings.get((r["campaign_id"], r["creator_pid"], s))
            if s in sources and rating is not None:
                label = "positive" if positives(rating)["mutual"] else "negative"
                for g in (s, f"{s} | {r['objective']}", f"{s} | mutual {label}"):
                    groups[g].append((r, rating))

    def rates(items: Sequence[tuple[Mapping[str, Any], mx.Rating]]) -> dict[str, Any]:
        n = len(items)
        return {"pairs": n, **{f: round(sum(bool(r[f"{f}__missing"]) for r, _ in items) / n, 4) for f in FEATURES}}

    def positive_rate(items: Sequence[tuple[Mapping[str, Any], mx.Rating]], missing: bool) -> dict[str, Any]:
        kept = [rating for r, rating in items if bool(r["budget_fit__missing"]) == missing]
        return {"pairs": len(kept), "mutual_positive_rate": round(sum(positives(x)["mutual"] for x in kept) / len(kept), 4)
                if kept else None}

    return {"rates": {g: rates(items) for g, items in sorted(groups.items())},
            "budget_fit_vs_label": {s: {"missing": positive_rate(groups[s], True),
                                        "present": positive_rate(groups[s], False)} for s in sources if groups[s]}}


def missing_reasons(missing: Sequence[Mapping[str, Any]], ratings: Ratings, sources: Sequence[str]) -> dict[str, Any]:
    """Counts of each missing feature's reason by label source (budget_fit also by mutual label)."""
    out: dict[str, Counter] = defaultdict(Counter)
    for m in missing:
        for s in (m["label_sources"] or "").split(";"):
            rating = ratings.get((m["campaign_id"], m["creator_pid"], s))
            if s not in sources or rating is None:
                continue
            out[f"{m['feature']} | {s}"][m["reason"]] += 1
            if m["feature"] == "budget_fit":
                label = "positive" if positives(rating)["mutual"] else "negative"
                out[f"budget_fit | {s} | mutual {label}"][m["reason"]] += 1
    return {k: dict(sorted(v.items())) for k, v in sorted(out.items())}


def missing_agreement(rows: Sequence[Mapping[str, Any]], missing: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Whether the facts pass finds the same missing features as the cache (labelled scored train / val rows)."""
    cached = {(r["campaign_id"], r["creator_pid"], f) for r in rows
              if r["scored"] and r["label_sources"] and r["split"] in ("train", "validation") for f in FEATURES
              if r[f"{f}__missing"]}
    found = {(m["campaign_id"], m["creator_pid"], m["feature"]) for m in missing}
    return {"cache": len(cached), "facts": len(found), "only_cache": len(cached - found), "only_facts": len(found - cached)}


# ---- rank movement OLD vs NEW (content on) ---------------------------------------------------------------------


def ranks(rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    """campaign -> {creator_pid: rank (1 = top)} in the harness order over the whole pool."""
    by_campaign: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for r in rows:
        by_campaign[r["campaign_id"]].append(r)
    return {c: {r["creator_pid"]: i + 1 for i, r in enumerate(sorted(items, key=mx.rank_key))}
            for c, items in by_campaign.items()}


def rank_movement(rows_a: Sequence[Mapping[str, Any]], rows_b: Sequence[Mapping[str, Any]], k: int) -> dict[str, Any]:
    """Per campaign (whole same-split pool): share of creators whose rank changes and whether the top k changes;
    pooled |rank change| distribution."""
    ra, rb = ranks(rows_a), ranks(rows_b)
    shares, top_changes, moves, sizes = [], [], [], []
    for c in sorted(ra):
        a, b = ra[c], rb[c]
        if set(a) != set(b):
            raise ValueError("the two generations rank different creators")
        delta = [abs(a[p] - b[p]) for p in a]
        moves += delta
        shares.append(sum(d > 0 for d in delta) / len(delta))
        top_a, top_b = {p for p, i in a.items() if i <= k}, {p for p, i in b.items() if i <= k}
        top_changes.append(len(top_a - top_b))
        sizes.append(len(a))
    arr = np.asarray(moves, dtype=float)
    changed = arr[arr > 0]

    def q(values: np.ndarray) -> dict[str, float] | None:
        if not len(values):
            return None
        return {p: round(float(v), 1) for p, v in zip(("p50", "p75", "p90", "p99", "max"),
                                                      np.percentile(values, [50, 75, 90, 99, 100]), strict=True)}

    return {"campaigns": len(shares), "pairs": len(moves), "pool_size_median": float(np.median(sizes)) if sizes else None,
            "share_rank_changed": {"mean_per_campaign": round(float(np.mean(shares)), 4) if shares else None,
                                   "pooled": round(float((arr > 0).mean()), 4) if len(arr) else None},
            "abs_rank_change_all": q(arr), "abs_rank_change_changed": q(changed),
            "mean_abs_rank_change": round(float(arr.mean()), 2) if len(arr) else None,
            "campaigns_topk_changed": round(sum(t > 0 for t in top_changes) / len(top_changes), 4) if top_changes else None,
            "mean_topk_replaced": round(float(np.mean(top_changes)), 3) if top_changes else None}


# ---- R4 (M36) --------------------------------------------------------------------------------------------------

LANGUAGE = "LANGUAGE"


def r4_outcome(row: Mapping[str, Any]) -> str:
    """The R4 outcome recorded in a cache row: FAIL, REVIEW or PASS / SKIPPED."""
    if LANGUAGE in (row["failing_rules"] or "").split(";"):
        return "FAIL"
    return "REVIEW" if LANGUAGE in (row["review_rules"] or "").split(";") else "PASS/SKIPPED"


def aligned(a: Sequence[Mapping[str, Any]], b: Sequence[Mapping[str, Any]]) -> list[tuple[Mapping, Mapping]]:
    """Row pairs of two caches matched on (campaign, creator); refuses different row sets."""
    index = {(r["campaign_id"], r["creator_pid"]): r for r in b}
    if len(index) != len(a) or any((r["campaign_id"], r["creator_pid"]) not in index for r in a):
        raise ValueError("the caches hold different pairs")
    return [(r, index[(r["campaign_id"], r["creator_pid"])]) for r in a]


def r4_changes(off: Sequence[Mapping[str, Any]], mode: Sequence[Mapping[str, Any]], slice_of: Any) -> dict[str, Any]:
    """Per language slice: status transitions (off -> mode), R4 outcomes, and pairs newly sent to REVIEW by R4."""
    out: dict[str, Counter] = defaultdict(Counter)
    for a, b in aligned(off, mode):
        for name in ("all", slice_of(a["campaign_id"])):
            c = out[name]
            c["pairs"] += 1
            c[f"status {a['status']} -> {b['status']}"] += a["status"] != b["status"]
            c[f"R4 {r4_outcome(b)}"] += 1
            c["R4 changed"] += r4_outcome(a) != r4_outcome(b)
            c["labelled pairs"] += bool(a["label_sources"])
            c["labelled R4 changed"] += bool(a["label_sources"]) and r4_outcome(a) != r4_outcome(b)
    return {k: {n: v for n, v in sorted(c.items()) if v} for k, c in sorted(out.items())}


def score_shift(a: Sequence[Mapping[str, Any]], b: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Mean |difference| of rules_fit, Sc and Sr over pairs scored in both, and how many changed."""
    both = [(x, y) for x, y in aligned(a, b) if x["scored"] and y["scored"]]
    out: dict[str, Any] = {"scored_in_both": len(both)}
    for key in ("rules_fit__value", "sc", "sr"):
        diffs = [abs(x[key] - y[key]) for x, y in both]
        out[key] = {"changed": sum(d > 1e-12 for d in diffs), "mean_abs": round(float(np.mean(diffs)), 6) if diffs else None}
    return out


def r4_study(off: Mapping[str, Sequence[Mapping[str, Any]]], modes: Mapping[str, Mapping[str, Sequence[Mapping[str, Any]]]],
             ratings: Ratings, weights: sc.Weights, slice_of: Any, *, gate: float, k: int,
             resamples: int) -> dict[str, Any]:
    """Option 1 (production, the key mismatch) and option 2 (approved mapping) vs R4 off, per generation and
    language slice, with mutual NDCG@5; and OLD vs NEW R4 outcomes under the mapping."""
    out: dict[str, Any] = {}
    for mode, caches in modes.items():
        out[mode] = {}
        for g, rows in caches.items():
            a = sc.rescore(off[g], weights, gate_threshold=gate)
            b = sc.rescore(rows, weights, gate_threshold=gate)
            sliced = {}
            for name in sorted({slice_of(r["campaign_id"]) for r in a}):
                keep = [r for r in a if slice_of(r["campaign_id"]) == name]
                keep_b = [r for r in b if slice_of(r["campaign_id"]) == name]
                sliced[name] = compare(keep, keep_b, ratings, k=k, resamples=resamples)["table"]
            out[mode][g] = {"changes": r4_changes(off[g], rows, slice_of), "shift": score_shift(a, b),
                            "all": compare(a, b, ratings, k=k, resamples=resamples), "by_language": sliced}
    if "mapped" in modes and {"old", "new"} <= set(modes["mapped"]):
        pairs = aligned(modes["mapped"]["old"], modes["mapped"]["new"])
        diff: dict[str, Counter] = defaultdict(Counter)
        for a, b in pairs:
            for name in ("all", slice_of(a["campaign_id"])):
                diff[name]["pairs"] += 1
                diff[name]["differ"] += r4_outcome(a) != r4_outcome(b)
                diff[name][f"OLD {r4_outcome(a)} / NEW {r4_outcome(b)}"] += r4_outcome(a) != r4_outcome(b)
        out["old_vs_new_mapped"] = {k: {n: v for n, v in sorted(c.items()) if v} for k, c in sorted(diff.items())}
    return out
