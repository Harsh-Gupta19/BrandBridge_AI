from app.database import work_session
from app.schemas.health import HealthResponse


def _status(reachable: bool) -> str:
    return "ok" if reachable else "down"


def get_health_status() -> HealthResponse:
    """Always "ok" while the API answers (HTTP 200); work_db / freeze_db report reachability.

    Both are the local model-development databases; "down" also covers "not configured".
    """
    return HealthResponse(
        status="ok",
        service="brandbridge-api",
        work_db=_status(work_session.ping_work_db()),
        freeze_db=_status(work_session.ping_freeze_db()),
    )
