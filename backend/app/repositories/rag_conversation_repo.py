"""SQL for saved Ask conversations (B4, table rag_messages).

A thread is every row with one ``conversation_id``; it has no table of its own. Every query is
filtered by ``user_id`` (and, for reads and deletes, by the active role), so a user can only
ever see or remove their own threads. Portable SQL (no Postgres-only functions) so the unit
tests run on SQLite. Layer rule: repositories own SQL; they do not commit.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.rag_message import RagMessage


@dataclass(frozen=True)
class ThreadRow:
    conversation_id: UUID
    title: str
    campaign_id: UUID | None  # the campaign the thread was started in
    message_count: int
    created_at: datetime
    updated_at: datetime


class RagConversationRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def add(self, *, conversation_id: UUID, user_id: UUID, role: str, campaign_id: UUID | None,
            product_id: UUID | None, question: str, answer: str, status: str,
            citations: list[dict[str, Any]], disclaimer: str | None) -> RagMessage:
        row = RagMessage(
            id=uuid4(), conversation_id=conversation_id, user_id=user_id, role=role,
            campaign_id=campaign_id, product_id=product_id, question=question, answer=answer,
            status=status, citations=citations, disclaimer=disclaimer,
            created_at=datetime.now(UTC))
        self._db.add(row)
        self._db.flush()
        return row

    def last_messages(self, user_id: UUID, role: str, conversation_id: UUID,
                      n: int) -> list[RagMessage]:
        """The thread's last ``n`` rows, oldest first; empty when it isn't this user's (or role's)."""
        rows = self._db.execute(
            select(RagMessage)
            .where(RagMessage.user_id == user_id, RagMessage.role == role,
                   RagMessage.conversation_id == conversation_id)
            .order_by(RagMessage.created_at.desc(), RagMessage.id).limit(n)).scalars().all()
        return list(reversed(rows))

    def history(self, user_id: UUID, role: str, conversation_id: UUID) -> list[RagMessage]:
        return list(self._db.execute(
            select(RagMessage)
            .where(RagMessage.user_id == user_id, RagMessage.role == role,
                   RagMessage.conversation_id == conversation_id)
            .order_by(RagMessage.created_at, RagMessage.id)).scalars())

    def threads(self, user_id: UUID, role: str, limit: int, offset: int) -> tuple[list[ThreadRow], int]:
        """(page of threads, newest activity first; total number of threads)."""
        mine = (RagMessage.user_id == user_id, RagMessage.role == role)
        total = self._db.execute(
            select(func.count(func.distinct(RagMessage.conversation_id))).where(*mine)
        ).scalar_one()
        groups = self._db.execute(
            select(RagMessage.conversation_id, func.count(), func.min(RagMessage.created_at),
                   func.max(RagMessage.created_at))
            .where(*mine).group_by(RagMessage.conversation_id)
            .order_by(func.max(RagMessage.created_at).desc(), RagMessage.conversation_id)
            .limit(limit).offset(offset)).all()
        ids = [g[0] for g in groups]
        first: dict[UUID, tuple[str, UUID | None]] = {}
        if ids:
            for cid, question, campaign_id in self._db.execute(
                    select(RagMessage.conversation_id, RagMessage.question, RagMessage.campaign_id)
                    .where(*mine, RagMessage.conversation_id.in_(ids))
                    .order_by(RagMessage.created_at.desc(), RagMessage.id.desc())):
                first[cid] = (question, campaign_id)  # the last assignment is the first message
        return ([ThreadRow(conversation_id=g[0], title=first[g[0]][0], campaign_id=first[g[0]][1],
                           message_count=g[1],
                           created_at=g[2], updated_at=g[3]) for g in groups], total)

    def delete_thread(self, user_id: UUID, role: str, conversation_id: UUID) -> int:
        return self._db.execute(
            delete(RagMessage).where(
                RagMessage.user_id == user_id, RagMessage.role == role,
                RagMessage.conversation_id == conversation_id)).rowcount
