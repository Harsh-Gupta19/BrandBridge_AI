"""Typed local artifacts and safe aggregate HTML; reuse Output01 seals/events."""

from __future__ import annotations

import csv
import html
import json
import subprocess
from importlib.metadata import version
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pyarrow as pa
import pyarrow.parquet as pq

from experiments.output_01.portable.brandbridge_output01.embedding_cache import (
    atomic_json,
)
from experiments.output_01.portable.brandbridge_output01.val_io import event, seal

from .config import ROOT


def csv_table(path, rows):
    rows = list(rows)
    keys = list(dict.fromkeys(k for row in rows for k in row))
    with Path(path).open("x", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=keys)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    k: json.dumps(v, ensure_ascii=False, allow_nan=False)
                    if isinstance(v, (dict, list)) or v is None
                    else v
                    for k, v in row.items()
                }
            )


def export_predictions(root, rows):
    """Explicit Arrow fields, including empty probability maps and nullable confidence."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    strings = [
        "post_id",
        "creator_id",
        "split",
        "raw_caption",
        "lang_text",
        "script",
        "dominant_other_script",
        "language_group",
        "label_source",
        "rule_name",
        "true_language_group",
        "true_language_detail",
        "model_version",
        "taxonomy_version",
        "preprocessing_version",
        "script_rule_version",
        "iso_mapping_version",
        "iso_mapping_source",
        "iso_mapping_warning",
        "review_reason",
        "identity_component_id",
        "routing_version",
    ]
    bools = [
        "needs_review",
        "iso_mapping_provisional",
        "primary_eligible",
        "dominant_other_script_tie",
        "model_confidence_review",
        "iso_mapping_review",
        "zero_allowed_probability",
    ]
    fields = [pa.field(k, pa.string()) for k in strings] + [
        pa.field(k, pa.bool_()) for k in bools
    ]
    fields += [
        pa.field(k, pa.float64())
        for k in [
            "hinglish_word_rate",
            "language_confidence",
            "unrecognised_letter_share",
            "devanagari_english_token_share",
            "devanagari_latin_sentence",
        ]
    ]
    fields += [
        pa.field(k, pa.int64())
        for k in ["hinglish_word_count", "unrecognised_letter_count"]
    ]
    fields += [
        pa.field(k, pa.map_(pa.string(), pa.float64()))
        for k in ["script_shares", "language_probs", "raw_language_probs"]
    ]
    fields += [
        pa.field("iso_languages", pa.list_(pa.string())),
        pa.field("label_provenance", pa.string()),
    ]
    normalized = [
        dict(
            r,
            label_provenance=json.dumps(r.get("label_provenance"), ensure_ascii=False),
        )
        for r in rows
    ]
    table = pa.Table.from_pylist(normalized, schema=pa.schema(fields))
    pq.write_table(table, root / "predictions.parquet", compression="zstd")
    restored = pq.read_table(root / "predictions.parquet").to_pylist()
    if len(restored) != len(rows) or any(
        a["lang_text"] != b["lang_text"]
        or a["language_confidence"] != b["language_confidence"]
        or dict(a["language_probs"] or []) != b["language_probs"]
        for a, b in zip(restored, rows, strict=True)
    ):
        raise ValueError("Typed prediction round trip failed")
    csv_table(root / "predictions.csv", rows)


def report(root, metrics, title):
    """Reports contain aggregate metrics only, never captions or held-out data."""
    root = Path(root)
    for name in ("per_class", "breakdowns", "threshold_coverage", "rule_audit"):
        csv_table(root / (name + ".csv"), metrics.get(name, []))
    if metrics.get("confusion"):
        csv_table(
            root / "confusion.csv",
            [
                dict(
                    true_class=name,
                    **dict(zip(metrics["confusion_labels"], values, strict=True)),
                )
                for name, values in zip(
                    metrics["confusion_labels"], metrics["confusion"], strict=True
                )
            ],
        )
    safe = html.escape(
        json.dumps(metrics, ensure_ascii=False, indent=2, allow_nan=False)
    )

    def percentage(value):
        return "Unavailable" if value is None else f"{100 * value:.1f}%"

    table = "<table><tr><th>Language</th><th>Precision</th><th>Recall</th><th>F1</th><th>Posts</th><th>Creators</th></tr>"
    for row in metrics.get("per_class", []):
        values = [
            row["name"],
            percentage(row["precision"]),
            percentage(row["recall"]),
            percentage(row["f1"]),
            row["support"],
            row["creator_support"],
        ]
        table += (
            "<tr>"
            + "".join("<td>" + html.escape(str(v)) + "</td>" for v in values)
            + "</tr>"
        )
    table += "</table>"
    headline = (
        "<p><b>Validation posts:</b> "
        + str(metrics.get("n_eval", 0))
        + " &nbsp; <b>Macro-F1:</b> "
        + percentage(metrics.get("macro_f1"))
        + " &nbsp; <b>Accuracy:</b> "
        + percentage(metrics.get("accuracy"))
        + "</p>"
    )
    (root / "report.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>'
        + html.escape(title)
        + "</title><style>body{font:16px system-ui;max-width:1100px;margin:30px auto}pre{white-space:pre-wrap;overflow-wrap:anywhere}table{border-collapse:collapse;width:100%}th,td{padding:10px;text-align:left;border-bottom:1px solid #ddd}</style><h1>"
        + html.escape(title)
        + "</h1>"
        + headline
        + table
        + "<p>Train/Validation only. Finalized-pipeline references; independent human review is not established. Script and ISO rules are compatibility policies.</p><details><summary>Full metrics, supports and caveats</summary><pre>"
        + safe
        + "</pre></details></html>"
    )
    (root / "summary.txt").write_text(
        f"{title}\nValidation n={metrics.get('n_eval')}; fixed-four-class macro-F1={metrics.get('macro_f1')}; accuracy={metrics.get('accuracy')}\nInternal Test closed; external unseen untouched. See report.html for supports, exclusions and limitations.\n"
    )


def environment():
    import platform

    return {
        "python": platform.python_version(),
        "packages": {
            k: version(k)
            for k in [
                "numpy",
                "scipy",
                "scikit-learn",
                "pyarrow",
                "joblib",
                "regex",
                "PyYAML",
                "pydantic",
            ]
        },
        "git_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "git_dirty": bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"], cwd=ROOT, text=True
            )
        ),
    }


def code_bundle(destination):
    """Allowlist modules required for offline inference, not the full repository."""
    paths = list((ROOT / "experiments/output_03/brandbridge_output03").glob("*.py"))
    shared = ROOT / "experiments/output_01/portable/brandbridge_output01"
    paths += [
        shared / name
        for name in [
            "__init__.py",
            "preprocessing.py",
            "reader.py",
            "schema.py",
            "val_io.py",
            "embedding_cache.py",
        ]
    ]
    # Source-only data adapters are included, but dependencies are imported lazily.
    with ZipFile(destination, "x", ZIP_DEFLATED) as archive:
        for path in sorted(paths):
            archive.write(path, path.relative_to(ROOT))


__all__ = ["atomic_json", "csv_table", "event", "seal"]
