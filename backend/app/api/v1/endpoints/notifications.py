"""Notification routes (A06).

GET /api/v1/notifications   the derived inbox for the active role, newest first

Read-only: there is no notifications table, so items are assembled from proposals,
collaborations, the Wall and the opportunity feed on each request. ``X-Active-Role``
(BRAND | CREATOR) picks the side of a dual-role account. Read / unread lives in the browser.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header

from app.api.deps import CurrentUser, DbSession
from app.schemas.notification import NotificationsOut
from app.services.notifications import NotificationService

router = APIRouter(tags=["notifications"])

ActiveRole = Annotated[str | None, Header(alias="X-Active-Role")]


def get_service(db: DbSession) -> NotificationService:
    return NotificationService(db)


ServiceDep = Annotated[NotificationService, Depends(get_service)]


@router.get("/notifications", response_model=NotificationsOut, summary="My notifications")
def read_notifications(
    user: CurrentUser, service: ServiceDep, active_role: ActiveRole = None
) -> NotificationsOut:
    return service.inbox(user, active_role)
