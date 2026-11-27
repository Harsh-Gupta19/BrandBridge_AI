"""Counts of the coded error sheet (D131): per head and code. Only counts leave the sheet; the
sheet itself (public caption text) stays local / on the private Drive.

    python -m app.ml.training.content_understanding.experiments.phase6.error_codes <coded.csv>

Buckets (one per row): "both wrong" = G1 together with M1; "O: below threshold" / "O: low
threshold" = code O with that note (decision-rule cases, D141); otherwise the row's code set as
written (e.g. "G1", "G2;C1"). Code counts: rows mentioning each code (a row can count twice).
"""

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments.phase3 import ROOT
from app.ml.training.content_understanding.experiments.phase6.run import CODEBOOK

DOCS = ROOT / "docs/ml/content-understanding"


def codes_of(cell) -> list[str]:
    return [t.strip().upper() for t in re.split(r"[;,/+\s]+", str(cell or "")) if t.strip()]


def bucket(codes: list[str], note) -> str:
    note = str(note or "").lower()
    s = set(codes)
    if {"G1", "M1"} <= s:
        return "both wrong (G1 + M1)"
    if "O" in s and "below threshold" in note:
        return "O: below threshold"
    if "O" in s and "low threshold" in note:
        return "O: low threshold"
    return ";".join(codes) if codes else "(blank)"


def summarise(sheet: pd.DataFrame) -> dict:
    sheet = sheet.assign(_codes=sheet.codes.map(codes_of))
    sheet = sheet.assign(
        _bucket=[bucket(c, n) for c, n in zip(sheet._codes, sheet.notes, strict=True)]
    )
    unknown = sorted({c for cs in sheet._codes for c in cs} - set(CODEBOOK))
    per_code = {
        h: {c: int(g._codes.map(lambda cs, c=c: c in cs).sum()) for c in CODEBOOK}
        for h, g in sheet.groupby("head")
    }
    per_bucket = sheet.groupby(["head", "_bucket"]).size().unstack(fill_value=0)
    by_platform = sheet.groupby(["head", "platform", "_bucket"]).size()
    return {
        "rows": int(len(sheet)),
        "unknown_codes": unknown,
        "per_code": per_code,
        "per_bucket": {h: {b: int(v) for b, v in r.items() if v} for h, r in per_bucket.iterrows()},
        "per_bucket_by_platform": {
            f"{h} / {p}": {
                b: int(n) for (hh, pp, b), n in by_platform.items() if hh == h and pp == p
            }
            for h, p in sorted({(h, p) for h, p, _ in by_platform.index})
        },
        "totals_per_code": {c: int(sum(v[c] for v in per_code.values())) for c in CODEBOOK},
    }


def markdown(res: dict) -> str:
    heads = list(res["per_code"])
    L = [
        "# Phase 6 — coded error sheet: counts",
        "",
        f"{res['rows']} validation errors coded by the project owner (one coder; the 25-item "
        "self-recheck is reported separately). Counts only — the sheet stays local / on the "
        "private Drive. A row can carry several codes.",
        "",
        "## Rows mentioning each code",
        "",
        "| Code | Meaning | " + " | ".join(heads) + " | Total |",
        "|---|---|" + "---|" * (len(heads) + 1),
    ]
    for c, meaning in CODEBOOK.items():
        vals = [res["per_code"][h][c] for h in heads]
        L.append(f"| {c} | {meaning} | " + " | ".join(map(str, vals)) + f" | {sum(vals)} |")
    buckets = sorted({b for v in res["per_bucket"].values() for b in v})
    L += ["", "## One bucket per row", "",
          "\"both wrong\" = gold wrong and the model also wrong (G1 + M1); \"O: below / low "
          "threshold\" = tag decisions explained by the per-label thresholds (D141).", "",
          "| Bucket | " + " | ".join(heads) + " | Total |", "|---|" + "---|" * (len(heads) + 1)]  # fmt: skip
    for b in buckets:
        vals = [res["per_bucket"][h].get(b, 0) for h in heads]
        L.append(f"| {b} | " + " | ".join(map(str, vals)) + f" | {sum(vals)} |")
    if res["unknown_codes"]:
        L += ["", f"Codes outside the codebook: {', '.join(res['unknown_codes'])}"]
    return "\n".join(L) + "\n"


CAVEATS = [
    "**Single coder.** Every code comes from one person (the project owner).",
    "**Anchoring.** The coder saw the model's prediction next to the gold label, which can "
    'inflate G1 ("gold wrong") — the noise-adjusted estimates below are therefore optimistic '
    "upper bounds for the model, not corrected scores.",
    "**The 25-item self-recheck measures consistency, not this bias:** a coder can be "
    "consistently anchored.",
    "**Future gold set: blind double annotation** — two annotators, model output hidden, "
    "adjudicated disagreements (commercial intent first, D148).",
    "**Every test result carries the label-noise note** (D147): on the weak heads, about half "
    "of the sampled validation errors were coded as label problems.",
    "**No relabelling in this experiment** (D155): the gold labels have known errors, but "
    "dataset_v1 stays frozen until this experiment's results are reported. Relabelling, "
    "guideline fixes and a blind double-annotated gold set are a separate follow-up experiment "
    "planned from these results (priority: commercial intent, then language, then subcategory).",
]


def noise_markdown(noise: dict) -> list[str]:
    L = ["", "## Caveats and limitations", ""] + [f"- {c}" for c in CAVEATS]
    L += [
        "",
        "## Where the G1 rows come from (label source before the freeze, platform, provenance)",
        "",
        "G1 rate = share of the head's 50 sampled errors coded G1, by label source; Fisher exact "
        "test AI-finalised vs imported. Error population = all validation errors of the sampled "
        "system for that head.",
        "",
        "| Head (system) | G1 rows | G1 by source (ai / imported) | G1 rate ai / imported | Fisher OR, p | Error population ai / imported | G1 by platform (IG / YT) | G1 by provenance (public / synthetic) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for d, v in noise.items():
        gs, gr, ep = v["g1_by_source"], v["g1_rate_by_source"], v["error_population_by_source"]
        gp, gv, fx = v["g1_by_platform"], v["g1_by_provenance"], v["fisher_ai_vs_imported"]
        L.append(
            f"| {d} ({v['system']}) | {v['g1_rows']} | {gs.get('ai', 0)} / {gs.get('imported', 0)} | "
            f"{gr.get('ai', 0):.2f} / {gr.get('imported', 0):.2f} | {fx['odds_ratio']:.2f}, {fx['p']:.2f} | "
            f"{ep.get('ai', 0):.0%} / {ep.get('imported', 0):.0%} | {gp.get('INSTAGRAM', 0)} / {gp.get('YOUTUBE', 0)} | "
            f"{gv.get('PUBLIC_OBSERVABLE', 0)} / {gv.get('SYNTHETIC', 0)} |"
        )
    L += [
        "",
        "## Noise-adjusted post accuracy (single-coder estimates, upper bounds)",
        "",
        "Post accuracy = share of the head's validation posts with no error (unweighted; for tags "
        "and formats the whole label set must match). Each of the 50 sampled errors is credited "
        "back as model-correct: G1 alone = 1, G2 (without G1 / M1) = 0.5, everything else "
        '(including G1 + M1 "both wrong" and threshold rows) = 0. The sample is re-weighted to '
        "the error population by stratum (platform; for commercial intent and language also the "
        "quota confusion pair), then extrapolated to all errors of that system; 95% intervals "
        "from 2,000 stratified bootstrap resamples of the sample. Not a substitute for a blind "
        "gold set.",
        "",
        "| Head (system) | Validation posts | Errors | Observed accuracy | Credited share of errors | Adjusted accuracy [95% CI] |",
        "|---|---|---|---|---|---|",
    ]
    for d, v in noise.items():
        lo, hi = v["adjusted_ci95"]
        L.append(
            f"| {d} ({v['system']}) | {v['validation_posts']:,} | {v['error_population']:,} | "
            f"{v['observed_post_accuracy']:.3f} | {v['model_correct_share_of_errors']:.2f} | "
            f"{v['adjusted_post_accuracy']:.3f} [{lo:.3f}, {hi:.3f}] |"
        )
    return L + [""]


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("coded", type=Path)
    p.add_argument("--noise", type=Path, help="noise_analysis.json to add (D146)")
    a = p.parse_args(argv)
    res = summarise(pd.read_csv(a.coded, encoding="utf-8-sig"))
    text = markdown(res)
    if a.noise:
        text += "\n".join(noise_markdown(json.loads(a.noise.read_text())))
    (DOCS / "phase6_error_codes.md").write_text(text)
    json.dump(res, sys.stdout, indent=1)


if __name__ == "__main__":
    main()


# ---------- label-noise analysis (D146) ----------

# The runs the sheet was drawn from (D138): C2 = trial 7 (best C2 at sampling time), C1 = the
# 5-epoch best, A = best Phase 3 A trial. Pinned, because "best" moved after sampling.
SHEET_RUNS = {
    "subcategory": ("c", "20261127_p4_C_C2_multitask_s13_bf6659a7"),
    "subject_tags": ("c", "20261127_p4_C_C2_multitask_s13_bf6659a7"),
    "intent": ("c", "20261127_p4_C_C1_multitask_s13_f32fe9ab"),
    "commercial_intent": ("A", None),
    "language": ("A", None),
}
QUOTA = {
    "commercial_intent": {"affiliate_marketplace", "organic"},
    "language": {"hinglish", "english"},
}


def error_population(dim: str, base) -> pd.DataFrame:
    """Every validation error of the pinned system (as the sheet's sampler saw them)."""
    from app.ml.training.content_understanding.experiments.phase6 import run as P6

    kind, run_id = SHEET_RUNS[dim]
    ref = ("p3", P6.best_p3(dim, "A").run_id) if kind == "A" else ("c", run_id)
    orig = P6.finalists
    P6.finalists = lambda d, r=ref: {"pinned": r}  # error_rows uses the best finalist
    try:
        errs = P6.error_rows(dim, base)
    finally:
        P6.finalists = orig
    return errs


def strata(dim: str, platform: pd.Series, gold: pd.Series, pred: pd.Series) -> pd.Series:
    pair = QUOTA.get(dim)
    if pair is None:
        return platform.astype(str)
    q = gold.isin(pair) & pred.isin(pair)
    return platform.astype(str) + np.where(q, " | quota pair", " | other")


def model_correct_share(codes: list[str]) -> float:
    """G1 alone = model correct (1); G2 (without G1 / M1) = half (0.5); else error (0).
    G1 + M1 ("both wrong") stays an error; threshold rows (O) stay errors."""
    s = set(codes)
    if "G1" in s and "M1" not in s:
        return 1.0
    if "G2" in s and not s & {"G1", "M1"}:
        return 0.5
    return 0.0


def noise_analysis(sheet: pd.DataFrame, ids: pd.Series, base, n_boot: int = 2000) -> dict:
    """Per head: G1 breakdown vs the error population, and the noise-adjusted post accuracy."""
    from scipy.stats import fisher_exact

    f = base.frame.set_index("post_id")
    sheet = sheet.assign(post_id=sheet.sheet_id.map(ids), _codes=sheet.codes.map(codes_of))
    rng = np.random.default_rng(20261127)
    out = {}
    for dim, g in sheet.groupby("head"):
        pop = error_population(dim, base)
        missing = set(g.post_id) - set(pop.post_id)
        g = g.assign(
            source=f.loc[g.post_id, "label_source_pre_freeze"].to_numpy(),
            provenance=f.loc[g.post_id, "data_provenance"].to_numpy(),
            g1=g._codes.map(lambda c: "G1" in c),
            credit=g._codes.map(model_correct_share),
        )
        pop = pop.assign(source=f.loc[pop.post_id, "label_source_pre_freeze"].to_numpy())
        g1 = g[g.g1]
        # G1 rate by label source within the sample (Fisher exact, AI-finalised vs imported)
        tab = pd.crosstab(g.source, g.g1).reindex(
            index=["ai", "imported"], columns=[False, True], fill_value=0
        )
        odds, p = fisher_exact(tab.to_numpy()) if tab.to_numpy().min() >= 0 else (np.nan, np.nan)
        # noise-adjusted post accuracy: sample re-weighted to the error population's strata
        s_pop = strata(dim, pop.platform, pop._gold, pop._pred).value_counts()
        s_g = strata(dim, g.platform, g.gold, g.predicted).to_numpy()
        n_s = pd.Series(s_g).value_counts()
        w = np.array([s_pop.get(x, 0) / n_s[x] for x in s_g], dtype=float)
        n_val = int(ap_rows_val(base, dim))
        E = len(pop)
        credit = g.credit.to_numpy()
        point, c_point = adjusted_accuracy(credit, w, E, n_val)
        groups = [np.flatnonzero(s_g == x) for x in n_s.index]
        boots = []
        for _ in range(n_boot):
            idx = np.concatenate([rng.choice(ix, len(ix)) for ix in groups])
            boots.append(adjusted_accuracy(credit[idx], w[idx], E, n_val)[0])
        out[dim] = {
            "system": g.system.iloc[0],
            "sample_rows": int(len(g)),
            "sample_rows_not_in_population": len(missing),
            "error_population": E,
            "validation_posts": n_val,
            "g1_rows": int(g.g1.sum()),
            "g1_by_source": g1.source.value_counts().to_dict(),
            "g1_by_platform": g1.platform.value_counts().to_dict(),
            "g1_by_provenance": g1.provenance.value_counts().to_dict(),
            "sample_by_source": g.source.value_counts().to_dict(),
            "g1_rate_by_source": {k: float(v) for k, v in g.groupby("source").g1.mean().items()},
            "fisher_ai_vs_imported": {"odds_ratio": float(odds), "p": float(p)},
            "error_population_by_source": pop.source.value_counts(normalize=True)
            .round(4)
            .to_dict(),
            "observed_post_accuracy": 1 - E / n_val,
            "model_correct_share_of_errors": c_point,
            "adjusted_post_accuracy": point,
            "adjusted_ci95": [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))],
        }
    return out


def adjusted_accuracy(credit, weights, E: int, n_val: int) -> tuple[float, float]:
    """Post accuracy if the weighted model-correct share c of the E errors is credited back."""
    c = float((weights * credit).sum() / weights.sum())
    return 1 - E * (1 - c) / n_val, c


def ap_rows_val(base, dim: str) -> int:
    from app.ml.training.content_understanding.experiments import approaches as ap
    from app.ml.training.content_understanding.experiments.labels import spec

    return int(ap.rows(base, spec(dim), True).val.sum())
