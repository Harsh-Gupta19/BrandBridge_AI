"""Phase 7 report (docs/ml/content-understanding/phase7_report.md) and Monastery snapshot v4 from
data/content_understanding/phase7/results.json. Counts and rates only; no creator ids."""

import json
from datetime import UTC, datetime

from app.ml.training.content_understanding.experiments.phase3 import ROOT

OUT = ROOT / "data/content_understanding/phase7"
DOCS = ROOT / "docs/ml/content-understanding"


def ci(v: dict, d: int = 3) -> str:
    return f"{v['value']:.{d}f} [{v['ci95'][0]:.{d}f}, {v['ci95'][1]:.{d}f}]"


def markdown(r: dict) -> str:
    L = [
        "# Phase 7 — creator profiles (validation)",
        "",
        "Validation creators with ≥ 10 labelled category posts (production `MIN_COMPLETED_POSTS`). "
        "Predicted profiles from stored validation predictions (calibrated, Phase 5 code) vs the "
        "**reference profile from the annotated labels of the same posts** — the reference carries "
        "the same label noise (D145–D147): agreement measures consistency with the annotation, not "
        "with the truth. Primary metric (protocol section 4): primary-niche top-1 agreement (top-2 "
        "with it); content-area Jaccard is the key secondary. Ties (paired creator-bootstrap CI "
        "includes 0) go to the simpler method, M1 < M2 < M3 < M4. 95% intervals: 1,000 creator "
        "resamples."
        + (
            " **C is provisional (C2's single best) until the C1 / C2 choice (D143).**"
            if r["provisional_c"]
            else ""
        ),
        "",
        "Methods: M1 hard counts (production today); M2 calibrated probabilities; M3 M2 × "
        "within-creator 1/n × recency; M4 M3 without abstaining posts. Decisions: category fit = "
        "category in content areas (14 per creator); R4 = language group in the creator's "
        "languages (share ≥ 0.10, ≥ 3 posts); sponsored-heavy = sponsored share (brand_sponsored + "
        "affiliate) > 0.35 (production `reciprocal.authenticity` tolerance).",
        "",
        "## Headline: public creators (D156)",
        "",
        "Creators whose posts are mostly public. Synthetic-majority and AI-finalised-majority "
        "creators sit at a ceiling (top-1 = 1.0), so all-creator numbers flatter the profiles.",
        "",
        "| System (chosen method) | Creators | Top-1 niche | In top-2 | Content-area Jaccard | R4 κ | Sponsored-heavy κ |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, s in r["systems"].items():
        ch = s["choice"]["chosen"]
        x = s.get("methods_public", {}).get(ch)
        if x:
            L.append(
                f"| {name} ({ch}) | {x['creators']} | {ci(x['top1'])} | {x['top2']['value']:.3f} | "
                f"{ci(x['jaccard'])} | {x['r4_language']['kappa']:.2f} | {x['sponsored_heavy']['kappa']:.2f} |"
            )
    L += [
        "",
        "**Least reliable output: sponsored-heavy** (authenticity input; κ 0.43–0.66 over all "
        "creators, few positive creators) — treat it as a weak signal.",
        "",
        "**Recommendation only (no production change):** the stability curve (top-1 ≈ 0.97 at 10 "
        "posts, ≈ 0.985 at 20; Jaccard 0.86 → 0.89) suggests a future content-policy-v2 could raise "
        "`sufficient_support` (`MIN_COMPLETED_POSTS`) from 10 toward 20 posts.",
        "",
        "## All validation creators",
        "",
    ]
    for name, s in r["systems"].items():
        m = s["methods"]
        L += [
            f"## {name} — chosen **{s['choice']['chosen']}** (highest top-1: {s['choice']['best_by_top1']}), "
            f"half-life {'∞' if s['half_life']['chosen'] is None else s['half_life']['chosen']}",
            "",
            "| Method | Top-1 niche | In top-2 | Content-area Jaccard | Category share MAE / JS | Language MAE / JS | Sponsored MAE | Category fit agr. / κ | R4 agr. / κ | Sponsored-heavy agr. / κ |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for k in ("M1", "M2", "M3", "M4"):
            x = m[k]
            L.append(
                f"| {k} | {ci(x['top1'])} | {x['top2']['value']:.3f} | {ci(x['jaccard'])} | "
                f"{x['share_mae']['value']:.4f} / {x['share_js']['value']:.4f} | "
                f"{x['lang_mae']['value']:.4f} / {x['lang_js']['value']:.4f} | {x['sponsored_mae']['value']:.4f} | "
                f"{x['category_fit']['agreement']:.3f} / {x['category_fit']['kappa']:.2f} | "
                f"{x['r4_language']['agreement']:.3f} / {x['r4_language']['kappa']:.2f} | "
                f"{x['sponsored_heavy']['agreement']:.3f} / {x['sponsored_heavy']['kappa']:.2f} |"
            )
        hl = s["half_life"]
        L += ["", "Recency half-life (M3), public-only and synthetic-only profiles (D150): top-1 by H; Δ vs H = ∞ (\\* = significant).", "",
              "| Posts | Creators | H = 90 | 180 | 365 | ∞ |", "|---|---|---|---|---|---|"]  # fmt: skip
        for prov in ("PUBLIC_OBSERVABLE", "SYNTHETIC"):
            h = hl[prov]
            cells = []
            for k in ("90", "180", "365"):
                dd = h["vs_infinity"][k]
                cells.append(
                    f"{h['top1'][k]:.3f} ({dd['diff']:+.3f}{' *' if dd['significant'] else ''})"
                )
            L.append(
                f"| {prov.lower()} | {h['creators']} | "
                + " | ".join(cells)
                + f" | {h['top1']['None']:.3f} |"
            )
        st = s["stability"]
        ch = s["choice"]["chosen"]
        L += ["", f"Stability ({st['creators']} creators with ≥ 50 labelled posts; profile from n posts vs the reference from all; random = mean of 20 draws):", "",
              "| n | Top-1 random | Top-1 most recent | Jaccard random | Jaccard most recent | Share MAE random |", "|---|---|---|---|---|---|"]  # fmt: skip
        for n in (5, 10, 20, 50):
            a, b = st[ch][f"random:{n}"], st[ch][f"most_recent:{n}"]
            L.append(
                f"| {n} | {a['top1']:.3f} | {b['top1']:.3f} | {a['jaccard']:.3f} | {b['jaccard']:.3f} | {a['share_mae']:.4f} |"
            )
        L += [
            "",
            f"Slices ({ch}):",
            "",
            "| Slice | Creators | Top-1 | Jaccard |",
            "|---|---|---|---|",
        ]
        for col, vals in s["slices"].items():
            for v, x in vals.items():
                L.append(f"| {col}: {v} | {x['creators']} | {x['top1']:.3f} | {x['jaccard']:.3f} |")
        L.append("")
    return "\n".join(L)


def snapshot(r: dict) -> dict:
    return {
        "name": "monastery_snapshot_v4",
        "phase": 7,
        "generated_at": datetime.now(UTC).isoformat(),
        "split": "validation (the test file is never read)",
        "notes": [
            "Reference profiles use the same (noisy) annotated labels as the predictions' targets.",
            "Primary: primary-niche top-1 agreement; key secondary: content-area Jaccard.",
            "No creator ids or captions: aggregate rates only.",
        ],
        "provisional_c": r["provisional_c"],
        "systems": {
            name: {
                "chosen_method": s["choice"]["chosen"],
                "half_life_days": s["half_life"]["chosen"],
                "top1": s["methods"][s["choice"]["chosen"]]["top1"]["value"],
                "jaccard": s["methods"][s["choice"]["chosen"]]["jaccard"]["value"],
                "r4_kappa": s["methods"][s["choice"]["chosen"]]["r4_language"]["kappa"],
                "stability_top1_random": {
                    n: s["stability"][s["choice"]["chosen"]][f"random:{n}"]["top1"]
                    for n in (5, 10, 20, 50)
                },
            }
            for name, s in r["systems"].items()
        },
    }


def main() -> None:
    r = json.loads((OUT / "results.json").read_text())
    (DOCS / "phase7_report.md").write_text(markdown(r))
    (DOCS / "monastery_snapshot_v4.json").write_text(json.dumps(snapshot(r), indent=1) + "\n")
    print(json.dumps({"report": str(DOCS / "phase7_report.md")}))


if __name__ == "__main__":
    main()
