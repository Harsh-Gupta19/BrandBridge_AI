"""Self-contained aggregate reports; no captions, invented probabilities or mixed leaderboards."""

from __future__ import annotations

import csv
import html
import json
from pathlib import Path

from .config import CLASSES


def csv_table(path: Path, rows: list[dict]) -> None:
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=keys)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    k: json.dumps(v, ensure_ascii=False)
                    if isinstance(v, (list, dict))
                    else v
                    for k, v in row.items()
                }
            )


def comparison_report(root: Path, leaderboard: list[dict], selection: dict) -> None:
    """One aggregate entry point; private predictions stay in candidate folders."""
    rows = []
    for row in leaderboard:
        metrics = json.loads((root / row["run_id"] / "metrics.json").read_text())
        random = next(
            (
                r
                for r in metrics["breakdowns"]
                if r["dimension"] == "relabel_group" and r["value"] == "5_random"
            ),
            None,
        )
        values = [
            row["run_id"],
            metrics["n_eval"],
            row["macro_f1"],
            metrics["accuracy"],
            row["brand_high_precision"],
            row["accepted"],
            row["creators"],
            row["qualifies"],
            random["support"] if random else 0,
            random["metrics"]["macro_f1"] if random else None,
        ]
        cells = []
        for value in values:
            formatted = (
                f"{value:.4f}"
                if isinstance(value, float)
                else str(value)
                if value is not None
                else "Unavailable"
            )
            cells.append("<td>" + html.escape(formatted) + "</td>")
        cells.append(
            '<td><a href="'
            + html.escape(row["run_id"], quote=True)
            + '/report.html">Details</a></td>'
        )
        rows.append("<tr>" + "".join(cells) + "</tr>")
    headings = [
        "Candidate",
        "Validation n",
        "Macro-F1",
        "Accuracy",
        "Brand high precision",
        "Accepted",
        "Creators",
        "Qualifies",
        "Random n",
        "Random macro-F1",
        "Report",
    ]
    selected = selection["winner"] or "No candidate meets selection requirements"
    (root / "comparison.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Output 02 comparison</title><style>body{font:16px system-ui;margin:30px;color:#193047}table{border-collapse:collapse}td,th{padding:10px;border:1px solid #ccd;text-align:left}p{max-width:1000px}a{color:#1259a7}</style><h1>Output 02 — Validation comparison</h1><p>Selected: <strong>'
        + html.escape(selected)
        + "</strong></p><p>Confident hand labels only. Threshold fitting and selection share Validation: these are exploratory results, not independent confirmation. Targeted-pool scores are not unbiased real-world estimates. The random-group subset is reported separately; inspect its class/creator support before interpreting it.</p><table><thead><tr>"
        + "".join("<th>" + h + "</th>" for h in headings)
        + "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table><p>Rule bands are routing decisions, not calibrated probabilities or proof of payment. Test and external unseen data were not evaluated. Per-candidate reports include bootstrap intervals, rule audits, group support, genuine classifier calibration, thresholds and exclusions.</p></html>"
    )


def report(root: Path, metrics: dict) -> None:
    csv_table(root / "per_class.csv", metrics["per_class"])
    csv_table(root / "rule_audit.csv", metrics["rule_audit"])
    csv_table(root / "band_audit.csv", metrics["band_audit"])
    csv_table(
        root / "confusion.csv",
        [
            dict(true_class=name, **{CLASSES[j]: int(v) for j, v in enumerate(row)})
            for name, row in zip(CLASSES, metrics["confusion"], strict=True)
        ],
    )
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    images = []
    for j, name in enumerate(CLASSES):
        data = metrics["probability_metrics"][name]
        csv_table(root / f"pr_curve_{j}.csv", data["curve"])
        fig, ax = plt.subplots(figsize=(5, 3))
        curve = data["curve"]
        if curve:
            ax.step(
                [r["recall"] for r in curve],
                [r["precision"] for r in curve],
                where="post",
            )
        else:
            ax.text(0.5, 0.5, data["reason"], ha="center", wrap=True)
        ax.set(
            xlabel="Recall", ylabel="Precision", title=name, xlim=(0, 1), ylim=(0, 1)
        )
        fig.tight_layout()
        fig.savefig(root / f"pr_curve_{j}.png")
        plt.close(fig)
        import base64

        images.append(
            '<img alt="PR curve" src="data:image/png;base64,'
            + base64.b64encode((root / f"pr_curve_{j}.png").read_bytes()).decode()
            + '">'
        )
    safe = html.escape(
        json.dumps(metrics, indent=2, ensure_ascii=False, allow_nan=False)
    )
    (root / "report.html").write_text(
        '<!doctype html><html><meta charset="utf-8"><title>Output02 validation</title><style>body{font:15px system-ui;max-width:1100px;margin:30px auto}pre{white-space:pre-wrap;overflow-wrap:anywhere}img{max-width:48%}</style><h1>Output02 commercial intent</h1><p>Literal disclosures and commercial intent; not proof of payment or competitor exclusion. Exploratory validation thresholds, not independently confirmed guarantees.</p>'
        + "".join(images)
        + "<pre>"
        + safe
        + "</pre></html>"
    )
    (root / "summary.md").write_text(
        "# Output02\n\nReference: confident hand-label file; independent human review not assumed.\n\n"
        + f"Macro-F1: {metrics['macro_f1']}; accuracy: {metrics['accuracy']}; Brand-sponsored high precision: {metrics['brand_high']['precision']}.\n\nSee report.html and metrics.json for supports, exclusions, uncertainty and definitions.\n"
    )
