"""Saved Ask conversations (B4, RAG_CONVERSATIONS_ENABLED; docs/rag/README.md).

- A thread is the rows of ``rag_messages`` that share a ``conversation_id``. It belongs to one
  user and one role: another user's id, or the same user's thread under the other role, is
  "not found" (no existence leak).
- A follow-up is answered from the thread's last two questions: a short question (up to
  ``FOLLOW_UP_MAX_WORDS`` words) is searched and answered together with them, by plain text
  (``follow_up_question``), with no extra model call. The text is built before the answer
  service runs, so the answer cache, whose key already holds the question text, the scope and
  every retrieved chunk, can never hand a follow-up (or a standalone question) another's answer,
  nor an answer across users or threads (the scope is the user's own).
- What is stored is exactly what the user saw: the answer, the citations with ``source_kind`` and
  the B2 label (``disclaimer``). A stored thread is never re-labelled or re-generated.
- Services own the commit; the repository never commits.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.models.enums import UserRole
from app.models.user import User
from app.repositories.rag_conversation_repo import RagConversationRepository
from app.schemas.knowledge import KnowledgeAnswerOut, KnowledgeAskIn, KnowledgeCitationOut
from app.schemas.knowledge_conversations import (
    ConversationHistoryOut,
    ConversationMessageOut,
    ConversationOut,
    ConversationsPage,
)

FOLLOW_UP_MAX_WORDS = 8  # a longer question stands on its own
FOLLOW_UP_QUESTIONS = 2  # how many earlier questions of the thread a follow-up carries
QUESTION_MAX_CHARS = 500  # KnowledgeAskIn.question


class ConversationNotFound(Exception):
    pass


@dataclass
class Thread:
    conversation_id: UUID
    previous_questions: list[str] = field(default_factory=list)
    campaign_id: UUID | None = None
    product_id: UUID | None = None


def follow_up_question(question: str, previous: list[str]) -> str:
    """The text the answer service gets: the question alone when it is long enough to stand
    alone (or the thread is new), otherwise the thread's last questions followed by it. Cut from
    the oldest question so the result fits the question limit."""
    if not previous or len(question.split()) > FOLLOW_UP_MAX_WORDS:
        return question
    earlier = list(previous[-FOLLOW_UP_QUESTIONS:])
    while earlier and len(" ".join([*earlier, question])) > QUESTION_MAX_CHARS:
        earlier.pop(0)
    return " ".join([*earlier, question])


class KnowledgeConversationsService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._repo = RagConversationRepository(db)

    # ---- inside POST /knowledge/ask ---------------------------------------------------

    def open(self, user: User, role: UserRole, conversation_id: UUID | None) -> Thread:
        """A new thread, or the caller's own existing one (``ConversationNotFound`` otherwise)."""
        if conversation_id is None:
            return Thread(conversation_id=uuid4())
        rows = self._repo.last_messages(user.id, role.value, conversation_id, FOLLOW_UP_QUESTIONS)
        if not rows:
            raise ConversationNotFound(str(conversation_id))
        last = rows[-1]
        return Thread(conversation_id=conversation_id,
                      previous_questions=[r.question for r in rows],
                      campaign_id=last.campaign_id, product_id=last.product_id)

    def save(self, user: User, role: UserRole, thread: Thread, body: KnowledgeAskIn,
             answer: KnowledgeAnswerOut) -> UUID:
        """Store the question (as typed) and the answer (as shown); returns the thread id."""
        self._repo.add(
            conversation_id=thread.conversation_id, user_id=user.id, role=role.value,
            campaign_id=body.campaign_id, product_id=body.product_id, question=body.question,
            answer=answer.answer, status=answer.status,
            citations=[c.model_dump(mode="json") for c in answer.citations],
            disclaimer=answer.disclaimer)
        self._db.commit()
        return thread.conversation_id

    # ---- the thread endpoints ---------------------------------------------------------

    def list(self, user: User, role: UserRole, limit: int, offset: int) -> ConversationsPage:
        rows, total = self._repo.threads(user.id, role.value, limit, offset)
        return ConversationsPage(
            items=[ConversationOut(
                conversation_id=r.conversation_id, title=r.title, campaign_id=r.campaign_id,
                message_count=r.message_count, created_at=r.created_at, updated_at=r.updated_at)
                for r in rows],
            total=total, limit=limit, offset=offset)

    def history(self, user: User, role: UserRole, conversation_id: UUID) -> ConversationHistoryOut:
        rows = self._repo.history(user.id, role.value, conversation_id)
        if not rows:
            raise ConversationNotFound(str(conversation_id))
        return ConversationHistoryOut(
            conversation_id=conversation_id, title=rows[0].question,
            messages=[ConversationMessageOut(
                id=r.id, question=r.question, answer=r.answer, status=r.status,
                campaign_id=r.campaign_id, product_id=r.product_id,
                citations=[KnowledgeCitationOut(**c) for c in r.citations],
                disclaimer=r.disclaimer, created_at=r.created_at) for r in rows])

    def delete(self, user: User, role: UserRole, conversation_id: UUID) -> None:
        if self._repo.delete_thread(user.id, role.value, conversation_id) == 0:
            raise ConversationNotFound(str(conversation_id))
        self._db.commit()
