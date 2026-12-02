from typing import Literal

from pydantic import BaseModel

DatabaseStatus = Literal["ok", "down"]


class HealthResponse(BaseModel):
    # The API itself is up whenever it answers; the database fields say what it can reach.
    status: Literal["ok"]
    service: str
    work_db: DatabaseStatus
    freeze_db: DatabaseStatus
    # The pinned E5 search model (SEARCH_MODEL_PATH): "down" means search, Opportunities and the
    # save-time vector refresh cannot encode, so new entries get no search vector.
    search_encoder: DatabaseStatus
