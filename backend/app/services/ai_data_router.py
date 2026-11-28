"""DataRouter: classifies the subjects of a chain call from the data (through the repository) and
applies the routing rule in app/ai/routing.py (``decide``). Read-only; never commits.

Each subject becomes one kind (see app/repositories/ai_routing_repo.py for the marks):
gold -> GOLD; seeded brand / campaign or synthetic creator -> SYNTHETIC; anything else, or a
record that is not found -> REAL. Text a user typed or uploaded in the call adds one REAL.
"""

from __future__ import annotations

from typing import Any

from app.ai.routing import DataKind, Route, Subjects, decide
from app.core.config import Settings
from app.repositories.ai_routing_repo import AIRoutingRepository, Mark


def _kind(mark: Mark | None) -> DataKind:
    if mark is None:
        return DataKind.REAL
    if mark.gold:
        return DataKind.GOLD
    return DataKind.SYNTHETIC if mark.synthetic else DataKind.REAL


class DataRouter:
    def __init__(self, db: Any, *, config: Settings | None = None) -> None:
        self._repo = AIRoutingRepository(db)
        self._config = config

    def kinds(self, subjects: Subjects) -> list[DataKind]:
        marks = self._repo.marks(subjects)
        out = [_kind(marks.creators.get(c)) for c in subjects.creator_ids]
        out += [_kind(marks.brands.get(b)) for b in subjects.brand_ids]
        out += [_kind(marks.campaigns.get(c)) for c in subjects.campaign_ids]
        if subjects.user_text:
            out.append(DataKind.REAL)
        return out

    def route(self, subjects: Subjects) -> Route:
        return decide(self.kinds(subjects), self._config)
