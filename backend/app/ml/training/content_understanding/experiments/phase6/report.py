"""Phase 6 report: docs/ml/content-understanding/phase6_report.md (+ SVG confusion heatmaps) from
the step outputs in data/content_understanding/phase6. The error sheet itself stays local / on the
private Drive (public caption text); only its codebook and counts are written here."""

import json

from app.ml.training.content_understanding.experiments.metrics import benjamini_hochberg, holm
from app.ml.training.content_understanding.experiments.phase3 import ROOT
from app.ml.training.content_understanding.experiments.phase6.run import CODEBOOK

OUT = ROOT / "data/content_understanding/phase6"
DOCS = ROOT / "docs/ml/content-understanding"
CHARTS = DOCS / "phase6"
SUBS = ("pooled", "instagram", "youtube", "youtube_truncated")


def _r(name):
    p = OUT / name
    return json.loads(p.read_text()) if p.exists() else None


def d(x: dict | None) -> str:
    if not x:
        return "—"
    star = " *" if x["significant"] else ""
    return f"{x['diff']:+.3f}{star}"


def ci(v: dict) -> str:
    return f"{v['value']:.3f} [{v['ci95'][0]:.3f}, {v['ci95'][1]:.3f}]"


def heatmap_svg(labels: list[str], rows: list[list[float]], title: str) -> str:
    n = len(labels)
    cell, left, top = 22, 230, 40
    W, H = left + cell * n + 20, top + cell * n + 200
    short = [lab[:32] for lab in labels]
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
        'font-family="sans-serif" font-size="10">',
        f'<rect width="{W}" height="{H}" fill="#fff"/>',
        f'<text x="{W / 2}" y="16" text-anchor="middle" font-weight="bold" font-size="12">{title}</text>',
    ]
    for i in range(n):
        out.append(
            f'<text x="{left - 4}" y="{top + cell * i + 15}" text-anchor="end">{short[i]}</text>'
        )
        x = left + cell * i + 14
        y = top + cell * n + 6
        out.append(f'<text x="{x}" y="{y}" transform="rotate(60 {x} {y})">{short[i]}</text>')
        for j in range(n):
            v = rows[i][j]
            shade = int(255 - 200 * min(v, 1.0))
            color = f"rgb({shade},{shade},255)" if i == j else f"rgb(255,{shade},{shade})"
            out.append(
                f'<rect x="{left + cell * j}" y="{top + cell * i}" width="{cell}" height="{cell}" '
                f'fill="{color}" stroke="#eee"><title>{labels[i]} → {labels[j]}: {v:.3f}</title></rect>'
            )
    out.append(
        f'<text x="{left}" y="{H - 8}">rows: gold (row-normalised, weighted); columns: predicted; '
        "blue = correct, red = confusion</text>"
    )
    out.append("</svg>")
    return "\n".join(out) + "\n"


def adjusted_table(rows: list[tuple[str, dict]], title: str) -> list[str]:
    """rows: (label, pooled comparison with diff / ci95 / p_value). Holm and BH over the family."""
    rows = [(k, v) for k, v in rows if v and v.get("p_value") is not None]
    if not rows:
        return []
    p = [v["p_value"] for _, v in rows]
    h, q = holm(p), benjamini_hochberg(p)
    order = sorted(range(len(rows)), key=lambda i: p[i])
    L = [
        title,
        "",
        "Raw bootstrap p (two-sided, 10,000 creator resamples, +1 correction; intervals use the "
        "protocol's 1,000), Holm-adjusted p "
        "(family-wise) and Benjamini–Hochberg q (false discovery rate) over this family of "
        f"{len(rows)} comparisons. **confirmed** = Holm p < 0.05; **BH only** = q < 0.05 but not "
        "Holm; **exploratory** = neither (including effects whose raw CI excludes 0).",
        "",
        "| Comparison | Δ [95% CI] | p | Holm p | BH q | Status |",
        "|---|---|---|---|---|---|",
    ]
    for i in order:
        k, v = rows[i]
        status = "confirmed" if h[i] < 0.05 else "BH only" if q[i] < 0.05 else "exploratory"
        L.append(
            f"| {k} | {v['diff']:+.3f} [{v['ci95'][0]:+.3f}, {v['ci95'][1]:+.3f}] | "
            f"{p[i]:.4f} | {h[i]:.4f} | {q[i]:.4f} | {status} |"
        )
    return L + [""]


def ablation_section(ab: dict) -> list[str]:
    L = [
        "## 1. Input ablations on B (one change at a time; Δ = ablation − default)",
        "",
        "Best Phase 3 B head per dimension with its parameters unchanged; MLP heads averaged over 3 "
        "seeds; all vectors from one GPU run (`phase6_gpu`, D133). Paired creator bootstrap "
        "(1,000; \\* = raw interval excludes 0). Multiple comparisons: see the adjusted table "
        "below (Holm, Benjamini–Hochberg); effects that do not survive adjustment are exploratory.",
        "",
    ]
    names = list(next(iter(ab["dimensions"].values()))["ablations"])
    L += ["| Dimension (head, default) | " + " | ".join(names) + " |",
          "|---|" + "---|" * len(names)]  # fmt: skip
    for dim, v in ab["dimensions"].items():
        cells = [
            d(v["ablations"][n]["minus_default"]["pooled"]) if n in v["ablations"] else "n/a"
            for n in names
        ]
        L.append(
            f"| {dim} ({v['head']}, {v['default']['pooled']['value']:.3f}) | "
            + " | ".join(cells)
            + " |"
        )
    L += ["", "YouTube posts truncated at 256 tokens (the slice the long-input variants target):", "",
          "| Dimension | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]  # fmt: skip
    for dim, v in ab["dimensions"].items():
        cells = [
            d(v["ablations"][n]["minus_default"].get("youtube_truncated"))
            if n in v["ablations"]
            else "n/a"
            for n in names
        ]
        L.append(f"| {dim} | " + " | ".join(cells) + " |")
    fam = [
        (f"{dim} / {name}", v["ablations"][name]["minus_default"]["pooled"])
        for dim, v in ab["dimensions"].items()
        for name in v["ablations"]
    ]
    L += [""] + adjusted_table(
        fam, "### Input ablations adjusted for multiple comparisons (pooled)"
    )
    return L + [""]


def training_section(tr: dict) -> list[str]:
    L = ["## 2. Training ablations", "",
         "| Dimension | 1/n prose weights off (Δ) | Hashtag prior off on B+ (Δ) |", "|---|---|---|"]  # fmt: skip
    for dim in tr["no_prose_weights"]:
        a = tr["no_prose_weights"][dim]["minus_default"]
        b = tr["no_hashtag_prior"].get(dim, {}).get("minus_with_prior")
        L.append(f"| {dim} | {d(a['pooled'])} (IG {d(a['instagram'])}, YT {d(a['youtube'])}) | "
                 f"{d(b['pooled']) if b else '—'} |")  # fmt: skip
    L += ["", "Class weights (sqrt inverse frequency − none), from the existing Phase 3 trials at the best C:", "",
          "| System / dimension | Best uses | Δ pooled | Δ Instagram | Δ YouTube |", "|---|---|---|---|---|"]  # fmt: skip
    for k, v in tr["class_weights"].items():
        m = v["sqrt_minus_none"]
        L.append(
            f"| {k} | {v['best_uses']} | {d(m['pooled'])} | {d(m['instagram'])} | {d(m['youtube'])} |"
        )
    fam = [
        (f"1/n weights off / {k}", v["minus_default"]["pooled"])
        for k, v in tr["no_prose_weights"].items()
    ]
    fam += [
        (f"hashtag prior off (B+) / {k}", v["minus_with_prior"]["pooled"])
        for k, v in tr["no_hashtag_prior"].items()
    ]
    fam += [
        (f"class weights sqrt − none / {k}", v["sqrt_minus_none"]["pooled"])
        for k, v in tr["class_weights"].items()
    ]
    L += [""] + adjusted_table(
        fam, "### Training ablations adjusted for multiple comparisons (pooled)"
    )
    return L + [""]


def slices_section(sl: dict) -> list[str]:
    L = ["## 3. Slices (finalists; primary metric, pooled CI; — = below 20 posts / 5 creators)", ""]
    for dim, systems in sl.items():
        names = list(systems)
        L += [
            f"### {dim}",
            "",
            "| Slice | " + " | ".join(names) + " |",
            "|---|" + "---|" * len(names),
        ]
        first = systems[names[0]]
        for group, parts in first.items():
            for part in parts:
                cells = []
                for n in names:
                    x = systems[n][group].get(part, {})
                    cells.append(
                        f"{x['value']:.3f} (n={x['posts']})" if x.get("measurable") else "—"
                    )
                L.append(f"| {group}: {part} | " + " | ".join(cells) + " |")
        L.append("")
    return L


def confusion_section(cf: dict) -> list[str]:
    CHARTS.mkdir(parents=True, exist_ok=True)
    L = ["## 4. Confusion matrices", ""]
    for dim, systems in cf.items():
        if dim == "intent_by_format_A":
            continue
        for name, v in systems.items():
            if "row_normalised" in v and dim in (
                "category",
                "commercial_intent",
                "intent",
                "language",
            ):
                fname = f"confusion_{dim}_{name.replace('+', 'plus')}.svg"
                (CHARTS / fname).write_text(
                    heatmap_svg(v["labels"], v["row_normalised"], f"{dim} — {name}")
                )
        best = next(iter(systems.values()))
        L += [f"### {dim}", ""]
        if "top_confusions" in best:
            for name, v in systems.items():
                top = "; ".join(
                    f"{p['gold']} → {p['predicted']} {p['share_of_gold']:.0%}"
                    for p in v["top_confusions"][:6]
                )
                L.append(f"- **{name}**: {top}")
            if dim in ("category", "commercial_intent", "intent", "language"):
                L += [
                    "",
                    " ".join(
                        f"![{dim} {n}](phase6/confusion_{dim}_{n.replace('+', 'plus')}.svg)"
                        for n in systems
                    ),
                ]
        else:
            for name, v in systems.items():
                miss = ", ".join(x["label"] for x in v["most_missed"][:6])
                false = ", ".join(x["label"] for x in v["most_false"][:6])
                L.append(f"- **{name}** — most missed: {miss}; most falsely predicted: {false}")
        L.append("")
    fb = cf.get("intent_by_format_A")
    if fb:
        L += ["Intent (A) — share of gold editorial formats among intent errors vs correct posts:", "",
              "| Format | Errors | Correct |", "|---|---|---|"]  # fmt: skip
        for k in fb["errors"]:
            L.append(f"| {k} | {fb['errors'][k]:.3f} | {fb['correct'].get(k, 0):.3f} |")
    return L + [""]


def sheet_section(es: dict) -> list[str]:
    L = ["## 5. Error-coding sheet (D131)", "",
         f"{es['rows']} validation errors, 50 per weak head, from each head's best candidate system "
         f"({', '.join(f'{k}: {v}' for k, v in es['systems'].items())}); about half per platform; "
         "commercial includes ≥ 20 affiliate ↔ organic confusions and language ≥ 15 Hinglish ↔ "
         "English. One coder (the project owner) plus a 25-item self-recheck after a gap. The sheet "
         "holds public caption text, so it stays local and on the private Drive "
         "(`phase6/error_sheet/`); only the codebook and, after coding, the counts come into git.",
         "", "| Code | Meaning |", "|---|---|"]  # fmt: skip
    L += [f"| {k} | {v} |" for k, v in CODEBOOK.items()]
    return L + [""]


def main() -> None:
    ab, tr, sl, cf, es = (_r(n) for n in ("ablations.json", "training.json", "slices.json",
                                           "confusion.json", "error_sheet_summary.json"))  # fmt: skip
    L = ["# Phase 6 — ablations, slices, confusion, error analysis (validation)", "",
         "Validation only; the test file is never read. Instagram is mostly synthetic, YouTube all "
         "public. Weighted by the 1/n prose weights.", ""]  # fmt: skip
    for part, fn in ((ab, ablation_section), (tr, training_section), (sl, slices_section),
                     (cf, confusion_section), (es, sheet_section)):  # fmt: skip
        if part:
            L += fn(part)
    (DOCS / "phase6_report.md").write_text("\n".join(L))
    print(json.dumps({"report": str(DOCS / "phase6_report.md")}))


if __name__ == "__main__":
    main()
