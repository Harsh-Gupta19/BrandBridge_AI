from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.endpoints.social_connect import router as social_connect_router

router = APIRouter()
router.include_router(social_connect_router)
