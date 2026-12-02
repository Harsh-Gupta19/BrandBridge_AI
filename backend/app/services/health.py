from app.ai.embeddings.search_encoder import pinned_snapshot_available
from app.core.config import settings
from app.database import work_session
from app.schemas.health import HealthResponse


def _status(reachable: bool) -> str:
    return "ok" if reachable else "down"


def search_encoder_available() -> bool:
    """The pinned search model is on disk (a file check; the weights are not loaded)."""
    return pinned_snapshot_available(settings.search_model_path)


def get_health_status() -> HealthResponse:
    """Always "ok" while the API answers (HTTP 200); work_db / freeze_db report reachability.

    Both are the local model-development databases; "down" also covers "not configured".
    """
    return HealthResponse(
        status="ok",
        service="brandbridge-api",
        work_db=_status(work_session.ping_work_db()),
        freeze_db=_status(work_session.ping_freeze_db()),
        search_encoder=_status(search_encoder_available()),
    )
