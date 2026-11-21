"""Read-only local shadow completeness, revision, scope and embedding verification."""

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

import sqlalchemy as sa
from app.core.output01_inputs import source_input_hash
from app.core.output01_shadow_config import DEV_ROOT, dev_url
from app.models.creator_content_item import CreatorContentItem as Item
from app.models.content_analysis import CreatorContentSnapshot
from app.models.output01_storage import (
    ContentItemHumanLabel,
    ContentModelVersion,
)
from app.models.output01_storage import (
    ContentItemPrediction as Prediction,
)
from app.models.research import ContentItemEmbedding as Embedding
from app.models.research import ContentItemReviewQueue as Queue
from app.repositories.research_repo import ResearchRepository
from app.models.social_account import SocialAccount
from app.services.output01_shadow import load_policy
from sqlalchemy.orm import Session


def verify(url, version, allow_incomplete=False):
    policy = load_policy()
    engine = sa.create_engine(dev_url(url), hide_parameters=True)
    config = json.loads(
        (ROOT / ".local/output_01/runtime/AC/bundle/bundle.json").read_text()
    )
    counts = Counter()
    status = Counter()
    errors = Counter()
    platforms = defaultdict(Counter)
    language = defaultdict(Counter)
    current_ids = set()
    current_items = set()
    issues = Counter()
    gate = Counter()
    with engine.connect() as connection:
        connection.exec_driver_sql(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
        )
        with Session(connection) as db:
            # Check identities/role metadata before reading any captions.
            metadata = list(
                db.execute(
                    sa.select(
                        Item.id,
                        Item.creator_id,
                        Item.metrics_json["output01_shadow_role"].astext,
                    )
                )
            )
            for item_id, creator_id, role in metadata:
                if (
                    str(creator_id) not in policy.creators - policy.excluded_creators
                    or str(item_id) in policy.posts
                    or (role or "pool") != "pool"
                ):
                    raise ValueError(
                        "Forbidden identity/role found in local DB; no captions fetched"
                    )
            counts["posts"] = len(metadata)
            model = db.scalar(
                sa.select(ContentModelVersion).where(ContentModelVersion.model_version == version)
            )
            if model is None or model.status != "candidate":
                raise ValueError("Expected inactive candidate model")
            research = ResearchRepository(db).available()
            counts["prediction_history"] = db.scalar(
                sa.select(sa.func.count())
                .select_from(Prediction)
                .where(Prediction.model_version_id == model.id)
            )
            counts["active_models"] = db.scalar(
                sa.select(sa.func.count())
                .select_from(ContentModelVersion)
                .where(ContentModelVersion.status == "active")
            )
            counts["creator_snapshots"] = db.scalar(
                sa.select(sa.func.count()).select_from(CreatorContentSnapshot)
            )
            counts["human_labels"] = db.scalar(
                sa.select(sa.func.count()).select_from(ContentItemHumanLabel)
            )
            columns = [Prediction, Item.caption, Item.metrics_json, SocialAccount.platform]
            if research:
                columns += [Embedding.id, sa.func.vector_norm(Embedding.embedding)]
            else:
                columns += [sa.null(), sa.null()]
            query = (
                sa.select(*columns)
                .join(Item, Item.id == Prediction.content_item_id)
                .join(SocialAccount, SocialAccount.id == Item.social_account_id)
                .where(Prediction.model_version_id == model.id)
            )
            if research:
                query = query.outerjoin(
                    Embedding,
                    sa.and_(
                        Embedding.content_item_id == Prediction.content_item_id,
                        Embedding.model_version_id == model.id,
                        Embedding.input_sha256 == Prediction.input_sha256,
                    ),
                )
            for p, caption, metrics, platform, embedding_id, norm in db.execute(
                query.execution_options(yield_per=512)
            ):
                if source_input_hash(caption, metrics) != p.input_hash:
                    counts["historical_revisions"] += 1
                    continue
                if p.content_item_id in current_items:
                    issues["duplicate_current_revision"] += 1
                current_items.add(p.content_item_id)
                current_ids.add(p.id)
                status[p.status] += 1
                platforms[platform.value][p.status] += 1
                supplied = (
                    (metrics or {}).get("language_group")
                    or (metrics or {}).get("caption_language")
                    or "unknown"
                )
                if not isinstance(supplied, str):
                    supplied = "unknown"
                language[supplied]["rows"] += 1
                if p.status == "completed":
                    language[supplied]["completed"] += 1
                    language[supplied]["truncated"] += p.truncated is True
                    counts["truncated"] += p.truncated is True
                    if research and (embedding_id is None or norm is None or abs(norm - 1) > 1e-4):
                        issues["missing_or_invalid_completed_embedding"] += 1
                    try:
                        cat = config["labels"]["category"].index(p.category_id)
                        sub = config["labels"]["subcategory"].index(p.subcategory_id)
                        if config["parents"]["subcategory"][sub] != cat:
                            issues["subcategory_parent"] += 1
                        if p.intent_id not in config["labels"]["intent"]:
                            issues["intent"] += 1
                        for tag in p.subject_tags:
                            j = config["labels"]["subject_tags"].index(tag["id"])
                            if config["parents"]["subject_tags"][j] not in (-1, cat):
                                issues["tag_parent"] += 1
                            if tag["id"] in model.unavailable_label_ids:
                                issues["suppressed_tag"] += 1
                        if len(p.editorial_formats) > 2 or any(
                            v["id"] not in config["labels"]["editorial_format"]
                            for v in p.editorial_formats
                        ):
                            issues["formats"] += 1
                    except ValueError:
                        issues["unknown_label"] += 1
                else:
                    if embedding_id is not None:
                        issues["unexpected_noncompleted_embedding"] += 1
                    if p.gate_reason:
                        gate[p.gate_reason] += 1
                    if p.error_code:
                        errors[p.error_code] += 1
            counts["current_predictions"] = len(current_items)
            counts["pending"] = counts["posts"] - len(current_items)
            counts["review_queue_history"] = (
                db.scalar(sa.select(sa.func.count()).select_from(Queue)) if research else 0
            )
            for prediction_id, queue_status in (
                db.execute(sa.select(Queue.prediction_id, Queue.status)) if research else []
            ):
                if prediction_id in current_ids:
                    counts["current_review_" + queue_status] += 1
                else:
                    counts["historical_review_queue"] += 1
            if counts["active_models"]:
                issues["unexpected_active_model"] += 1
        connection.rollback()
    engine.dispose()
    report = {
        "kind": "shadow completeness/integrity; NOT accuracy",
        "model_version": version,
        "status": "passed"
        if not issues and (allow_incomplete or counts["pending"] == 0)
        else "failed",
        "counts": dict(counts),
        "current_statuses": dict(status),
        "current_platform_statuses": {k: dict(v) for k, v in platforms.items()},
        "supplied_language_truncation": {k: dict(v) for k, v in language.items()},
        "gate_reasons": dict(gate),
        "error_codes": dict(errors),
        "integrity_issues": dict(issues),
        "test_captions_accessed": False,
        "source_read_only": True,
        "candidate_inactive": True,
        "allow_incomplete": allow_incomplete,
    }
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--database-url", required=True)
    p.add_argument("--model-version", required=True)
    p.add_argument("--allow-incomplete", action="store_true")
    args = p.parse_args()
    report = verify(args.database_url, args.model_version, args.allow_incomplete)
    output = DEV_ROOT / (
        "verification_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + ".json"
    )
    output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    print("Report: " + str(output))
    if report["status"] != "passed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
