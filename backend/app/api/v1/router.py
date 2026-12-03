from fastapi import APIRouter

from app.api.v1.endpoints import (
    ai,
    ai_workflow,
    auth,
    brands,
    campaigns,
    collaborations,
    creators,
    health,
    integrations,
    knowledge,
    matching,
    notifications,
    project_assistant,
    proposals,
    recommendations,
    search,
    taxonomy,
    wall,
)
from app.integrations.social_oauth.router import router as social_oauth_router

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(creators.router)
api_router.include_router(brands.router)
api_router.include_router(campaigns.router)
api_router.include_router(proposals.router)
api_router.include_router(collaborations.router)
api_router.include_router(recommendations.router)
api_router.include_router(search.router)
api_router.include_router(matching.router)
api_router.include_router(knowledge.router)
api_router.include_router(ai.router)
api_router.include_router(ai_workflow.router)
api_router.include_router(taxonomy.router)
api_router.include_router(integrations.router)
api_router.include_router(wall.router)
api_router.include_router(notifications.router)
api_router.include_router(project_assistant.router)
api_router.include_router(social_oauth_router, prefix="/integrations", tags=["social-oauth"])
