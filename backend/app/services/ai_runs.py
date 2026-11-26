"""One AI call as logged in ai_execution_logs (``GET /ai/runs/{id}``, Build Manual §6): status,
latency, prompt version, fallback flag, tokens, cost estimate. Only the user who made the call
can read it (anyone else: ``AIRunNotFound``, 404). The row holds no prompt, input or answer text.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.models.user import User
from app.repositories.ai_log_repo import AILogRepository
from app.schemas.ai import AIRunOut


class AIRunNotFound(Exception):
    pass


class AIRunService:
    def __init__(self, db: Session, *, logs: AILogRepository | None = None) -> None:
        self._logs = logs or AILogRepository(db)

    def get(self, run_id: UUID, actor: User) -> AIRunOut:
        row = self._logs.get(run_id)
        if row is None or row.actor_user_id != actor.id:
            raise AIRunNotFound("Run not found.")
        details = row.details or {}
        return AIRunOut(
            id=row.id, workflow_type=row.workflow_type, status=row.status,
            fallback=details.get("fallback", "none") != "none",
            error_category=row.error_category, prompt_version=row.prompt_version,
            model=row.model, latency_ms=row.latency_ms, input_tokens=row.input_tokens,
            output_tokens=row.output_tokens,
            estimated_cost=float(row.estimated_cost) if row.estimated_cost is not None else None,
            cache_hit=row.cache_hit, violations=list(details.get("violations", [])),
            correlation_id=row.correlation_id, created_at=row.created_at)
