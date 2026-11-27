"""Wall routes (Build Manual Part 5; wireframes 10 and 11).

GET    /api/v1/wall?kind=&topic=&following=&cursor=&limit=   the feed, newest first
POST   /api/v1/wall/posts                                      post as the active profile
GET    /api/v1/wall/posts/{id}                                 the thread
PATCH  /api/v1/wall/posts/{id}                                 edit / publish my draft; close my open call
DELETE /api/v1/wall/posts/{id}                                 author soft-deletes (REMOVED)
POST   /api/v1/wall/posts/{id}/comments
PUT    /api/v1/wall/posts/{id}/reaction  · DELETE               idempotent
PUT    /api/v1/wall/follows/{profile_id} · DELETE               idempotent
POST   /api/v1/wall/posts/{id}/to-proposal                     the bridge to a proposal

``X-Active-Role`` (BRAND | CREATOR) says which profile a dual-role account acts as; the server
resolves the profile. Route handlers call one service method.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status

from app.api.deps import CurrentUser, DbSession
from app.api.v1.endpoints.proposals import translate as translate_proposal
from app.schemas.proposal import ProposalDetailOut
from app.schemas.wall import (
    ActivityOut,
    CommentCreate,
    FeedOut,
    FollowIn,
    FollowOut,
    PostCreate,
    PostOut,
    PostUpdate,
    ResponsesOut,
    SidebarOut,
    ThreadOut,
    ToProposalIn,
)
from app.services.invitation import InvitationConflict, InvitationNotFound
from app.services.proposal import ProposalError
from app.services.wall import WallConflictError, WallError, WallForbiddenError, WallService

router = APIRouter(tags=["wall"])

ActiveRole = Annotated[str | None, Header(alias="X-Active-Role")]


def get_service(db: DbSession) -> WallService:
    return WallService(db)


ServiceDep = Annotated[WallService, Depends(get_service)]


def translate(error: Exception) -> HTTPException:
    if isinstance(error, WallForbiddenError):
        return HTTPException(status.HTTP_403_FORBIDDEN, str(error))
    if isinstance(error, WallConflictError):
        return HTTPException(status.HTTP_409_CONFLICT, str(error))
    if isinstance(error, WallError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    if isinstance(error, ProposalError):
        return translate_proposal(error)
    if isinstance(error, InvitationNotFound):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    if isinstance(error, InvitationConflict):
        return HTTPException(status.HTTP_409_CONFLICT, str(error))
    raise error


@router.get("/wall", response_model=FeedOut, summary="The feed")
def feed(
    user: CurrentUser,
    service: ServiceDep,
    active_role: ActiveRole = None,
    kind: Annotated[str | None, Query(max_length=16)] = None,
    topic: Annotated[str | None, Query(max_length=40)] = None,
    following: bool = False,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> FeedOut:
    try:
        return service.feed(
            user,
            active_role,
            kind=kind,
            topic=topic,
            following=following,
            cursor=cursor,
            limit=limit,
        )
    except Exception as error:
        raise translate(error) from error


@router.post(
    "/wall/posts",
    response_model=PostOut,
    status_code=status.HTTP_201_CREATED,
    summary="Post as the active profile",
)
def create_post(
    body: PostCreate, user: CurrentUser, service: ServiceDep, active_role: ActiveRole = None
) -> PostOut:
    try:
        return service.post(user, active_role, body)
    except Exception as error:
        raise translate(error) from error


@router.get("/wall/posts/{post_id}", response_model=ThreadOut, summary="The thread")
def read_thread(post_id: UUID, user: CurrentUser, service: ServiceDep) -> ThreadOut:
    try:
        return service.thread(user, post_id)
    except Exception as error:
        raise translate(error) from error


@router.patch(
    "/wall/posts/{post_id}",
    response_model=PostOut,
    summary="Edit or publish my draft; close or reopen my open call",
)
def update_post(post_id: UUID, body: PostUpdate, user: CurrentUser, service: ServiceDep) -> PostOut:
    try:
        return service.update(user, post_id, body)
    except Exception as error:
        raise translate(error) from error


@router.delete(
    "/wall/posts/{post_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove my post"
)
def delete_post(post_id: UUID, user: CurrentUser, service: ServiceDep) -> Response:
    try:
        service.delete(user, post_id)
    except Exception as error:
        raise translate(error) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/wall/posts/{post_id}/comments", response_model=ThreadOut, summary="Reply")
def add_comment(
    post_id: UUID,
    body: CommentCreate,
    user: CurrentUser,
    service: ServiceDep,
    active_role: ActiveRole = None,
) -> ThreadOut:
    try:
        return service.comment(user, active_role, post_id, body)
    except Exception as error:
        raise translate(error) from error


@router.put("/wall/posts/{post_id}/reaction", response_model=PostOut, summary="React")
def react(post_id: UUID, user: CurrentUser, service: ServiceDep) -> PostOut:
    try:
        return service.react(user, post_id)
    except Exception as error:
        raise translate(error) from error


@router.delete("/wall/posts/{post_id}/reaction", response_model=PostOut, summary="Unreact")
def unreact(post_id: UUID, user: CurrentUser, service: ServiceDep) -> PostOut:
    try:
        return service.unreact(user, post_id)
    except Exception as error:
        raise translate(error) from error


@router.put("/wall/follows/{profile_id}", response_model=FollowOut, summary="Follow")
def follow(profile_id: UUID, body: FollowIn, user: CurrentUser, service: ServiceDep) -> FollowOut:
    try:
        return service.follow(user, profile_id, body.kind)
    except Exception as error:
        raise translate(error) from error


@router.delete("/wall/follows/{profile_id}", response_model=FollowOut, summary="Unfollow")
def unfollow(profile_id: UUID, user: CurrentUser, service: ServiceDep) -> FollowOut:
    return service.unfollow(user, profile_id)


@router.post(
    "/wall/posts/{post_id}/to-proposal",
    response_model=ProposalDetailOut,
    status_code=status.HTTP_201_CREATED,
    summary="Turn a thread into an ordinary proposal",
)
def to_proposal(
    post_id: UUID,
    body: ToProposalIn,
    user: CurrentUser,
    service: ServiceDep,
    active_role: ActiveRole = None,
) -> ProposalDetailOut:
    try:
        return service.to_proposal(user, active_role, post_id, body)
    except Exception as error:
        raise translate(error) from error


@router.get("/wall/sidebar", response_model=SidebarOut, summary="Following, trending, suggestions")
def sidebar(user: CurrentUser, service: ServiceDep, active_role: ActiveRole = None) -> SidebarOut:
    return service.sidebar(user, active_role)


@router.get("/wall/me", response_model=ActivityOut, summary="My posts, comments and their numbers")
def my_activity(user: CurrentUser, service: ServiceDep) -> ActivityOut:
    return service.activity(user)


@router.get(
    "/wall/posts/{post_id}/responses",
    response_model=ResponsesOut,
    summary="Creators who applied via or commented on my open call (author only)",
)
def responses(post_id: UUID, user: CurrentUser, service: ServiceDep) -> ResponsesOut:
    try:
        return service.responses(user, post_id)
    except Exception as error:
        raise translate(error) from error
