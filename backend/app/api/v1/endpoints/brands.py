"""Brand profile endpoints (brand setup D01 -> D04, brand home D05).

GET  /api/v1/brands/me                          the signed-in brand's profile (404 until started)
POST /api/v1/brands                             first save; uses the registration profile
PUT  /api/v1/brands/{brand_id}                  every later "Save and continue" / autosave
GET  /api/v1/brands/me/setup/found              D02 "What we found"
GET  /api/v1/brands/me/dashboard                D05 numbers
POST /api/v1/brands/{brand_id}/social-accounts  add an account by handle (no sign-in)
POST /api/v1/brands/{brand_id}/documents        upload the creator-guidelines PDF

All routes need the BRAND role, and a brand can only read or write its own profile.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Response,
    UploadFile,
    status,
)

from app.api.deps import DbSession, require_role
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.brand import (
    AddByHandleRequest,
    BrandDashboardOut,
    BrandDocumentOut,
    BrandFoundOut,
    BrandProfileOut,
    BrandProfileWrite,
)
from app.services import search_refresh
from app.services.brand import (
    MAX_DOCUMENT_BYTES,
    BrandForbiddenError,
    BrandIncompleteError,
    BrandNameTakenError,
    BrandNotFoundError,
    BrandService,
    DocumentNotFoundError,
    DocumentRejectedError,
    HandleLookupError,
    ProductNameTakenError,
    ProductNotFoundError,
)
from app.services.social_connection import ConnectionNotFoundError, ConnectionRejectedError

# Documented error responses (Swagger), each with the {"detail": "..."} body.
_FORBIDDEN = {403: {"description": "Not a brand account, or not this brand's profile"}}
_NOT_FOUND = {404: {"description": "Brand profile (or connection / product) not found"}}
_CONFLICT = {
    409: {
        "description": "Refused: name or product name taken, connection or account refused, "
        "document refused, or handle not found. `detail` says why in plain words."
    }
}

router = APIRouter(
    prefix="/brands",
    tags=["brands"],
    responses={403: {"description": "Not a brand account"}},
)

Brand = Annotated[User, Depends(require_role(UserRole.BRAND))]


def get_brand_service(db: DbSession) -> BrandService:
    return BrandService(db)


BrandServiceDep = Annotated[BrandService, Depends(get_brand_service)]


def _translate(error: Exception) -> HTTPException:
    if isinstance(error, BrandNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, "Brand profile not found.")
    if isinstance(error, BrandForbiddenError):
        return HTTPException(status.HTTP_403_FORBIDDEN, "This is not your brand profile.")
    if isinstance(error, BrandNameTakenError):
        return HTTPException(
            status.HTTP_409_CONFLICT,
            "Another brand on BrandBridge already uses this name. "
            "If it's yours, contact support to claim it.",
        )
    if isinstance(error, ProductNameTakenError):
        return HTTPException(status.HTTP_409_CONFLICT, "You already have a product with this name.")
    if isinstance(error, ProductNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, "That product was not found.")
    if isinstance(error, BrandIncompleteError):
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Your brand profile needs to be at least 60% complete to publish.",
        )
    if isinstance(error, DocumentNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, "That document was not found.")
    if isinstance(error, ConnectionNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, "That connection was not found.")
    if isinstance(error, (ConnectionRejectedError, DocumentRejectedError, HandleLookupError)):
        return HTTPException(status.HTTP_409_CONFLICT, str(error))
    raise error


@router.get(
    "/me",
    response_model=BrandProfileOut,
    summary="The signed-in brand's profile",
    responses=_NOT_FOUND,
)
def read_my_profile(user: Brand, service: BrandServiceDep) -> BrandProfileOut:
    profile = service.get_mine(user)
    if profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Brand profile not found.")
    return profile


@router.get(
    "/me/documents",
    response_model=list[BrandDocumentOut],
    summary="The brand's documents with ingest status (no file download yet)",
    responses=_NOT_FOUND,
)
def list_my_documents(user: Brand, service: BrandServiceDep) -> list[BrandDocumentOut]:
    try:
        return service.list_my_documents(user)
    except Exception as error:
        raise _translate(error) from error


@router.get(
    "/me/documents/{document_id}",
    response_model=BrandDocumentOut,
    summary="One document's ingest status (poll while PENDING / PROCESSING)",
    responses=_NOT_FOUND,
)
def read_my_document(user: Brand, service: BrandServiceDep, document_id: UUID) -> BrandDocumentOut:
    try:
        return service.get_my_document(user, document_id)
    except Exception as error:
        raise _translate(error) from error


@router.get(
    "/me/setup/found",
    response_model=BrandFoundOut,
    summary="What the connected accounts filled in (D02)",
    responses=_NOT_FOUND,
)
def read_found(user: Brand, service: BrandServiceDep) -> BrandFoundOut:
    try:
        return service.found(user)
    except Exception as error:
        raise _translate(error) from error


@router.get(
    "/me/dashboard",
    response_model=BrandDashboardOut,
    summary="Brand home numbers (D05)",
    responses=_NOT_FOUND,
)
def read_dashboard(user: Brand, service: BrandServiceDep) -> BrandDashboardOut:
    try:
        return service.dashboard(user)
    except Exception as error:
        raise _translate(error) from error


@router.post(
    "",
    response_model=BrandProfileOut,
    status_code=status.HTTP_201_CREATED,
    summary="First save of the brand profile",
    responses=_CONFLICT,
)
def create_profile(
    body: BrandProfileWrite, user: Brand, service: BrandServiceDep, response: Response
) -> BrandProfileOut:
    try:
        profile, created = service.create(user, body)
    except Exception as error:
        raise _translate(error) from error
    if not created:
        response.status_code = status.HTTP_200_OK
    return profile


@router.put(
    "/{brand_id}",
    response_model=BrandProfileOut,
    summary="Save one setup step of the brand profile",
    responses=_FORBIDDEN | _NOT_FOUND | _CONFLICT,
)
def update_profile(
    brand_id: UUID,
    body: BrandProfileWrite,
    user: Brand,
    service: BrandServiceDep,
    background_tasks: BackgroundTasks,
    db: DbSession,
) -> BrandProfileOut:
    try:
        out = service.update(user, brand_id, body)
    except Exception as error:
        raise _translate(error) from error
    # Products and the description feed the brand's and its campaigns' search vectors.
    background_tasks.add_task(search_refresh.refresh_brand, db.get_bind(), brand_id)
    return out


@router.post(
    "/{brand_id}/social-accounts",
    response_model=BrandProfileOut,
    summary="Add a social account by handle, without signing in (D01)",
    responses=_FORBIDDEN | _NOT_FOUND | _CONFLICT,
)
def add_by_handle(
    brand_id: UUID, body: AddByHandleRequest, user: Brand, service: BrandServiceDep
) -> BrandProfileOut:
    try:
        return service.add_by_handle(user, brand_id, body)
    except Exception as error:
        raise _translate(error) from error


@router.post(
    "/{brand_id}/documents",
    response_model=BrandDocumentOut,
    status_code=status.HTTP_201_CREATED,
    summary="Upload the creator-guidelines PDF (D04)",
    responses=_FORBIDDEN | _NOT_FOUND | _CONFLICT,
)
async def upload_document(
    brand_id: UUID,
    file: UploadFile,
    user: Brand,
    service: BrandServiceDep,
    background_tasks: BackgroundTasks,
) -> BrandDocumentOut:
    # Read one byte past the limit, so an oversized file is refused without reading it all.
    data = await file.read(MAX_DOCUMENT_BYTES + 1)
    try:
        return service.upload_document(
            user,
            brand_id,
            filename=file.filename or "guidelines.pdf",
            content_type=file.content_type,
            data=data,
            background=background_tasks,
        )
    except Exception as error:
        raise _translate(error) from error
