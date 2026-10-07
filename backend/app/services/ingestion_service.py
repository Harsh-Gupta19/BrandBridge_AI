"""Own the atomic import transaction and serialize local import writers."""

import copy
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.models.ingestion_batch import IngestionBatch
from app.repositories.ingestion_repository import IngestionRepository


def import_report(db: Session, report: dict) -> dict:
    """Commit a validated batch atomically, or return its prior audit on replay.

    Pass a session without an active transaction. Any exception rolls back all
    changes. A PostgreSQL advisory lock serializes cooperating import writers.
    The returned database_written flag describes this invocation, not history.
    """
    if report["errors"]:
        raise ValueError("Validation errors exist; nothing imported. Inspect dry-run report.")
    uploader = str(report.get("uploaded_by") or "").strip()
    if not uploader or len(uploader) > 120:
        raise ValueError("Supply an uploader name of 1–120 characters using --uploaded-by.")
    result = copy.deepcopy(report)
    result["uploaded_by"] = uploader
    with db.begin():
        db.execute(sa.text("SELECT pg_advisory_xact_lock(736248091)"))
        repo = IngestionRepository(db)
        previous = repo.previous(result)
        if previous:
            return {
                **previous.report,
                "mode": "import",
                "database_written": False,
                "already_imported": True,
                "requested_by": uploader,
                "batch_id": str(previous.id),
                "actions_this_run": {"records_written": 0},
            }
        result["actions_this_run"] = repo.import_creators(result)
        result.update(
            mode="import", database_written=True, already_imported=False, batch_id=str(uuid4())
        )
        from app.ingestion.reporting import compact_report

        db.add(
            IngestionBatch(
                id=UUID(result["batch_id"]),
                source_sha256=result["source_sha256"],
                source_name=result["source_name"],
                provenance=result["provenance"],
                report=compact_report(result),
            )
        )
    return result
