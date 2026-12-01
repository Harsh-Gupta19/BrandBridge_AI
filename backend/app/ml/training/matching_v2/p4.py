"""Matching v2 P4 (plan spec sections 5-7): content signals and feature caches for B0, B1, V1, C, V2a, V2b.

Files only. Base rows are the R4-mapped base caches built by v1's own builder (`p4-base-cache`, checked equal to
v1): content off for B0 and the V arms' non-content features, NEW (content on) for B1, and the R4-mapped eligibility
(status, rules) of the NEW rows for every content arm (V1, C, V2a, V2b, B1). The V arms drop content_fit and
cluster_engagement and add the Gate 1 signals (N05, N06) with the spec section 7 hand weights; creator side, harmonic
combination and gate 0.5 unchanged (v1). Labels: the v2 judge labels on train and validation (N11), the 6 worked-example
pairs flagged out of training (N12); test rows keep keys only.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from app.ml.training.matching_experiment.scoring import combine
from app.ml.training.matching_v2 import signals as sg

ARMS = {
    # S7 dropped (N13: only ~2 % of posts have like counts); S2-S4 dropped at Gate 1 (N05, N06).
    "V1": {"signals": ("S1", "S5", "S6", "S9", "S10"), "clusters": "v1", "vector": "brief"},
    "C": {"signals": ("S1", "S5", "S6", "S9", "S10"), "clusters": "v1", "vector": "text"},
    "V2a": {"signals": ("S1", "S5", "S6", "S8", "S9", "S10"), "clusters": "v2a", "vector": "brief"},
    "V2b": {"signals": ("S1", "S5", "S6", "S8", "S9", "S10"), "clusters": "v2b", "vector": "brief"},
}
POOL_STATUSES = ("ELIGIBLE", "REVIEW")
GATE = 0.5
KEY = ("split", "campaign_id", "creator_pid")


def weights_doc(selected: Mapping[str, Any]) -> dict[str, Any]:
    """The V-arm weights (spec section 7) from the selected (B0 = scoring-v2) weights."""
    five, six = ARMS["V1"]["signals"], ARMS["V2a"]["signals"]
    return {"base": "v1 selected weights (M51 = E5b-brand = scoring-v2)", "content_total": sg.CONTENT_TOTAL,
            "removed": list(sg.REMOVED), "creator": dict(sorted(selected["creator"].items())),
            "dropped_signals": {"S2": "Gate 1 (N05)", "S3": "Gate 1 (N05)", "S4": "Gate 1 (N05)",
                                "S7": "coverage: ~2 % of posts have like counts (N13)"},
            "brand": {"five_signals": {"signals": list(five), "weights": sg.hand_weights(selected["brand"], five)},
                      "six_signals": {"signals": list(six), "weights": sg.hand_weights(selected["brand"], six)}}}


def canonical_sha(doc: Any) -> str:
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def key(row: Mapping[str, Any]) -> tuple:
    return tuple(row[k] for k in KEY)


def brand_score(row: Mapping[str, Any], weights: Mapping[str, float]) -> float:
    return math.fsum(w * float(row[f"{name}__value"]) for name, w in weights.items())


def creator_score(row: Mapping[str, Any], weights: Mapping[str, float]) -> float:
    return math.fsum(w * float(row[f"{name}__value"]) for name, w in weights.items())


def arm_signals(rows: Sequence[Mapping[str, Any]], arm: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict[tuple, dict]:
    """Signal values and missing flags for every scored row of an arm, by row key."""
    out: dict[tuple, dict] = {}
    by_campaign: dict[tuple, list] = defaultdict(list)
    for r in rows:
        if r["scored"] and r["status"] in POOL_STATUSES:
            by_campaign[(r["split"], r["campaign_id"])].append(r)
    centres = ctx["centres"][arm["clusters"]]
    for (_split, cid), members in by_campaign.items():
        fields = ctx["fields"].get(cid, {"subcategory": [], "commercial_intent": [], "language": []})
        vec = ctx["campaign_vectors"][arm["vector"]].get(cid)
        if vec is None and arm["vector"] == "text":  # no derived fields: the raw brief vector (no structured text)
            vec = ctx["campaign_vectors"]["brief"].get(cid)
        raw7, raw8, raw9 = {}, {}, {}
        for r in members:
            pid = r["creator_pid"]
            if "S7" in arm["signals"]:
                raw7[pid] = sg.relevant_engagement(ctx["post_rates"].get(pid, []), fields["subcategory"])
            if "S8" in arm["signals"]:
                rows_ = ctx["post_rows"].get(pid)
                raw8[pid] = sg.best_post_similarity(ctx["vectors"][rows_] if rows_ else None, vec)
            raw9[pid] = sg.cluster_similarity(centres.get(pid), vec)
        p7 = sg.pool_percentiles(raw7) if raw7 else {}
        p8 = sg.pool_percentiles(raw8) if raw8 else {}
        p9 = sg.pool_percentiles(raw9)
        for r in members:
            pid = r["creator_pid"]
            prof = ctx["profiles"]
            values = {
                "S1": sg.share_signal(prof.get((pid, "all", "subcategory")), fields["subcategory"]),
                "S5": sg.share_signal(prof.get((pid, "all", "commercial_intent")), fields["commercial_intent"]),
                "S6": sg.share_signal(prof.get((pid, "all", "language")), fields["language"]),
                "S7": p7.get(pid), "S8": p8.get(pid), "S9": p9.get(pid),
                "S10": sg.share_signal(prof.get((pid, "last_90d", "subcategory")), fields["subcategory"],
                                       sg.MIN_POSTS_WINDOW)}
            out[key(r)] = {s: sg.value_or_neutral(values[s]) for s in arm["signals"]}
    return out


def build_arm(name: str, off: Sequence[Mapping[str, Any]], mapped: Mapping[tuple, Mapping[str, Any]],
              weights: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    """A V arm's rows: content-off features, R4-mapped eligibility, the arm's signals, rescored."""
    arm = ARMS[name]
    brand_w = weights["brand"]["five_signals" if len(arm["signals"]) == 5 else "six_signals"]["weights"]
    rows = []
    for r in off:
        m = mapped[key(r)]
        row = {**r, "status": m["status"], "failing_rules": m["failing_rules"], "review_rules": m["review_rules"],
               "scored": m["scored"], "rules_fit__value": m["rules_fit__value"],
               "rules_fit__confidence": m["rules_fit__confidence"], "rules_fit__missing": m["rules_fit__missing"]}
        rows.append(row)
    sig = arm_signals(rows, arm, ctx)
    out = []
    for row in rows:
        values = sig.get(key(row))
        for s in arm["signals"]:
            v, miss = values[s] if values else (sg.NEUTRAL, True)
            row[f"{s}__value"], row[f"{s}__missing"] = v, miss
        if row["scored"]:
            sb = brand_score(row, brand_w[row["objective"]])
            sc_ = creator_score(row, weights["creator"])
            row.update(sb=sb, sc=sc_, sr=combine(sb, sc_, "harmonic", 0.6), gate_pass=sc_ >= GATE)
        row["arm"] = name
        out.append(row)
    return out


def attach_labels(rows: list[dict[str, Any]], labels: Mapping[tuple, Mapping[str, Any]]) -> None:
    """v2 judge labels on train / validation rows (test rows: none)."""
    for r in rows:
        lab = labels.get((r["campaign_id"], r["creator_pid"])) if r["split"] != "test" else None
        r["v2_brand"] = lab["brand"] if lab else None
        r["v2_creator"] = lab["creator"] if lab else None
        r["v2_unsure"] = lab["unsure"] if lab else None
        r["v2_source"] = lab["source"] if lab else None
        r["v2_exclude_from_training"] = lab["exclude_from_training"] if lab else None


def coverage(rows: Sequence[Mapping[str, Any]], signals: Sequence[str]) -> dict[str, Any]:
    """Share missing per signal among scored rows, all and labelled train / validation."""
    scored = [r for r in rows if r["scored"]]
    labelled = [r for r in scored if r.get("v2_brand") is not None]
    out = {"scored_rows": len(scored), "labelled_rows": len(labelled)}
    for s in signals:
        out[s] = {"missing_all": round(sum(r[f"{s}__missing"] for r in scored) / max(1, len(scored)), 4),
                  "missing_labelled": round(sum(r[f"{s}__missing"] for r in labelled) / max(1, len(labelled)), 4),
                  "missing_by_split": {sp: round(sum(r[f"{s}__missing"] for r in scored if r["split"] == sp) /
                                                 max(1, sum(r["split"] == sp for r in scored)), 4)
                                       for sp in ("train", "validation", "test")}}
    return out


def distributions(rows: Sequence[Mapping[str, Any]], signals: Sequence[str]) -> dict[str, Any]:
    """Signal values (present only) for mutual positives (both sides >= 2) vs negatives, labelled scored rows."""
    lab = [r for r in rows if r["scored"] and r.get("v2_brand") is not None]
    out = {}
    for s in signals:
        groups = {}
        for name, keep in (("positive", True), ("negative", False)):
            vals = sorted(r[f"{s}__value"] for r in lab if not r[f"{s}__missing"]
                          and (min(r["v2_brand"], r["v2_creator"]) >= 2) == keep)
            n = len(vals)
            groups[name] = {"n": n, "mean": round(sum(vals) / n, 4) if n else None,
                            "p25": round(vals[n // 4], 4) if n else None, "median": round(vals[n // 2], 4) if n else None,
                            "p75": round(vals[3 * n // 4], 4) if n else None}
        out[s] = groups
    return out


MAPPED_FIELDS = ("status", "failing_rules", "review_rules", "scored", "rules_fit__value", "rules_fit__confidence",
                 "rules_fit__missing")


def write_rows(rows: Sequence[Mapping[str, Any]], path: Path, chunk: int = 50_000) -> None:
    """Rows to one parquet file, written in chunks (list / dict cells as JSON text)."""
    writer = None
    try:
        for i in range(0, len(rows), chunk):
            clean = [{k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in r.items()}
                     for r in rows[i:i + chunk]]
            table = pa.Table.from_pylist(clean, schema=writer.schema if writer else None)
            if writer is None:
                writer = pq.ParquetWriter(path, table.schema, compression="zstd")
            writer.write_table(table)
    finally:
        if writer is not None:
            writer.close()


def counts(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    return dict(sorted(Counter(f"{r['split']}/{'scored' if r['scored'] else 'unscored'}" for r in rows).items()))
