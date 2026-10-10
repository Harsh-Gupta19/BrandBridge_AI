from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class BlueskyConnectRequest(BaseModel):
    handle: str = Field(min_length=1, max_length=253)
    creator_id: UUID


class BlueskyImportResponse(BaseModel):
    social_account_id: UUID
    snapshot_id: UUID
    content_items_upserted: int
    sync_log_id: UUID


class BlueskyConnectResponse(BaseModel):
    provider: Literal["bluesky"] = "bluesky"
    handle: str | None = None
    did: str | None = None
    profile_url: str | None = None
    authentication_required: bool = False
    data_provenance: Literal["PUBLIC_OBSERVABLE"] = "PUBLIC_OBSERVABLE"
    saved_json: str | None = None
    profile: dict[str, Any]
    derived_creator_metrics: dict[str, Any] | None = None
    note: str
    database_import: BlueskyImportResponse
