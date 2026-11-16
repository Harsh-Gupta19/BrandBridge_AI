"""Repository for ai_execution_logs. Layer rule: SQL only, never commits."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ai_execution_log import AIExecutionLog


class AILogRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def add(self, row: AIExecutionLog) -> AIExecutionLog:
        self._db.add(row)
        self._db.flush()
        return row

    def for_subject(self, subject_type: str, subject_id: UUID) -> list[AIExecutionLog]:
        stmt = (
            select(AIExecutionLog)
            .where(
                AIExecutionLog.subject_type == subject_type,
                AIExecutionLog.subject_id == subject_id,
            )
            .order_by(AIExecutionLog.created_at.desc())
        )
        return list(self._db.execute(stmt).scalars())

    def counts(self, workflow_types: Sequence[str] | None = None) -> dict[tuple[str, str], int]:
        """(workflow_type, status) -> rows; the factual-consistency numbers for the report."""
        stmt = select(AIExecutionLog.workflow_type, AIExecutionLog.status, func.count()).group_by(
            AIExecutionLog.workflow_type, AIExecutionLog.status
        )
        if workflow_types:
            stmt = stmt.where(AIExecutionLog.workflow_type.in_(list(workflow_types)))
        return {(w, s): int(n) for w, s, n in self._db.execute(stmt)}
