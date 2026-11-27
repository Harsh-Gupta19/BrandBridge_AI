"""Phase 5 report: docs/ml/content-understanding/phase5_report.md, SVG charts (reliability,
risk-coverage) under docs/ml/content-understanding/phase5/, and monastery_snapshot_v3.json.
Reads the step outputs in data/content_understanding/phase5 (no training)."""

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments.phase3 import ROOT

OUT = ROOT / "data/content_understanding/phase5"
DOCS = ROOT / "docs/ml/content-understanding"
CHARTS = DOCS / "phase5"
COLORS = {"A": "#1f6feb", "B": "#d4730b", "B+": "#2e9e5b", "C": "#9b51e0"}
SINGLE = ("category", "subcategory", "intent", "commercial_intent", "language")


def _r(name: str):
    path = OUT / name
    return json.loads(path.read_text()) if path.exists() else None


def ci(v: dict | None, digits: int = 3) -> str:
    if not v or v.get("value") is None:
        return "—"
    lo, hi = v["ci95"]
    return f"{v['value']:.{digits}f} [{lo:.{digits}f}, {hi:.{digits}f}]"


def diff(d: dict) -> str:
    p = d["subsets"]["pooled"]
    star = " *" if p["significant"] else ""
    return f"{p['diff']:+.3f} [{p['ci95'][0]:+.3f}, {p['ci95'][1]:+.3f}]{star}"


# ---------- SVG (no plotting library) ----------


def line_svg(
    series: dict[str, list[tuple[float, float]]],
    title: str,
    xlabel: str,
    ylabel: str,
    *,
    diagonal: bool = False,
    ymax: float = 1.0,
) -> str:
    W, H, L, B, T, Rm = 380, 300, 48, 40, 28, 12
    pw, ph = W - L - Rm, H - B - T

    def px(x, y):
        return L + x * pw, T + ph - min(y, ymax) / ymax * ph

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
        'font-family="sans-serif" font-size="11">',
        f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
        f'<text x="{W / 2}" y="16" text-anchor="middle" font-weight="bold">{title}</text>',
        f'<rect x="{L}" y="{T}" width="{pw}" height="{ph}" fill="none" stroke="#999"/>',
    ]
    for k in range(6):
        x0, y0 = px(k / 5, 0)
        _, y1 = px(0, ymax * k / 5)
        parts.append(f'<text x="{x0}" y="{T + ph + 14}" text-anchor="middle">{k / 5:.1f}</text>')
        parts.append(f'<text x="{L - 4}" y="{y1 + 4}" text-anchor="end">{ymax * k / 5:.2f}</text>')
    parts.append(f'<text x="{L + pw / 2}" y="{H - 6}" text-anchor="middle">{xlabel}</text>')
    parts.append(
        f'<text x="12" y="{T + ph / 2}" text-anchor="middle" '
        f'transform="rotate(-90 12 {T + ph / 2})">{ylabel}</text>'
    )
    if diagonal:
        (a, b), (c, d) = px(0, 0), px(1, min(1, ymax))
        parts.append(
            f'<line x1="{a}" y1="{b}" x2="{c}" y2="{d}" stroke="#bbb" stroke-dasharray="4 3"/>'
        )
    for i, (name, pts) in enumerate(series.items()):
        color = COLORS.get(name.split()[0], "#555")
        path = " ".join(f"{x:.1f},{y:.1f}" for x, y in (px(*p) for p in pts))
        parts.append(f'<polyline points="{path}" fill="none" stroke="{color}" stroke-width="1.8"/>')
        parts.append(f'<text x="{L + 8}" y="{T + 14 + 13 * i}" fill="{color}">{name}</text>')
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def charts(cal: dict[str, Any]) -> dict[str, str]:
    CHARTS.mkdir(parents=True, exist_ok=True)
    out = {}
    for dim in SINGLE:
        fams = cal.get(dim, {})
        rel = {
            f"{fam} (ECE {v['ece_after']:.3f})": [
                (b["confidence"], b["accuracy"]) for b in v["reliability_after"]
            ]
            for fam, v in fams.items()
        }
        name = f"reliability_{dim}.svg"
        (CHARTS / name).write_text(
            line_svg(
                rel,
                f"{dim}: reliability after calibration",
                "confidence",
                "accuracy",
                diagonal=True,
            )
        )
        rc = {
            f"{fam} (AURC {v['risk_coverage']['aurc']:.3f})": [
                (p["coverage"], p["risk"]) for p in v["risk_coverage"]["curve"]
            ]
            for fam, v in fams.items()
        }
        ymax = max([p[1] for pts in rc.values() for p in pts] + [0.05])
        name_rc = f"risk_coverage_{dim}.svg"
        (CHARTS / name_rc).write_text(
            line_svg(
                rc, f"{dim}: risk-coverage", "coverage", "risk (error)", ymax=round(ymax + 0.05, 2)
            )
        )
        out[dim] = (name, name_rc)
    return out


# ---------- markdown ----------


def rules_section(rules: dict) -> list[str]:
    L = ["## 1. Rules (first match wins; kept if validation precision ≥ 0.90, D112)", ""]
    for which in ("commercial", "language"):
        r = rules[which]
        L += [
            f"**{which.capitalize()}** — `{r['version']}` (sha256 `{r['sha256'][:12]}…`), order "
            + " → ".join(f"`{n}`" for n in r["order"]),
            "",
            "| Rule | Label | Train precision (fired) | Validation fired | Validation precision [95% CI] | Kept | Lower bound < 0.90 |",
            "|---|---|---|---|---|---|---|",
        ]
        for n, v in r["validation"].items():
            t = r["train_as_applied"][n]
            tp = f"{t['precision']:.3f} ({t['fired']})" if t["precision"] is not None else "— (0)"
            vp = (
                f"{v['precision']:.3f} [{v['ci95'][0]:.3f}, {v['ci95'][1]:.3f}]"
                if v["precision"] is not None
                else "—"
            )
            L.append(
                f"| `{n}` | {v['label']} | {tp} | {v['fired']} | {vp} | {'yes' if v['kept'] else 'no'} | "
                f"{'flag' if v['flag_lower_bound'] else ''} |"
            )
        L.append("")
    ev = rules["commercial"]["order_evidence_train"]
    L += [
        f"Rule order (D113): on train, {ev['posts_matching_C1_and_C2']} posts match both the "
        f"sponsorship (C1) and the affiliate (C2) patterns; annotators labelled them "
        + ", ".join(f"{k} {v}" for k, v in ev["labels"].items())
        + " → C1 before C2 (frozen before validation was read).",
        "",
    ]
    return L


def commercial_section(com: dict) -> list[str]:
    L = [
        "## 2. Commercial intent: four modes (RQ3, D114)",
        "",
        f"Kept rules: {', '.join('`' + k + '`' for k in com['kept_rules']) or 'none'}. "
        "M1 model only · M2 rules first, model trained on the posts no kept rule decides · "
        "M3 rule-match flags (C1–C3) as model features · M4 M1 overridden where a kept rule fires. "
        "Macro-F1 (measurable labels), pooled, 95% creator-bootstrap interval; Δ = mode − M1 "
        "(paired; \\* = interval excludes 0).",
        "",
        "| System | M1 | M2 | M3 | M4 | Δ M2 | Δ M3 | Δ M4 | Rule-decided posts |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for fam, r in com["systems"].items():
        vals = [f"{r[m]['macro_f1']:.3f}" for m in ("M1", "M2", "M3", "M4")]
        ds = [diff(r["paired_vs_M1"][m]) for m in ("M2", "M3", "M4")]
        L.append(
            f"| {fam} {r['variant']} | "
            + " | ".join(vals)
            + " | "
            + " | ".join(ds)
            + f" | {r['decided_by_RULE_posts']} |"
        )
        if "M1_local" in r:
            pl = r["paired_vs_M1_local"]
            vals = [r["M1_local"], r["M2"], r["M3"], r["M4_local"]]
            L.append(
                f"| {fam} {r['variant']}, M1 refitted locally | "
                + " | ".join(f"{v['macro_f1']:.3f}" for v in vals)
                + " | "
                + " | ".join(diff(pl[m]) for m in ("M2", "M3", "M4"))
                + f" | {r['decided_by_RULE_posts']} |"
            )
    for fam, r in com["systems"].items():
        if "platform_check" in r:
            pc = r["platform_check"]
            L += [
                "",
                f"{fam}: its Phase 3 run was fitted on Colab (Linux x86); refitted here (macOS "
                f"ARM) with the same code and settings it agrees on {pc['argmax_agreement']:.1%} of "
                f"posts (largest probability difference {pc['max_abs_diff']:.2f}; macro-F1 local − "
                f"Colab {diff(pc['local_vs_colab_M1'])}). Its M2 / M3 were trained here, so the "
                "locally refitted M1 is the fair baseline for its modes (D119).",
            ]
    return L + [""]


def language_section(lang: dict) -> list[str]:
    L = [
        "## 3. Language (RQ3, D118)",
        "",
        f"Romanised-Hindi word list: {lang['lexicon_words']} words (train only, ≥ 10 creators; "
        "kept local and on the private Drive; SHA-256 in `config/romanised_hindi_v1.sha256`, rebuilt "
        "from train by `python -m app.ml.training.content_understanding.experiments.phase5.language`). "
        "Models are trained on all language-labelled posts; "
        "kept script rules decide first. Headline: **Hinglish F1**.",
        "",
        "| System | Hinglish F1 [95% CI] | Macro-F1 [95% CI] | Δ macro-F1 vs char_lr (model only) |",
        "|---|---|---|---|",
    ]
    rows = sorted(lang["systems"].items(), key=lambda kv: -kv[1]["hinglish_f1"]["value"])
    for name, v in rows:
        L.append(
            f"| {name} | {ci(v['hinglish_f1'])} | {ci(v['macro_f1'])} | "
            f"{diff(v['paired_macro_vs_char_lr'])} |"
        )
    return L + [""]


def calibration_section(cal: dict, files: dict) -> list[str]:
    L = [
        "## 4. Calibration (temperature per head, 2-fold creator cross-fitting; target ECE ≤ 0.05)",
        "",
        "| Dimension | System | Scores | T (fold 0 / 1) | ECE before | ECE after | ≤ 0.05 |",
        "|---|---|---|---|---|---|---|",
    ]
    for dim in SINGLE:
        for fam, v in cal.get(dim, {}).items():
            t = v["temperature"]
            L.append(
                f"| {dim} | {fam} {v['variant']} | {v.get('scores', 'stored')} | "
                f"{t['fold_0']:.2f} / {t['fold_1']:.2f} | "
                f"{v['ece_before']:.3f} | {v['ece_after']:.3f} | {'yes' if v['meets_target'] else 'no'} |"
            )
    L += ["", "Reliability after calibration (dashed = perfect):", ""]
    L += [f"![{dim}](phase5/{files[dim][0]})" for dim in SINGLE if dim in files]
    L += [
        "",
        "## 5. Abstain (calibrated top probability < τ; τ cross-fitted for ~90% coverage)",
        "",
        "| Dimension | System | τ (fold 0 / 1) | Coverage | Error, all posts | Error, covered | AURC |",
        "|---|---|---|---|---|---|---|",
    ]
    for dim in SINGLE:
        for fam, v in cal.get(dim, {}).items():
            a, t = v["at_tau"], v["tau"]
            L.append(
                f"| {dim} | {fam} {v['variant']} | {t['fold_0']:.3f} / {t['fold_1']:.3f} | "
                f"{a['coverage']:.3f} | {a['risk_all']:.3f} | {a['risk_covered']:.3f} | "
                f"{v['risk_coverage']['aurc']:.3f} |"
            )
    L += ["", "Risk-coverage:", ""]
    L += [f"![{dim}](phase5/{files[dim][1]})" for dim in SINGLE if dim in files]
    L += [
        "",
        "Hierarchy — when the subcategory abstains, a confident category is kept:",
        "",
        "| System | Posts | Subcategory abstains | Category kept |",
        "|---|---|---|---|",
    ]
    for fam, h in cal.get("hierarchy", {}).items():
        L.append(
            f"| {fam} | {h['posts']} | {h['subcategory_abstains']} | "
            f"{h['category_kept_when_subcategory_abstains']} |"
        )
    L += [
        "",
        "Intent `unclear` (not a trained class; refit scores, D116): abstain rate on `unclear` "
        "posts vs false-abstain rate on the other intent posts.",
        "",
        "| System | `unclear` posts | Abstain on `unclear` | False abstain on others |",
        "|---|---|---|---|",
    ]
    for fam, u in cal.get("intent_unclear", {}).items():
        L.append(
            f"| {fam} | {u['unclear_posts']} | {u['abstain_rate_on_unclear']:.3f} | "
            f"{u['false_abstain_rate_on_others']:.3f} |"
        )
    return L + [""]


def refit_section(ref: dict | None) -> list[str]:
    if not ref:
        return []
    L = [
        "Intent refit reproduction check (D116): the refit scores the stored Phase 3 posts again.",
        "",
        "| System | Max abs. difference | Argmax agreement | Reproduced |",
        "|---|---|---|---|",
    ]
    for fam, v in ref["systems"].items():
        L.append(
            f"| {fam} {v['variant']} | {v['max_abs_diff']:.2e} | {v['argmax_agreement']:.4f} | "
            f"{'yes' if v['reproduced'] else 'no'} |"
        )
    return L + [""]


def markdown(rules, com, lang, cal, ref, files) -> str:
    L = [
        "# Phase 5 — rules, calibration, abstain (validation)",
        "",
        "Validation only; the test file is never read. Systems: best seed-13 Phase 3 trial of A, "
        "best B (probe / kNN / MLP) and B+ per dimension; model C plugs in later (M1 and M4). "
        "Rules were written on train and frozen before validation was read. Weighted by the 1/n "
        "prose weights; intervals are 95% creator bootstraps (1,000). Instagram is mostly "
        "synthetic, YouTube all public.",
        "",
    ]
    if rules:
        L += rules_section(rules)
    if com:
        L += commercial_section(com)
    if lang:
        L += language_section(lang)
    if cal:
        L += calibration_section(cal, files)
    L += refit_section(ref)
    return "\n".join(L)


# ---------- Monastery snapshot v3 ----------


def snapshot(rules, com, lang, cal) -> dict[str, Any]:
    from app.ml.training.content_understanding.experiments.phase3 import RUNS
    from app.ml.training.content_understanding.experiments.phase5.run import load_data, val_frame

    data = load_data()
    examples = []
    if com:
        val = val_frame(data, "commercial_intent")
        fam, sysr = max(com["systems"].items(), key=lambda kv: kv[1]["M4"]["macro_f1"])
        rid = sysr["M4"]["run_id"]
        pred = pd.read_parquet(RUNS / rid / "predictions_val.parquet").set_index("post_id")
        by = pd.read_parquet(RUNS / rid / "decided_by.parquet").set_index("post_id").decided_by
        syn = val[val.data_provenance == "SYNTHETIC"]
        order = sorted(
            syn.post_id, key=lambda p: hashlib.sha256(("monastery3:" + p).encode()).hexdigest()
        )
        want = {"RULE": 3, "MODEL": 3}
        for pid in order:
            row = syn[syn.post_id == pid].iloc[0]
            kind = by.loc[pid]
            if want.get(kind, 0) == 0 or not row.body_clean or len(row.body_clean) < 40:
                continue
            want[kind] -= 1
            labels = [c for c in pred.columns]
            examples.append(
                {
                    "ref": f"ex{len(examples) + 1:02d}",
                    "text": row.body_clean[:280] + ("…" if len(row.body_clean) > 280 else ""),
                    "commercial_gold": row.commercial_intent,
                    "commercial_pred": labels[int(np.argmax(pred.loc[pid].to_numpy()))],
                    "decided_by": kind,
                    "system": f"{fam} {sysr['variant']} M4",
                }
            )
            if not any(want.values()):
                break
    summary = {
        "rules_kept": {k: rules[k]["kept"] for k in ("commercial", "language")} if rules else {},
        "commercial_modes": {
            fam: {m: r[m]["macro_f1"] for m in ("M1", "M2", "M3", "M4")}
            for fam, r in (com or {}).get("systems", {}).items()
        },
        "language_hinglish_f1": {
            k: v["hinglish_f1"]["value"] for k, v in (lang or {}).get("systems", {}).items()
        },
        "ece_after": {
            dim: {fam: v["ece_after"] for fam, v in (cal or {}).get(dim, {}).items()}
            for dim in SINGLE
        },
        "abstain_coverage": {
            dim: {fam: v["at_tau"]["coverage"] for fam, v in (cal or {}).get(dim, {}).items()}
            for dim in SINGLE
        },
    }
    return {
        "name": "monastery_snapshot_v3",
        "phase": 5,
        "generated_at": datetime.now(UTC).isoformat(),
        "split": "validation (the test file is never read)",
        "notes": [
            "Rules frozen on train before validation; kept if validation precision >= 0.90.",
            "Calibration and abstain thresholds are cross-fitted by creator on validation.",
            "Examples: synthetic posts only (D105); cleaned body text.",
        ],
        "summary": summary,
        "examples": examples,
    }


def main() -> None:
    rules, com, lang = _r("rules.json"), _r("commercial.json"), _r("language.json")
    cal, ref = _r("calibration.json"), _r("intent_refit.json")
    files = charts(cal) if cal else {}
    (DOCS / "phase5_report.md").write_text(markdown(rules, com, lang, cal, ref, files))
    (DOCS / "monastery_snapshot_v3.json").write_text(
        json.dumps(snapshot(rules, com, lang, cal), indent=1, ensure_ascii=False, default=float)
        + "\n"
    )
    print(json.dumps({"report": str(DOCS / "phase5_report.md"), "charts": len(files) * 2}))
