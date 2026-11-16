from fastapi import APIRouter

from app.api.v1.endpoints import (
    ai,
    auth,
    brands,
    campaigns,
    collaborations,
    creators,
    documents,
    health,
    integrations,
    ml_probes,
    notifications,
    proposals,
    recommendations,
    search,
    wall,
)
from app.integrations.social_oauth.router import router as social_oauth_router

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(creators.router)
api_router.include_router(brands.router)
api_router.include_router(campaigns.router)
api_router.include_router(documents.router)
api_router.include_router(ai.router)
api_router.include_router(proposals.router)
api_router.include_router(collaborations.router)
api_router.include_router(wall.router)
api_router.include_router(notifications.router)
api_router.include_router(search.router)
api_router.include_router(recommendations.router)
api_router.include_router(integrations.router)
api_router.include_router(ml_probes.router)
api_router.include_router(social_oauth_router, prefix="/integrations", tags=["social-oauth"])
