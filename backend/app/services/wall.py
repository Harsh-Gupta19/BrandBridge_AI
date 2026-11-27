"""The Wall (Build Manual Part 5): community posts that can turn into a proposal.

Rules kept here:

- A post is made **as the active profile**: the ``X-Active-Role`` header picks the side, the
  server resolves ``author_profile_id`` itself; the body never carries an identity.
- Four kinds (IDEA, OPEN_CALL, RESULT, QUESTION), one filter. OPEN_CALL is the commercial
  one: it carries the linked campaign and the "+ Collab" affordance.
- The feed is a boring query (newest first, keyset cursor, optional kind / topic / followed
  profiles). No ranking model: nothing here imports ``ml`` or ``services.discovery``, and
  ``tests/unit/test_wall.py`` fails if they ever import the Wall.
- Counters move in the same transaction as the comment or reaction; reactions and follows are
  idempotent on their composite keys.
- The bridge: ``to_proposal`` creates an ordinary proposal through ``ProposalService`` and the
  F10 state machine takes over. The thread id goes into the message as context.
- Post text is untrusted content: stored and returned as text, never sent to a model here.
- A post can be saved as a DRAFT (only its author reads it) and published later; publishing
  stamps ``created_at`` so it enters the feed at the top. The author of an open call can close
  it (CLOSED): it stays readable, the campaign is untouched, the thread no longer bridges to a
  proposal.
- An open call is a brand's post and always links one of that brand's campaigns.
- Moderation (report / HIDDEN) needs a report count the schema does not have yet; it is left
  out rather than faked.

Services own the transaction: every public method commits.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.brand_profile import BrandProfile
from app.models.creator_profile import CreatorProfile
from app.models.enums import InitiatedBy
from app.models.user import User
from app.models.wall_comment import WallComment
from app.models.wall_post import WallPost
from app.repositories.brand_repo import BrandRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.match_repo import BRAND_TO_CREATOR, CREATOR_TO_BRAND, MatchRepository
from app.repositories.proposal_repo import ProposalRepository
from app.repositories.wall_repo import WallRepository
from app.schemas.proposal import InvitationIn, ProposalCreate, ProposalDetailOut
from app.schemas.wall import (
    POST_KINDS,
    ActivityOut,
    AuthorAboutOut,
    AuthorOut,
    CommentCreate,
    CommentOut,
    FeedOut,
    FollowOut,
    LinkedCampaignOut,
    MyCommentOut,
    OpenCallOut,
    PairMatchOut,
    PostCreate,
    PostOut,
    PostUpdate,
    ProfileCardOut,
    ResponseOut,
    ResponsesOut,
    SidebarOut,
    ThreadOut,
    TopicCountOut,
    ToProposalIn,
)
from app.services.invitation import InvitationService
from app.services.proposal import ProposalService

BRAND = InitiatedBy.BRAND.value
CREATOR = InitiatedBy.CREATOR.value
REMOVED = "REMOVED"
PUBLISHED = "PUBLISHED"
DRAFT = "DRAFT"
CLOSED = "CLOSED"
LIVE = (PUBLISHED, CLOSED)
OPEN_CALL = "OPEN_CALL"
FOLLOWERS = "FOLLOWERS"
EVERYONE_VISIBILITY = "MEMBERS"
STRONG_MATCH = 0.7


class WallError(Exception):
    pass


class WallForbiddenError(WallError):
    pass


class WallConflictError(WallError):
    pass


def _status(value: object) -> str:
    return str(getattr(value, "value", value))


def encode_cursor(created_at: datetime, post_id: UUID) -> str:
    raw = f"{created_at.isoformat()}|{post_id}".encode()
    return base64.urlsafe_b64encode(raw).decode()


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        created, post_id = base64.urlsafe_b64decode(cursor.encode()).decode().split("|", 1)
        return datetime.fromisoformat(created), UUID(post_id)
    except Exception as exc:  # noqa: BLE001 - any malformed cursor is the same user error
        raise WallError("That page cursor is not valid.") from exc


class WallService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._wall = WallRepository(db)
        self._brands = BrandRepository(db)
        self._creators = CreatorRepository(db)
        self._campaigns = CampaignRepository(db)
        self._matches = MatchRepository(db)
        self._proposals = ProposalRepository(db)
        self._me_creator_id: UUID | None = None

    # ---- who am I posting as -----------------------------------------------------------

    def actor(self, user: User, active_role: str | None) -> tuple[str, UUID, str] | None:
        """(role, profile_id, display name) for the side the user acts as, or None when the
        account has no profile yet. The header picks the side; the profile is resolved here."""
        brand = self._brands.get_by_user(user.id)
        creator = self._creators.get_by_user(user.id)
        wanted = (active_role or "").upper()
        if wanted == BRAND and brand is not None:
            return BRAND, brand.id, brand.brand_name
        if wanted == CREATOR and creator is not None:
            return CREATOR, creator.id, creator.display_name
        if brand is not None and (wanted != CREATOR or creator is None):
            return BRAND, brand.id, brand.brand_name
        if creator is not None:
            return CREATOR, creator.id, creator.display_name
        return None

    def _require_actor(self, user: User, active_role: str | None) -> tuple[str, UUID, str]:
        actor = self.actor(user, active_role)
        if actor is None:
            raise WallForbiddenError("Set up a brand or creator profile before posting.")
        return actor

    # ---- posts -----------------------------------------------------------------------

    def post(self, user: User, active_role: str | None, body: PostCreate) -> PostOut:
        role, profile_id, _name = self._require_actor(user, active_role)
        if body.kind not in POST_KINDS:
            raise WallError("Unknown post kind.")
        self._check_link(role, profile_id, body.linked_campaign_id)
        if not body.draft:
            self._check_publishable(role, body.kind, body.linked_campaign_id)
        topics = _clean_topics(body.topics)
        row = self._wall.add(
            WallPost(
                author_user_id=user.id,
                author_role=InitiatedBy(role),
                author_profile_id=profile_id,
                post_kind=body.kind,
                body=body.body.strip(),
                topics=topics,
                media_uri=body.media_uri,
                linked_campaign_id=body.linked_campaign_id,
                visibility=FOLLOWERS if body.audience == "FOLLOWERS" else EVERYONE_VISIBILITY,
                status=DRAFT if body.draft else PUBLISHED,
            )
        )
        self._db.commit()
        self._db.refresh(row)
        return self._post_out(row, user)

    def update(self, user: User, post_id: UUID, body: PostUpdate) -> PostOut:
        """Edit or publish my draft; close or reopen my published open call."""
        post = self._wall.get(post_id)
        if post is None or post.status == REMOVED:
            raise WallError("Post not found.")
        if post.author_user_id != user.id:
            raise WallForbiddenError("Only the author can change a post.")
        role = _status(post.author_role)
        if post.status == DRAFT:
            if body.kind is not None:
                post.post_kind = body.kind
            if body.body is not None:
                post.body = body.body.strip()
            if body.topics is not None:
                post.topics = _clean_topics(body.topics)
            if body.audience is not None:
                post.visibility = FOLLOWERS if body.audience == "FOLLOWERS" else EVERYONE_VISIBILITY
            if "linked_campaign_id" in body.model_fields_set:
                self._check_link(role, post.author_profile_id, body.linked_campaign_id)
                post.linked_campaign_id = body.linked_campaign_id
            if body.publish:
                self._check_publishable(role, post.post_kind, post.linked_campaign_id)
                post.status = PUBLISHED
                post.created_at = datetime.now(UTC)
            else:
                post.edited_at = datetime.now(UTC)
        elif body.closed is not None and post.post_kind == OPEN_CALL:
            post.status = CLOSED if body.closed else PUBLISHED
        else:
            raise WallConflictError("Only a draft can be edited after it is saved.")
        self._db.commit()
        self._db.refresh(post)
        return self._post_out(post, user)

    def _check_link(self, role: str, profile_id: UUID, campaign_id: UUID | None) -> None:
        if campaign_id is None:
            return
        campaign = self._campaigns.get(campaign_id)
        if campaign is None:
            raise WallError("Linked campaign not found.")
        if role == BRAND and campaign.brand_profile_id != profile_id:
            raise WallForbiddenError("You can only link your own campaign.")

    @staticmethod
    def _check_publishable(role: str, kind: str, campaign_id: UUID | None) -> None:
        if kind != OPEN_CALL:
            return
        if role != BRAND:
            raise WallForbiddenError("Open calls are posted by brands.")
        if campaign_id is None:
            raise WallConflictError("An open call needs one of your campaigns linked.")

    def feed(
        self,
        user: User,
        active_role: str | None,
        *,
        kind: str | None = None,
        topic: str | None = None,
        following: bool = False,
        cursor: str | None = None,
        limit: int = 20,
    ) -> FeedOut:
        if kind and kind not in POST_KINDS:
            raise WallError("Unknown post kind.")
        my_follows = [f.followed_profile_id for f in self._wall.follows_of(user.id)]
        followed = my_follows if following else None
        before = decode_cursor(cursor) if cursor else None
        rows = self._wall.feed(
            kind=kind,
            topic=topic,
            author_profile_ids=followed,
            before=before,
            limit=limit,
            viewer_user_id=user.id,
            viewer_follows=my_follows,
        )
        items = self._posts_out(rows, user)
        next_cursor = (
            encode_cursor(rows[-1].created_at, rows[-1].id) if len(rows) == limit else None
        )
        me = self.actor(user, active_role)
        return FeedOut(
            items=items,
            next_cursor=next_cursor,
            counts=self._wall.kind_counts(user.id, my_follows),
            me=AuthorOut(profile_id=me[1], role=me[0], name=me[2]) if me else None,
        )

    def thread(self, user: User, post_id: UUID) -> ThreadOut:
        post = self._visible_post(user, post_id)
        comments = [
            CommentOut(
                id=c.id,
                author=self._author(_status(c.author_role), c.author_user_id, by_user=True),
                body=c.body,
                created_at=c.created_at,
            )
            for c in self._wall.comments(post.id)
        ]
        campaign_id = post.linked_campaign_id
        me_creator = self._creators.get_by_user(user.id)
        my_proposal = None
        my_match = None
        if campaign_id is not None:
            proposals = self._proposals.list_for_campaign(campaign_id)
            creator_ids = {p.creator_profile_id for p in proposals}
            for c in comments:
                if c.author.role == CREATOR and c.author.profile_id in creator_ids:
                    c.applied = True
            if me_creator is not None:
                my_proposal = next(
                    (p for p in proposals if p.creator_profile_id == me_creator.id), None
                )
                score = self._pair_score(campaign_id, me_creator.id)
                if score is not None:
                    my_match = PairMatchOut(
                        campaign_id=campaign_id,
                        creator_id=me_creator.id,
                        reciprocal=_f(score.reciprocal_score),
                        brand_side=_f(score.brand_side_score),
                        creator_side=_f(score.creator_side_score),
                    )
        others = []
        for row in self._wall.open_calls(exclude=post.id):
            linked = self._linked(row.linked_campaign_id)
            if linked is None:
                continue
            mine = (
                self._pair_score(row.linked_campaign_id, me_creator.id)
                if me_creator is not None
                else None
            )
            others.append(
                OpenCallOut(
                    post_id=row.id,
                    campaign=linked,
                    my_match=_f(mine.reciprocal_score) if mine is not None else None,
                )
            )
        return ThreadOut(
            post=self._post_out(post, user),
            comments=comments,
            my_match=my_match,
            my_proposal_id=my_proposal.id if my_proposal else None,
            author_about=self._about(_status(post.author_role), post.author_profile_id),
            other_open_calls=others,
        )

    # ---- side panels (F01), responses (F04), my activity (F05) ----------------------------

    def sidebar(self, user: User, active_role: str | None) -> SidebarOut:
        follows = self._wall.follows_of(user.id)
        followed = {f.followed_profile_id for f in follows}
        following = [
            self._card(_status(f.followed_kind), f.followed_profile_id, True) for f in follows
        ]
        week = self._wall.published_since(datetime.now(UTC) - timedelta(days=7))
        counts: dict[str, int] = {}
        for post in week:
            for topic in post.topics or []:
                counts[topic.lower()] = counts.get(topic.lower(), 0) + 1
        trending = [
            TopicCountOut(topic=t, posts=n)
            for t, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
        ]
        mine = {self._brands.get_by_user(user.id), self._creators.get_by_user(user.id)}
        my_ids = {m.id for m in mine if m is not None}
        suggestions = [
            self._card(role, profile_id, False)
            for role, profile_id in self._wall.recent_authors(30)
            if profile_id not in followed and profile_id not in my_ids
        ][:3]
        return SidebarOut(
            following=[c for c in following if c.name],
            trending=trending,
            suggestions=[c for c in suggestions if c.name],
        )

    def responses(self, user: User, post_id: UUID) -> ResponsesOut:
        post = self._visible_post(user, post_id)
        if post.author_user_id != user.id:
            raise WallForbiddenError("Only the author sees who responded.")
        own = self._creators.get_by_user(user.id)
        self._me_creator_id = own.id if own is not None else None
        campaign_id = post.linked_campaign_id
        rows: dict[UUID, ResponseOut] = {}
        if campaign_id is not None:
            for proposal in self._proposals.list_for_campaign(campaign_id):
                if _status(proposal.initiated_by) != CREATOR:
                    continue
                rows[proposal.creator_profile_id] = self._response(
                    proposal.creator_profile_id, campaign_id, applied=True,
                    at=proposal.created_at, proposal_id=proposal.id,
                )  # fmt: skip
        for comment in self._wall.comments(post.id):
            if _status(comment.author_role) != CREATOR:
                continue
            creator = self._creators.get_by_user(comment.author_user_id)
            if creator is None:
                continue
            if creator.id in rows:
                rows[creator.id].commented = True
                continue
            rows[creator.id] = self._response(
                creator.id, campaign_id, applied=False, at=comment.created_at, proposal_id=None
            )
            rows[creator.id].commented = True
        items = sorted(rows.values(), key=lambda r: (-(r.match or 0), r.name))
        return ResponsesOut(
            post_id=post.id,
            campaign_id=campaign_id,
            applied=sum(1 for r in items if r.applied),
            strong=sum(1 for r in items if r.applied and (r.match or 0) >= STRONG_MATCH),
            commented_only=sum(1 for r in items if r.commented and not r.applied),
            items=items,
        )

    def activity(self, user: User) -> ActivityOut:
        mine = [p for p in self._wall.posts_by_user(user.id) if p.status != REMOVED]
        posts = [p for p in mine if p.status in LIVE]
        profiles = [self._brands.get_by_user(user.id), self._creators.get_by_user(user.id)]
        followers = sum(self._wall.follower_count(p.id) for p in profiles if p is not None)
        comments = []
        for c in self._wall.comments_by_user(user.id):
            parent = self._wall.get(c.post_id)
            if parent is None or parent.status not in LIVE:
                continue
            comments.append(
                MyCommentOut(
                    id=c.id,
                    body=c.body,
                    created_at=c.created_at,
                    post_id=parent.id,
                    post_excerpt=parent.body[:140],
                )
            )
        return ActivityOut(
            posts_count=len(posts),
            reactions=sum(int(p.reaction_count or 0) for p in posts),
            comments_received=sum(int(p.reply_count or 0) for p in posts),
            followers=followers,
            following=len(self._wall.follows_of(user.id)),
            posts=self._posts_out(mine, user),
            comments=comments,
        )

    def _response(
        self, creator_id: UUID, campaign_id: UUID | None, *, applied: bool, at, proposal_id
    ) -> ResponseOut:
        creator = self._creators.get(creator_id)
        score = self._pair_score(campaign_id, creator_id) if campaign_id else None
        return ResponseOut(
            creator_id=creator_id,
            name=creator.display_name if creator else "",
            city=creator.city if creator else None,
            languages=list(creator.languages or []) if creator else [],
            applied=applied,
            commented=False,
            match=_f(score.reciprocal_score) if score is not None else None,
            latest_at=at,
            proposal_id=proposal_id,
            is_me=self._me_creator_id == creator_id,
        )

    def _pair_score(self, campaign_id: UUID, creator_id: UUID):
        """The stored brand-to-creator score for the pair (the one Discover shows), else any."""
        for direction in (BRAND_TO_CREATOR, CREATOR_TO_BRAND):
            found = self._matches.get_pair(campaign_id, creator_id, direction)
            if found is not None:
                return found[0]
        return None

    def _card(self, role: str, profile_id: UUID, following: bool) -> ProfileCardOut:
        if role == BRAND:
            brand = self._brands.get(profile_id)
            name = brand.brand_name if brand else ""
            subtitle = " · ".join(x for x in [brand.industry, brand.city] if x) if brand else None
        else:
            creator = self._creators.get(profile_id)
            name = creator.display_name if creator else ""
            subtitle = creator.city if creator else None
        return ProfileCardOut(
            profile_id=profile_id, role=role, name=name, subtitle=subtitle or None,
            following=following,
        )  # fmt: skip

    def _about(self, role: str, profile_id: UUID) -> AuthorAboutOut | None:
        if role == BRAND:
            brand = self._brands.get(profile_id)
            if brand is None:
                return None
            return AuthorAboutOut(
                profile_id=brand.id, role=BRAND, name=brand.brand_name,
                subtitle=brand.industry, city=brand.city, website=brand.website_url,
                description=brand.description, followers=self._wall.follower_count(brand.id),
                posts=self._wall.post_count(brand.id),
                payment_terms_days=brand.default_payment_terms_days,
            )  # fmt: skip
        creator = self._creators.get(profile_id)
        if creator is None:
            return None
        return AuthorAboutOut(
            profile_id=creator.id, role=CREATOR, name=creator.display_name,
            subtitle=creator.headline, city=creator.city, website=None, description=None,
            followers=self._wall.follower_count(creator.id),
            posts=self._wall.post_count(creator.id), payment_terms_days=None,
        )  # fmt: skip

    def _linked(self, campaign_id: UUID | None) -> LinkedCampaignOut | None:
        if campaign_id is None:
            return None
        campaign = self._campaigns.get(campaign_id)
        if campaign is None:
            return None
        brand = self._brands.get(campaign.brand_profile_id)
        req = self._campaigns.get_requirements(campaign_id)
        return LinkedCampaignOut(
            id=campaign.id,
            title=campaign.title,
            status=_status(campaign.status),
            brand_name=brand.brand_name if brand else "",
            starts_on=campaign.starts_on,
            ends_on=campaign.ends_on,
            max_rate_inr=_f(req.max_rate_inr) if req else None,
            content_types=[str(c) for c in (req.content_types or [])] if req else [],
            constraints=list(req.mandatory_constraints or []) if req else [],
            geographies=list(req.geographies or []) if req else [],
            languages=list(req.languages or []) if req else [],
            exclusivity_days=req.exclusivity_days if req else None,
            exclusivity_scope=req.exclusivity_scope if req else None,
        )

    def delete(self, user: User, post_id: UUID) -> None:
        post = self._visible_post(user, post_id)
        if post.author_user_id != user.id:
            raise WallForbiddenError("Only the author can remove a post.")
        post.status = REMOVED
        self._db.commit()

    # ---- comments and reactions (counters move in the same transaction) ----------------

    def comment(
        self, user: User, active_role: str | None, post_id: UUID, body: CommentCreate
    ) -> ThreadOut:
        role, _profile_id, _name = self._require_actor(user, active_role)
        post = self._live_post(user, post_id)
        self._wall.add_comment(
            WallComment(
                post_id=post.id,
                author_user_id=user.id,
                author_role=InitiatedBy(role),
                body=body.body.strip(),
            )
        )
        post.reply_count = int(post.reply_count or 0) + 1
        self._db.commit()
        return self.thread(user, post_id)

    def react(self, user: User, post_id: UUID) -> PostOut:
        post = self._live_post(user, post_id)
        if self._wall.add_reaction(post.id, user.id):
            post.reaction_count = int(post.reaction_count or 0) + 1
        self._db.commit()
        return self._post_out(post, user)

    def unreact(self, user: User, post_id: UUID) -> PostOut:
        post = self._visible_post(user, post_id)
        if self._wall.remove_reaction(post.id, user.id):
            post.reaction_count = max(0, int(post.reaction_count or 0) - 1)
        self._db.commit()
        return self._post_out(post, user)

    # ---- follows ---------------------------------------------------------------------

    def follow(self, user: User, profile_id: UUID, kind: str) -> FollowOut:
        if kind == BRAND and self._brands.get(profile_id) is None:
            raise WallError("Brand not found.")
        if kind == CREATOR and self._creators.get(profile_id) is None:
            raise WallError("Creator not found.")
        self._wall.follow(user.id, profile_id, kind)
        self._db.commit()
        return FollowOut(profile_id=profile_id, kind=kind, following=True)

    def unfollow(self, user: User, profile_id: UUID) -> FollowOut:
        follows = {f.followed_profile_id: f for f in self._wall.follows_of(user.id)}
        kind = _status(follows[profile_id].followed_kind) if profile_id in follows else ""
        self._wall.unfollow(user.id, profile_id)
        self._db.commit()
        return FollowOut(profile_id=profile_id, kind=kind, following=False)

    # ---- the bridge to real work -------------------------------------------------------

    def to_proposal(
        self, user: User, active_role: str | None, post_id: UUID, body: ToProposalIn
    ) -> ProposalDetailOut:
        role, profile_id, _name = self._require_actor(user, active_role)
        post = self._live_post(user, post_id)
        if post.status == CLOSED:
            raise WallConflictError("This open call is closed.")
        context = f"From the Wall thread {post.id}."
        message = f"{body.message.strip()}\n\n{context}" if body.message else context
        proposals = ProposalService(self._db)
        create = ProposalCreate(message=message[:2000], amount=body.amount)
        if role == CREATOR:
            campaign_id = body.campaign_id or post.linked_campaign_id
            if campaign_id is None:
                raise WallConflictError("This post is not about a campaign; pick one to pitch.")
            return proposals.pitch(user, campaign_id, create)
        if _status(post.author_role) != CREATOR:
            raise WallConflictError("A brand can only invite the creator who wrote the post.")
        if body.campaign_id is None:
            raise WallConflictError("Choose which of your campaigns to invite them to.")
        # A brand's invitation is E05's path (PR 1): one proposal from the brand, version 1.
        sent = InvitationService(self._db).send(user, body.campaign_id, InvitationIn(
            creator_id=post.author_profile_id, amount=body.amount, message=message[:2000]))
        return proposals.get(user, sent.proposal_id)

    # ---- helpers ---------------------------------------------------------------------

    def _visible_post(self, user: User, post_id: UUID) -> WallPost:
        post = self._wall.get(post_id)
        if post is None or (post.status not in LIVE and post.author_user_id != user.id):
            raise WallError("Post not found.")
        if post.visibility == FOLLOWERS and post.author_user_id != user.id:
            followed = {f.followed_profile_id for f in self._wall.follows_of(user.id)}
            if post.author_profile_id not in followed:
                raise WallError("Post not found.")
        return post

    def _live_post(self, user: User, post_id: UUID) -> WallPost:
        """A post people can act on (comment, react, bridge): not a draft, not removed."""
        post = self._visible_post(user, post_id)
        if post.status not in LIVE:
            raise WallError("Post not found.")
        return post

    def _author(self, role: str, key: UUID, *, by_user: bool = False) -> AuthorOut:
        """The author card from a profile id, or from a user id (comments store the user)."""
        profile: BrandProfile | CreatorProfile | None
        if role == BRAND:
            profile = self._brands.get_by_user(key) if by_user else self._brands.get(key)
            name = profile.brand_name if profile else ""
        else:
            profile = self._creators.get_by_user(key) if by_user else self._creators.get(key)
            name = profile.display_name if profile else ""
        return AuthorOut(profile_id=profile.id if profile else key, role=role, name=name)

    def _posts_out(self, rows: list[WallPost], user: User) -> list[PostOut]:
        reacted = self._wall.reacted_post_ids(user.id, [p.id for p in rows])
        followed = {f.followed_profile_id for f in self._wall.follows_of(user.id)}
        creator = self._creators.get_by_user(user.id)
        viewer = creator.id if creator is not None else False
        return [
            self._post_out(p, user, reacted=reacted, followed=followed, viewer_creator=viewer)
            for p in rows
        ]

    def _post_out(
        self,
        post: WallPost,
        user: User,
        *,
        reacted: set[UUID] | None = None,
        followed: set[UUID] | None = None,
        viewer_creator: UUID | bool | None = None,
    ) -> PostOut:
        if reacted is None:
            reacted = self._wall.reacted_post_ids(user.id, [post.id])
        if followed is None:
            followed = {f.followed_profile_id for f in self._wall.follows_of(user.id)}
        if viewer_creator is None:
            creator = self._creators.get_by_user(user.id)
            viewer_creator = creator.id if creator is not None else False
        linked = self._linked(post.linked_campaign_id)
        my_proposal_id = None
        top_comment = None
        if post.linked_campaign_id is not None:
            proposals = self._proposals.list_for_campaign(post.linked_campaign_id)
            if viewer_creator:
                my_proposal_id = next(
                    (p.id for p in proposals if p.creator_profile_id == viewer_creator), None
                )
            first = (
                self._wall.first_comment(post.id)
                if post.post_kind == OPEN_CALL and int(post.reply_count or 0) > 0
                else None
            )
            if first is not None:
                author = self._author(
                    _status(first.author_role), first.author_user_id, by_user=True
                )
                top_comment = CommentOut(
                    id=first.id,
                    author=author,
                    body=first.body,
                    created_at=first.created_at,
                    applied=author.role == CREATOR
                    and author.profile_id in {p.creator_profile_id for p in proposals},
                )
        return PostOut(
            id=post.id,
            author=self._author(_status(post.author_role), post.author_profile_id),
            kind=post.post_kind,
            body=post.body,
            topics=list(post.topics or []),
            linked_campaign=linked,
            status=post.status,
            reply_count=int(post.reply_count or 0),
            reaction_count=int(post.reaction_count or 0),
            reacted_by_me=post.id in reacted,
            following_author=post.author_profile_id in followed,
            is_mine=post.author_user_id == user.id,
            audience="FOLLOWERS" if post.visibility == FOLLOWERS else "EVERYONE",
            created_at=post.created_at,
            edited_at=post.edited_at,
            my_proposal_id=my_proposal_id,
            top_comment=top_comment,
        )


def _clean_topics(raw_topics: list[str]) -> list[str]:
    topics: list[str] = []
    for raw in raw_topics:
        topic = raw.strip().lstrip("#").lower()[:40]
        if topic and topic not in topics:
            topics.append(topic)
    return topics


def _f(value) -> float | None:
    return float(value) if value is not None else None
