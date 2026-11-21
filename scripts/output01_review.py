"""Private local shadow review export and explicit append-only corrections import."""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

import sqlalchemy as sa
from app.core.output01_inputs import source_input_hash
from app.core.output01_shadow_config import dev_url
from app.models.creator_content_item import CreatorContentItem
from app.models.output01_storage import ContentItemPrediction, ContentModelVersion
from app.models.research import ContentItemReviewQueue
from app.models.social_account import SocialAccount
from app.schemas.output01_storage import HumanLabelCreate
from app.services.output01_storage import Output01StorageService
from sqlalchemy.orm import Session

HEADS = ("category", "subcategory", "subject_tags", "editorial_format", "intent")
REVIEW_ROOT = ROOT / ".local/output_01/phase3_review"


def safe_cell(value):
    # Preserve private text for display while preventing spreadsheet formula execution.
    text = "" if value is None else str(value)
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def export(db, version, output):
    output = Path(output).resolve()
    if not output.is_relative_to(REVIEW_ROOT.resolve()):
        raise ValueError(
            "Caption exports must stay in the ignored private phase3_review directory"
        )
    if output.exists():
        raise ValueError("Review exports are append-only; choose a new filename")
    output.parent.mkdir(parents=True, exist_ok=True)
    names = {}
    taxonomy = ROOT / ".local/output_01/runtime/AC/bundle/taxonomy.json"
    if taxonomy.exists():
        for rows in json.loads(taxonomy.read_text())["label_indexes"].values():
            for row in rows:
                names[row["id"]] = row["requested"]
    counts = Counter()
    distributions = defaultdict(Counter)
    low = defaultdict(Counter)
    rows_exported = 0
    fields = [
        "prediction_id",
        "content_item_id",
        "input_hash",
        "platform",
        "caption",
        "status",
        "category",
        "subcategory",
        "subject_tags",
        "editorial_format",
        "intent",
        "flags",
    ] + ["correction_" + h for h in HEADS]
    q = (
        sa.select(
            ContentItemPrediction,
            CreatorContentItem,
            SocialAccount.platform,
            ContentItemReviewQueue,
        )
        .join(
            CreatorContentItem,
            CreatorContentItem.id == ContentItemPrediction.content_item_id,
        )
        .join(SocialAccount, SocialAccount.id == CreatorContentItem.social_account_id)
        .outerjoin(
            ContentItemReviewQueue,
            ContentItemReviewQueue.prediction_id == ContentItemPrediction.id,
        )
        .join(ContentModelVersion, ContentModelVersion.id == ContentItemPrediction.model_version_id)
        .where(ContentModelVersion.model_version == version)
        .order_by(ContentItemPrediction.content_item_id)
    )
    with output.open("x", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for p, item, platform, queue in db.execute(q.execution_options(yield_per=256)):
            current = source_input_hash(item.caption, item.metrics_json)
            if p.input_hash != current:
                continue
            platform = platform.value if hasattr(platform, "value") else str(platform)
            counts[p.status] += 1
            counts["current_predictions"] += 1
            for head in ("category", "subcategory", "intent"):
                label = getattr(p, head + "_id")
                getattr(p, head + "_score")
                if label:
                    distributions[head][label] += 1
            for head in ("subject_tags", "editorial_format"):
                distributions[head].update(v["id"] for v in getattr(p, head))
            if p.gate_reason:
                distributions["gate_reasons"][p.gate_reason] += 1
            if p.status == "completed":
                low["platform_total"][platform] += 1
                low["category_total"][p.category_id or "none"] += 1
            if queue and "low_score" in queue.reasons:
                low["platform_low"][platform] += 1
                low["category_low"][p.category_id or "none"] += 1
            if queue is None or queue.resolved_at is not None:
                continue

            def scored(head, prediction=p):
                label = getattr(prediction, head + "_id")
                score = getattr(prediction, head + "_score")
                return (
                    {"id": label, "name": names.get(label, label), "score": score}
                    if label
                    else None
                )

            values = {
                "prediction_id": str(p.id),
                "content_item_id": str(item.id),
                "input_hash": p.input_hash,
                "platform": platform,
                "caption": safe_cell(item.caption),
                "status": p.status,
                "flags": json.dumps(queue.reasons),
            }
            for head in HEADS:
                labels = (
                    getattr(p, head)
                    if head in ("subject_tags", "editorial_format")
                    else scored(head)
                )
                if isinstance(labels, list):
                    labels = [dict(v, name=names.get(v["id"], v["id"])) for v in labels]
                values[head] = json.dumps(labels, ensure_ascii=False)
                values["correction_" + head] = ""
            writer.writerow(values)
            rows_exported += 1
    summary = {
        "kind": "shadow counts only; NOT accuracy",
        "model_version": version,
        "counts": dict(counts),
        "review_csv_rows": rows_exported,
        "distributions": {k: dict(v) for k, v in distributions.items()},
        "low_score_counts": {k: dict(v) for k, v in low.items()},
        "current_revisions_only": True,
        "low_score_denominator": "completed current predictions with model scores",
        "low_score_shares": {
            dimension: {
                key: low[dimension + "_low"][key] / total
                for key, total in low[dimension + "_total"].items()
                if total
            }
            for dimension in ("platform", "category")
        },
    }
    summary_path = output.with_suffix(".summary.json")
    summary_path.write_text(json.dumps(summary, indent=2) + "\n")
    counts_path = output.with_suffix(".counts.csv")
    with counts_path.open("x", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["shadow_counts_not_accuracy", "label", "count", "denominator", "share"]
        )
        for group, values in summary["distributions"].items():
            denominator = (
                counts["completed"]
                if group
                in ("subcategory", "intent", "subject_tags", "editorial_format")
                else counts["gated"]
                if group == "gate_reasons"
                else sum(values.values())
            )
            for label, count in sorted(
                values.items(), key=lambda pair: (-pair[1], pair[0])
            ):
                writer.writerow(
                    [
                        group,
                        label,
                        count,
                        denominator,
                        count / denominator if denominator else "",
                    ]
                )
        for dimension in ("platform", "category"):
            for label, total in low[dimension + "_total"].items():
                count = low[dimension + "_low"][label]
                writer.writerow(
                    ["low_score_by_" + dimension, label, count, total, count / total]
                )
    return summary


def import_corrections(db, path, reviewer):
    service = Output01StorageService(db)
    requests = []
    with Path(path).open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        prediction = service.repo.prediction(UUID(row["prediction_id"]))
        if (
            prediction is None
            or str(prediction.content_item_id) != row["content_item_id"]
            or prediction.input_hash != row["input_hash"]
        ):
            raise ValueError("Review prediction identity mismatch")
        if (
            service.current_input_hash(prediction.content_item_id)
            != prediction.input_hash
        ):
            raise ValueError("Stale review input: export the current revision again")
        for head in HEADS:
            value = row.get("correction_" + head, "").strip()
            if not value:
                continue
            if head in ("subject_tags", "editorial_format"):
                value = json.loads(value)
            requests.append(
                HumanLabelCreate(
                    content_item_id=prediction.content_item_id,
                    prediction_id=prediction.id,
                    input_hash=prediction.input_hash,
                    model_version=prediction.model_version,
                    head=head,
                    label_value=value,
                    labelled_by=reviewer,
                    source="review_queue",
                )
            )
    # Each label is append-only and committed by the storage service. Never write model outputs as human labels.
    ids = [str(service.append_human_label(request)) for request in requests]
    return {"appended_human_labels": len(ids), "label_ids": ids}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["export", "import"])
    p.add_argument("--database-url", required=True)
    p.add_argument("--model-version")
    p.add_argument("--csv", type=Path)
    p.add_argument("--reviewer-id", type=UUID)
    args = p.parse_args()
    engine = sa.create_engine(dev_url(args.database_url), hide_parameters=True)
    with Session(engine, expire_on_commit=False) as db:
        if args.command == "export":
            if not args.model_version:
                p.error("--model-version required for export")
            path = args.csv or REVIEW_ROOT / (
                "review_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + ".csv"
            )
            result = export(db, args.model_version, path)
            result["csv"] = str(path)
        else:
            if not args.csv or not args.reviewer_id:
                p.error("--csv and --reviewer-id required for import")
            result = import_corrections(db, args.csv, args.reviewer_id)
        print(json.dumps(result, indent=2))
    engine.dispose()


if __name__ == "__main__":
    main()
