from typing import Literal

from pydantic import BaseModel

DatabaseStatus = Literal["ok", "down"]


class HealthResponse(BaseModel):
    # The API itself is up whenever it answers; the database fields say what it can reach.
    status: Literal["ok"]
    service: str
    work_db: DatabaseStatus
    freeze_db: DatabaseStatus
