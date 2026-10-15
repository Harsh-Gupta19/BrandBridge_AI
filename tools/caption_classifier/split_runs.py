"""Saved-split model inputs and evaluation; never send reference answers to inference."""

from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.orm import Session

from tools.dataset_preparation.logic import PARTITIONS
from tools.dataset_preparation.service import Preparation

from . import core
from .evaluation import Evaluations

# Only implemented inference adapters belong here. Saved experiment configurations
# describe past executions; they do not imply support for a new model adapter.
MODELS = {"mdeberta": {"name": "mDeBERTa — Topic / Purpose", "model_id": core.MODEL_ID}}


class SplitRuns:
    def __init__(self, engine):
        self.engine = engine
        self.preparation = Preparation(engine)

    def inputs(self, split_id, partition, model="mdeberta"):
        if model not in MODELS:
            raise ValueError("Unsupported model adapter")
        if partition not in PARTITIONS:
            raise ValueError("Choose Train, Development or Test")
        data, split = self.preparation.load(split_id)
        # Build from an explicit whitelist, never from reference exports or raw
        # snapshots (which may contain answers, reviewer notes and biographies).
        posts = [
            {k: p[k] for k in ("post_id", "caption", "caption_sha256")}
            for p in data["dataset"]["posts"]
            if split["membership"][p["post_id"]] == partition
        ]
        return dict(
            dataset_id=data["dataset"]["dataset_id"],
            dataset_hash=data["dataset"]["dataset_hash"],
            split_id=split_id,
            split_version=split["version"],
            partition=partition,
            source_fingerprint=split["fingerprint"],
            posts=posts,
        )

    def write_inputs(self, split_id, partition, directory, model="mdeberta"):
        document = self.inputs(split_id, partition, model)
        path = Path(directory) / "model_inputs" / f"{partition}.json"
        path.parent.mkdir(parents=True, exist_ok=False)
        core.write_json(path, document)
        return str(path)

    def runs(self, split_id, partition):
        from .models import Configuration, Run

        self.inputs(split_id, partition)  # Verify saved identities before offering runs.
        with Session(self.engine) as session:
            rows = []
            for run, config in session.execute(
                sa.select(Run, Configuration)
                .join(Configuration, Configuration.id == Run.configuration_id)
                .order_by(Run.imported_at.desc())
            ):
                source = run.metadata_json.get("source_split", {})
                if source.get("split_id") == split_id and source.get("partition") == partition:
                    rows.append(
                        dict(
                            id=str(run.id),
                            posts=run.post_count,
                            model=config.model_id,
                            dimensions=config.specification["dimensions"],
                            thresholds=config.specification["thresholds"],
                            created_at=str(run.imported_at),
                        )
                    )
            return rows

    def evaluate(self, split_id, partition, run_ids, dimensions, operator):
        data, _ = self.preparation.load(split_id)
        return Evaluations(self.engine).compare(
            data["reference"]["id"],
            run_ids,
            dimensions,
            operator,
            split_id=split_id,
            partition=partition,
        )


def validate_run_source(engine, bundle):
    """Reject forged/mislabelled partition provenance when persisting predictions."""
    source = bundle.get("source_split")
    if not source:
        return
    expected = SplitRuns(engine).inputs(source["split_id"], source["partition"])
    if (
        bundle.get("source_dataset_id") != expected["dataset_id"]
        or bundle.get("source_dataset_hash") != expected["dataset_hash"]
        or source.get("source_fingerprint") != expected["source_fingerprint"]
        or source.get("split_version") != expected["split_version"]
    ):
        raise ValueError("Saved split source identity mismatch")
    hashes = {p["post_id"]: p["caption_sha256"] for p in expected["posts"]}
    if any(hashes.get(p["post_id"]) != p["caption_sha256"] for p in bundle["posts"]):
        raise ValueError("Run contains captions outside its declared partition")


def evaluation_report(result):
    """Readable evaluation artifact; answer keys belong here, never in model inputs."""
    import html
    import json

    def escape(value):
        return html.escape(str(value))

    def table(headers, rows):
        return (
            "<table><tr>"
            + "".join("<th>" + escape(h) + "</th>" for h in headers)
            + "</tr>"
            + "".join(
                "<tr>" + "".join("<td>" + escape(v) + "</td>" for v in row) + "</tr>"
                for row in rows
            )
            + "</table>"
        )

    parts = [
        '<!doctype html><meta charset="utf-8"><title>Split evaluation</title>',
        "<style>body{font:16px system-ui;margin:30px}table{border-collapse:collapse;margin:15px 0}"
        "td,th{border:1px solid #ccc;padding:8px}pre{white-space:pre-wrap}</style>",
        "<h1>Saved-split classification evaluation</h1>",
        "<p>Metrics are against frozen reference judgments. "
        "AI-assisted references are not an independent benchmark. "
        "Unavailable reference dimensions are excluded, not treated as negative labels. "
        "Multiple runs use their common exact-caption reference intersection.</p>",
        "<pre>"
        + escape(
            json.dumps(
                {
                    "split": result["split"],
                    "reference_options": result["reference_options"],
                    "missing_predictions": result["missing_reference_matches_by_run"],
                },
                indent=2,
            )
        )
        + "</pre>",
    ]
    summary = []
    for rid, run in result["runs"].items():
        for dimension, metrics in run["metrics"].items():
            summary.append(
                [
                    rid,
                    dimension,
                    metrics["captions"],
                    result["split"]["eligible_reference_counts"][dimension],
                    metrics["micro"]["precision"],
                    metrics["micro"]["recall"],
                    metrics["micro"]["f1"],
                    metrics["macro_f1_supported_labels"],
                    metrics["exact_set_accuracy"],
                ]
            )
    parts.append(
        table(
            [
                "Run",
                "Dimension",
                "Evaluated captions",
                "Eligible references",
                "Micro precision",
                "Micro recall",
                "Micro F1",
                "Macro F1 (supported labels)",
                "Exact-set accuracy",
            ],
            summary,
        )
    )
    for rid, run in result["runs"].items():
        parts.append("<h2>Run " + escape(rid) + "</h2>")
        parts.append(
            "<pre>" + escape(json.dumps(run["identity"], ensure_ascii=False, indent=2)) + "</pre>"
        )
        for dim, metrics in run["metrics"].items():
            parts.append("<h3>" + escape(dim) + "</h3>")
            parts.append(
                table(
                    ["Label", "Support", "Precision", "Recall", "F1", "TP", "FP", "FN"],
                    [
                        [
                            label,
                            m["support"],
                            m["precision"],
                            m["recall"],
                            m["f1"],
                            m["tp"],
                            m["fp"],
                            m["fn"],
                        ]
                        for label, m in metrics["per_label"].items()
                    ],
                )
            )
        parts.append(
            "<h3>First 30 mismatched reference/prediction sets</h3><pre>"
            + escape(json.dumps(run["errors"][:30], ensure_ascii=False, indent=2))
            + "</pre>"
        )
    return "".join(parts)
