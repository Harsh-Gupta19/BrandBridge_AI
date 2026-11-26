"""Baseline leaderboard and Monastery snapshot, recomputed from stored validation predictions.

    python -m app.ml.training.content_understanding.experiments.leaderboard \
        --out ../docs/ml/content-understanding/phase3_leaderboard.md \
        --snapshot ../docs/ml/content-understanding/monastery_snapshot_v1.json

For every approach-variant × dimension the best trial (seed 13, pooled validation primary metric)
is re-evaluated from its predictions_val.parquet + thresholds with the current metrics code, so
every number is recomputable. Stochastic variants report the mean ± SD of their 3 seeds. Paired
differences (creator bootstrap) compare the best A, B and B+ systems per dimension.
"""

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments import approaches as ap
from app.ml.training.content_understanding.experiments import data as D
from app.ml.training.content_understanding.experiments import metrics as M
from app.ml.training.content_understanding.experiments import thresholds as T
from app.ml.training.content_understanding.experiments.labels import DIMENSIONS, PRIMARY, spec
from app.ml.training.content_understanding.experiments.phase3 import (
    DATASET,
    FEATURES,
    RUNS,
    input_hashes,
)
from app.ml.training.content_understanding.experiments.runs import INDEX

REF_THRESHOLD = 1e-9  # = prod_reference.EPS: every listed label counts
SUBSETS = ("pooled", "instagram", "youtube", "platform_mean")
NAMES = {
    ("B0", "majority"): "B0 majority",
    ("B0", "prior"): "B0 prior",
    ("B0", "empty"): "B0 empty",
    ("B0", "most_frequent"): "B0 most frequent",
    ("A", "tfidf-lr"): "A TF-IDF LR",
}
SECONDARY = {
    "category": ["top3_accuracy", "ece"],
    "subcategory": ["top3_accuracy"],
    "subject_tags": ["recall_at_3", "map"],
    "editorial_format": ["recall_at_2", "map"],
    "intent": ["top3_accuracy", "ece"],
    "commercial_intent": ["sponsored_precision", "sponsored_recall", "sponsored_pr_auc"],
    "language": ["hinglish_f1", "ece"],
}


def name(approach: str, variant: str) -> str:
    if (approach, variant) in NAMES:
        return NAMES[(approach, variant)]
    if approach == "Z":
        return f"Z {variant.replace('_', ' + ')}"
    return f"{approach} {variant}"


def load_scores(run_id: str, val: pd.DataFrame, s) -> tuple[np.ndarray, Any]:
    folder = RUNS / run_id
    pred = pd.read_parquet(folder / "predictions_val.parquet").set_index("post_id").loc[val.post_id]
    scores = pred[list(s.labels)].to_numpy(dtype=np.float64)
    thr = json.loads((folder / "thresholds.json").read_text())
    if not s.multi:
        return scores, None
    if "production_decision" in thr:  # production's listed labels (scores > 0), as scored (D79)
        return scores, REF_THRESHOLD
    if "cross_fitted" in thr and thr["cross_fitted"]:
        f = thr["cross_fitted"]
        folds = np.array([T.creator_fold(c) for c in val.creator_pid])
        return scores, np.where((folds == 0)[:, None], np.array(f["fold_1"]), np.array(f["fold_0"]))
    return scores, 0.5


def build(data: D.Data) -> dict[str, Any]:
    index = pd.read_parquet(RUNS / INDEX)
    done = index[(index.status == "done") & (index.phase == "p3")]
    out: dict[str, Any] = {
        "dimensions": {},
        "trials": int(len(done)),
        "failed": int((index.status == "failed").sum()),
    }
    for dim in DIMENSIONS:
        s = spec(dim)
        val = data.frame[ap.rows(data, s, True).val]
        rows, best_by = [], {}
        for (approach, variant), g in done[done.dimension == dim].groupby(["approach", "variant"]):
            trials = g[g.seed == 13]
            best = trials.loc[trials.primary_value.idxmax()]
            scores, thr = load_scores(best.run_id, val, s)
            m = M.evaluate(s, val, scores, thr)
            seeds = g[(g.config_hash == best.config_hash) | (g.params == best.params)]
            seed_vals = seeds.groupby("seed").primary_value.max()
            row = {
                "approach": approach,
                "variant": variant,
                "system": name(approach, variant),
                "run_id": best.run_id,
                "trials": int(len(trials)),
                "params": json.loads(best.params),
                "seeds": {
                    "n": int(len(seed_vals)),
                    "mean": float(seed_vals.mean()),
                    "sd": float(seed_vals.std(ddof=1)) if len(seed_vals) > 1 else None,
                },
                **{sub: m["subsets"][sub][PRIMARY[dim]] for sub in SUBSETS if sub in m["subsets"]},
                "secondary": {
                    k: m["subsets"]["pooled"]["secondary"].get(k) for k in SECONDARY[dim]
                },
                "macro_f1_all_labels": m["subsets"]["pooled"]["macro_f1_all_labels"]["value"],
            }
            if dim == "editorial_format":
                row["format_macro_f1"] = m["subsets"]["pooled"]["macro_f1"]
            rows.append(row)
            best_by[(approach, variant)] = (scores, thr, row["pooled"]["value"])
        rows.sort(key=lambda r: -r["pooled"]["value"])
        paired = []
        families = {}
        for (a, v), val_ in best_by.items():
            if a in ("A", "B", "B+") and (a not in families or val_[2] > families[a][1][2]):
                families[a] = ((a, v), val_)
        keys = sorted(families)
        for i, x in enumerate(keys):
            for y in keys[i + 1 :]:
                (ka, (sa, ta, _)), (kb, (sb, tb, _)) = families[x], families[y]
                d = M.paired_difference(s, val, sa, sb, ta, tb)
                paired.append({"a": name(*ka), "b": name(*kb), **d})
        out["dimensions"][dim] = {
            "primary": PRIMARY[dim],
            "posts": len(val),
            "rows": rows,
            "paired": paired,
            "structured": structured_effect(s, val, done[done.dimension == dim]),
        }
    return out


def structured_effect(s, val: pd.DataFrame, done: pd.DataFrame) -> list[dict[str, Any]]:
    """B+ − B for each head (same head, same budget; only the structured features differ):
    the best seed-13 trial of each, paired creator bootstrap on the same posts."""
    out = []
    for head in ("probe", "knn", "mlp"):
        best = {}
        for approach in ("B+", "B"):
            g = done[(done.approach == approach) & (done.variant == head) & (done.seed == 13)]
            if len(g):
                best[approach] = g.loc[g.primary_value.idxmax()]
        if len(best) < 2:
            continue
        (sa, ta), (sb, tb) = (load_scores(best[a].run_id, val, s) for a in ("B+", "B"))
        d = M.paired_difference(s, val, sa, sb, ta, tb)
        out.append(
            {
                "head": head,
                "b_plus": float(best["B+"].primary_value),
                "b": float(best["B"].primary_value),
                **d,
            }
        )
    return out


VERDICT_HEADS = ("probe", "mlp")  # trained heads, as in model C; kNN is a distance, not a head


def structured_verdict(rows: list[dict[str, Any]]) -> str:
    """Over the trained heads (probe, MLP): 'helps' if one gains significantly and none loses
    significantly (pooled), 'hurts' in the mirror case, 'mixed' if both, else 'no clear effect'.
    kNN is shown but not counted: appending structured columns changes its distance (D104)."""
    rows = [r for r in rows if r.get("head", "probe") in VERDICT_HEADS]
    up = any(
        r["subsets"]["pooled"]["significant"] and r["subsets"]["pooled"]["diff"] > 0 for r in rows
    )
    down = any(
        r["subsets"]["pooled"]["significant"] and r["subsets"]["pooled"]["diff"] < 0 for r in rows
    )
    return {(True, False): "helps", (False, True): "hurts", (True, True): "mixed"}.get(
        (up, down), "no clear effect"
    )


def best_candidate(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The best row that is a selection candidate (rows are sorted best first; REF excluded)."""
    return next((r for r in rows if r["approach"] != "REF"), None)


def fmt(v: dict | None) -> str:
    if not v:
        return "—"
    lo, hi = v["ci95"]
    return f"{v['value']:.3f} [{lo:.3f}, {hi:.3f}]"


def paired_cell(x: dict[str, Any]) -> str:
    star = " *" if x["significant"] else ""
    return f"{x['diff']:+.3f} [{x['ci95'][0]:+.3f}, {x['ci95'][1]:+.3f}]{star}"


def markdown(board: dict[str, Any], inputs: dict[str, str]) -> str:
    L = [
        "# Phase 3 — baseline leaderboard (validation)",
        "",
        "Validation only; the test file is never read. Every number is recomputed from the stored "
        "predictions of the best trial per approach-variant × dimension (≤ 20 trials each, D66). "
        "Intervals: 95% bootstrap by creator (1,000 resamples). Combined = pooled and the mean of "
        "the two platforms. **Instagram is mostly synthetic, YouTube is all public**: platform and "
        "provenance are confounded. Headline macro-F1 uses measurable labels only (D75). For tags and "
        "formats a label absent from a labelled post counts as a negative, so precision and F1 are "
        "lower bounds (D74). Commercial intent and language are model-only here (rules come in Phase 5).",
        "",
        f"Inputs: dataset `{inputs['dataset'][:12]}…`, preprocess_v2 `{inputs['preprocess'][:12]}…`, "
        f"vectors `{inputs.get('vectors', '—')[:12]}…`. Trials logged: {board['trials']} done, {board['failed']} failed.",
        "",
    ]
    L += [
        "## Best system per dimension",
        "",
        "Best candidate = best Phase 3 system; production today is a reference only (it may have "
        "been trained on validation posts) and is never a selection candidate.",
        "",
        "| Dimension | Metric | Best candidate | Pooled | Platform mean | Production today (possible overlap) |",
        "|---|---|---|---|---|---|",
    ]
    for dim, d in board["dimensions"].items():
        b, ref = (
            best_candidate(d["rows"]),
            next((r for r in d["rows"] if r["approach"] == "REF"), None),
        )
        if b:
            L.append(
                f"| {dim} | {d['primary']} | {b['system']} | {fmt(b['pooled'])} | "
                f"{fmt(b.get('platform_mean'))} | {fmt(ref['pooled']) if ref else '—'} |"
            )
    L += [
        "",
        "## Structured features: B+ − B per head",
        "",
        "Same head and trial budget, with and without the structured features; best seed-13 trial "
        "of each, paired creator bootstrap (\\* = interval excludes 0). Verdict per dimension: "
        "over probe and MLP (the trained heads, as in model C): *helps* if one gains significantly "
        "and none loses, *hurts* in the mirror case, *mixed* if both. kNN is shown but not counted: "
        "appending the structured columns changes its distance, not a learned weight (D104).",
        "",
        "| Dimension | Head | B+ | B | Δ pooled | Instagram | YouTube | Verdict |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for dim, d in board["dimensions"].items():
        verdict = structured_verdict(d.get("structured", []))
        for r in d.get("structured", []):
            L.append(
                f"| {dim} | {r['head']} | {r['b_plus']:.3f} | {r['b']:.3f} | "
                f"{paired_cell(r['subsets']['pooled'])} | {paired_cell(r['subsets']['instagram'])} | "
                f"{paired_cell(r['subsets']['youtube'])} | {verdict} |"
            )
    for dim, d in board["dimensions"].items():
        L += [
            "",
            f"## {dim} — {d['primary']} ({d['posts']:,} validation posts)",
            "",
            "| System | Trials | Pooled | Instagram | YouTube | Platform mean | Seeds (mean ± SD) | Secondary |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for r in d["rows"]:
            seeds = (
                f"{r['seeds']['mean']:.3f} ± {r['seeds']['sd']:.3f} (n={r['seeds']['n']})"
                if r["seeds"]["sd"] is not None
                else "—"
            )
            sec = ", ".join(
                f"{k} {v:.3f}"
                for k, v in r["secondary"].items()
                if v is not None and not np.isnan(v)
            )
            if "format_macro_f1" in r:
                sec += f", macro-F1 {r['format_macro_f1']['value']:.3f}"
            L.append(
                f"| {r['system']} | {r['trials']} | {fmt(r['pooled'])} | {fmt(r.get('instagram'))} | {fmt(r.get('youtube'))} | {fmt(r.get('platform_mean'))} | {seeds} | {sec} |"
            )
        if d["paired"]:
            L += [
                "",
                "Paired differences (a − b, pooled; significant when the interval excludes 0):",
                "",
                "| a | b | Δ pooled | Instagram | YouTube |",
                "|---|---|---|---|---|",
            ]
            for p in d["paired"]:
                L.append(
                    f"| {p['a']} | {p['b']} | {paired_cell(p['subsets']['pooled'])} | {paired_cell(p['subsets']['instagram'])} | {paired_cell(p['subsets']['youtube'])} |"
                )
    return "\n".join(L) + "\n"


def examples(data: D.Data, board: dict[str, Any], n: int = 8) -> list[dict[str, Any]]:
    """A few synthetic validation posts: cleaned body (handles already @user, links typed), gold
    labels and the best system's prediction. Public posts are never quoted in a committed file:
    their text can name the creator (a channel name, a first name), which no rule removes (D105)."""
    f = data.frame[data.validation]
    pick = sorted(f.post_id, key=lambda p: hashlib.sha256(("monastery:" + p).encode()).hexdigest())
    chosen = []
    for pid in pick:
        row = f[f.post_id == pid].iloc[0]
        if row.data_provenance != "SYNTHETIC" or not row.body_clean or len(row.body_clean) < 40:
            continue
        ex = {
            "ref": f"ex{len(chosen) + 1:02d}",
            "platform": row.platform,
            "provenance": row.data_provenance,
            "text": row.body_clean[:280] + ("…" if len(row.body_clean) > 280 else ""),
            "gold": {},
            "predicted": {},
        }
        for dim in ("category", "subcategory", "intent", "commercial_intent", "language"):
            s = spec(dim)
            d = board["dimensions"][dim]
            best = best_candidate(d["rows"])
            if row[f"{dim}_state"] != "labeled" or best is None:
                continue
            ex["gold"][dim] = row[dim]
            pred = pd.read_parquet(RUNS / best["run_id"] / "predictions_val.parquet").set_index(
                "post_id"
            )
            if pid in pred.index:
                ex["predicted"][dim] = {
                    "system": best["system"],
                    "label": s.labels[int(pred.loc[pid, list(s.labels)].to_numpy().argmax())],
                }
        chosen.append(ex)
        if len(chosen) >= n:
            break
    return chosen


def snapshot(board: dict[str, Any], data: D.Data, inputs: dict[str, str]) -> dict[str, Any]:
    slim = {
        dim: {
            "primary": d["primary"],
            "posts": d["posts"],
            "systems": [
                {
                    k: r[k]
                    for k in (
                        "system",
                        "trials",
                        "pooled",
                        "instagram",
                        "youtube",
                        "platform_mean",
                        "seeds",
                        "secondary",
                    )
                    if k in r
                }
                for r in d["rows"]
            ],
            "paired": d["paired"],
            "structured_features": {
                "per_head": d.get("structured", []),
                "verdict": structured_verdict(d.get("structured", [])),
            },
        }
        for dim, d in board["dimensions"].items()
    }
    return {
        "name": "monastery_snapshot_v1",
        "phase": 3,
        "generated_at": datetime.now(UTC).isoformat(),
        "split": "validation (the test file is never read)",
        "inputs": inputs,
        "notes": [
            "Instagram is mostly synthetic; YouTube is all public (platform ≈ provenance).",
            "Tags/formats: absent labels count as negatives, so precision is a lower bound.",
            "Headline macro-F1 over measurable labels only; low-support labels separate.",
            "Examples: synthetic posts only (public captions can name their creator); cleaned body text, handles as @user, links as their type.",
        ],
        "leaderboard": slim,
        "examples": examples(data, board),
    }


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--snapshot", type=Path)
    a = p.parse_args(argv)
    data = D.load(DATASET, FEATURES, None)
    inputs = input_hashes()
    board = build(data)
    a.out.write_text(markdown(board, inputs))
    if a.snapshot:
        a.snapshot.write_text(
            json.dumps(snapshot(board, data, inputs), indent=1, default=float, ensure_ascii=False)
            + "\n"
        )
    print(json.dumps({"out": str(a.out), "trials": board["trials"]}))


if __name__ == "__main__":
    main()
