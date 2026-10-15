"""Self-contained HTML and SVG charts; no browser services or CDN dependencies."""
# ruff: noqa: E501
# HTML attributes and display strings retain readable template boundaries.

import html
import json
from pathlib import Path

from tools.caption_classifier import core


def chart(title, values):
    width = 1000
    maximum = max([v for _, v in values] + [1])
    height = 40 + 30 * len(values)
    parts = [
        f'<h3>{html.escape(title)}</h3><svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{html.escape(title)}" viewBox="0 0 {width} {height}">'
    ]
    for index, (label, value) in enumerate(values):
        y = 20 + index * 30
        parts.append(
            f'<text x="0" y="{y + 14}" font-size="13">{html.escape(str(label))}</text>'
            f'<rect x="310" y="{y}" width="{600 * value / maximum}" height="20" fill="#4263eb"/>'
            f'<text x="{320 + 600 * value / maximum}" y="{y + 14}" font-size="13">{value}</text>'
        )
    return "".join(parts) + "</svg>"


def render(data, split):
    overall = split["overview"]
    parts = [
        '<!doctype html><meta charset="utf-8"><title>BrandBridge dataset preparation</title>',
        "<style>body{font:16px system-ui;margin:32px;max-width:1250px}table{border-collapse:collapse;width:100%;margin:16px 0}td,th{border:1px solid #ccc;padding:7px;text-align:left}svg{max-width:100%}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style>",
        "<h1>Dataset preparation</h1>",
        f"<p>{html.escape(data['dataset']['name'])} · {overall['captions']} captions · {overall['creators']} creators · {overall['groups']} connected groups</p>",
        "<p>Caption percentage = positive captions / all captions in the displayed partition. "
        "Assignment percentage = assignments of this label / all assignments in its dimension. "
        "Multi-label caption percentages can exceed 100% in total. Missing dimensions are unavailable, never negative.</p>",
        "<p>Reference labels are human judgments, not independently verified truth. Origin counts are per eligible caption/dimension; source-review details and exclusions are retained in the manifest/summary.</p>",
    ]
    parts.append(
        "<p>Frozen reference eligibility: "
        + html.escape(json.dumps(data["reference"]["options"], ensure_ascii=False))
        + "</p>"
    )
    for warning in split["warnings"]:
        parts.append("<p><strong>Warning:</strong> " + html.escape(warning) + "</p>")
    parts.append(
        chart(
            "Captions per creator (largest 40)",
            sorted(overall["captions_per_creator"].items(), key=lambda x: (-x[1], x[0]))[:40],
        )
    )
    if split.get("partitions"):
        parts.append(
            chart(
                "Captions per split",
                [(name, stats["captions"]) for name, stats in split["partitions"].items()],
            )
        )
    for name, stats in [("Overall", overall)] + list(split.get("partitions", {}).items()):
        parts.append("<h2>" + html.escape(name) + "</h2>")
        if "actual_ratio" in stats:
            parts.append(
                f"<p>Target {stats['target_ratio']:.1%}; actual {stats['actual_ratio']:.1%}; deviation {stats['deviation']:+.1%}. {stats['captions']} captions; {stats['creators']} creators.</p>"
            )
            parts.append(
                "<p>Blank captions: "
                + str(stats["blank_captions"])
                + "; known unusable: "
                + str(stats["known_unusable_captions"])
                + "</p>"
            )
            parts.append(
                "<details><summary>Largest connected groups in this split</summary><pre>"
                + html.escape(json.dumps(stats["largest_groups"], indent=2))
                + "</pre></details>"
            )
        for dimension, details in stats["dimensions"].items():
            parts.append(
                f"<h3>{dimension}: {details['covered']}/{stats['captions']} covered ({details['coverage_percent']:.1f}%)</h3>"
            )
            parts.append("<p>Origins: " + html.escape(json.dumps(details["origins"])) + "</p>")
            parts.append(
                chart(
                    dimension + " positive captions",
                    [(k, v["positive_captions"]) for k, v in details["labels"].items()],
                )
            )
            if "target_covered" in details:
                parts.append(
                    f"<p>Target covered: {details['target_covered']:.2f}; coverage count deviation: {details['coverage_count_deviation']:+.2f}.</p>"
                )
            parts.append(
                "<table><tr><th>Label</th><th>Positive captions</th><th>Target positives</th><th>Count deviation</th><th>Caption %</th><th>Assignment %</th><th>Creators</th><th>Groups</th><th>Rare / missing</th></tr>"
            )
            for label, v in details["labels"].items():
                parts.append(
                    "<tr>"
                    + "".join(
                        "<td>" + html.escape(str(x)) + "</td>"
                        for x in (
                            label,
                            v["positive_captions"],
                            round(v["target_positive_captions"], 2)
                            if "target_positive_captions" in v
                            else "—",
                            round(v["positive_count_deviation"], 2)
                            if "positive_count_deviation" in v
                            else "—",
                            round(v["caption_percent"], 2),
                            round(v["assignment_percent"], 2),
                            v["creators"],
                            v["groups"],
                            "Missing"
                            if not v["positive_captions"]
                            else "Rare"
                            if v["rare"]
                            else "",
                        )
                    )
                    + "</tr>"
                )
            parts.append(
                "</table><p>Common label combinations:</p><pre>"
                + html.escape(json.dumps(details["combinations"], ensure_ascii=False, indent=2))
                + "</pre>"
            )
    parts.append(
        "<h2>Diagnostics, exclusions and largest groups</h2><pre>"
        + html.escape(
            json.dumps(
                {
                    k: v
                    for k, v in overall.items()
                    if k not in ("dimensions", "captions_per_creator")
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        + "</pre>"
    )
    parts.append(
        "<h2>Validation and settings</h2><pre>"
        + html.escape(
            json.dumps(
                {
                    "validation": split.get("validation"),
                    "settings": split["settings"],
                    "fingerprint": split["fingerprint"],
                },
                indent=2,
            )
        )
        + "</pre>"
    )
    return "".join(parts)


def write_report(directory, data, split):
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    (root / "report.html").write_text(render(data, split), encoding="utf-8")
    core.write_json(
        root / "summary.json",
        {k: v for k, v in split.items() if k not in ("membership", "group_ids")},
    )
