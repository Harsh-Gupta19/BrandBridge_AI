"""Brand profile service (brand setup D01 -> D04, brand home D05).

Each setup screen saves its own sections through ``create`` / ``update``. The service applies
them, pre-fills empty fields from newly connected accounts, moves setup on, recomputes
completeness and publishes. Rules live in app/services/brand_setup.py; SQL in BrandRepository.

Layer rule: services coordinate repositories and own transactions; no raw SQL or FastAPI
imports.
"""

from __future__ import annotations

import hashlib
import io
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.bluesky.social_data_adapter import (
    brand_profile_from_bluesky,
    persist_brand_bluesky,
)
from app.adapters.instagram.social_data_adapter import (
    brand_profile_from_instagram_handle,
    persist_brand_instagram,
)
from app.adapters.youtube.social_data_adapter import (
    brand_profile_from_youtube,
    persist_brand_youtube,
)
from app.core.config import settings
from app.models.brand_product import BrandProduct
from app.models.brand_profile import BrandProfile
from app.models.document import Document
from app.models.enums import BrandProductStatus, CampaignStatus, DataProvenance, Platform
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot
from app.models.user import User
from app.repositories.brand_repo import BRAND_OWNER, BrandRepository
from app.schemas.brand import (
    AddByHandleRequest,
    BrandCompletenessOut,
    BrandDashboardOut,
    BrandDocumentOut,
    BrandFoundOut,
    BrandProductOut,
    BrandProductStatusApi,
    BrandProductWrite,
    BrandProfileFields,
    BrandProfileOut,
    BrandProfileStatus,
    BrandProfileWrite,
    BrandQuarterOut,
    BrandSectionCompletenessOut,
    BrandSetupStep,
    DocumentIngestStatus,
    FoundFieldOut,
    PendingDecisionOut,
)
from app.schemas.creator import ApiPlatform, SocialAccountOut, SocialAccountStatus, SocialMetricsOut
from app.schemas.integration import BrandAccountRead
from app.services import brand_setup
from app.services.social_connection import ConnectionRejectedError, SocialConnectionService

logger = logging.getLogger(__name__)

# D04 guidelines: PDF only, up to 5 MB.
MAX_DOCUMENT_BYTES = 5 * 1024 * 1024
GUIDELINES_TYPE = "GUIDELINE"
INTERNAL_VISIBILITY = "INTERNAL"
SCANNED_PDF_ERROR = "This PDF is a scan with no text we can read. Upload a text PDF instead."
INGEST_FAILED_ERROR = "We couldn't read this PDF. Try uploading it again."


class TaskScheduler(Protocol):
    """FastAPI's BackgroundTasks (or anything with add_task)."""

    def add_task(self, func: Callable[..., Any], *args: Any, **kwargs: Any) -> None: ...


# ---- Errors -------------------------------------------------------------------


class BrandError(Exception):
    """Base class for brand failures the router knows how to translate."""


class BrandNotFoundError(BrandError):
    pass


class BrandForbiddenError(BrandError):
    pass


class BrandNameTakenError(BrandError):
    pass


class ProductNameTakenError(BrandError):
    pass


class ProductNotFoundError(BrandError):
    pass


class BrandIncompleteError(BrandError):
    """Publishing below the threshold."""


class DocumentNotFoundError(Exception):
    """No such document among the brand's own."""


class DocumentRejectedError(BrandError):
    """Not a PDF, too large or already uploaded; the message says which."""


class HandleLookupError(BrandError):
    """Add by handle: the account couldn't be found or looked up."""


def _now() -> datetime:
    return datetime.now(UTC)


def _float(value: Decimal | float | int | None) -> float | None:
    return None if value is None else float(value)


class BrandService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._brands = BrandRepository(db)
        self._connections = SocialConnectionService(db)

    # ---- Queries ------------------------------------------------------------

    def get_profile_for(self, user: User) -> BrandProfile | None:
        return self._brands.get_by_user(user.id)

    def completeness(self, profile: BrandProfile) -> brand_setup.BrandCompleteness:
        """Worked out afresh; ``is_complete`` gates creating campaigns."""
        return brand_setup.compute_completeness(self._facts(profile))

    def list_my_documents(self, user: User) -> list[BrandDocumentOut]:
        """The signed-in brand's documents with ingest status and a short failure reason."""
        profile = self.get_profile_for(user)
        if profile is None:
            raise BrandNotFoundError(str(user.id))
        documents = self._brands.list_documents(profile.id)
        chunks = self._brands.chunk_counts([d.id for d in documents])
        return [_present_document(d, sections=chunks.get(d.id)) for d in documents]

    def get_my_document(self, user: User, document_id: UUID) -> BrandDocumentOut:
        """One of the brand's documents (for polling its ingest status)."""
        profile = self.get_profile_for(user)
        if profile is None:
            raise BrandNotFoundError(str(user.id))
        document = next((d for d in self._brands.list_documents(profile.id)
                         if d.id == document_id), None)
        if document is None:
            raise DocumentNotFoundError(str(document_id))
        chunks = self._brands.chunk_counts([document.id])
        return _present_document(document, sections=chunks.get(document.id))

    def get_mine(self, user: User) -> BrandProfileOut | None:
        """The brand's profile; None (404) until brand setup has been started. A profile
        created at registration stays NOT_STARTED until its first setup save."""
        profile = self._brands.get_by_user(user.id)
        if profile is None or profile.status == BrandProfileStatus.NOT_STARTED:
            return None
        return self._present(profile)

    def found(self, user: User) -> BrandFoundOut:
        """D02 "What we found": each pre-fillable field, which account it came from, and what
        the accounts can't tell us."""
        profile = self._brands.get_by_user(user.id)
        if profile is None:
            raise BrandNotFoundError(str(user.id))
        accounts = self._brands.list_accounts(profile.id)
        snapshots = self._brands.latest_snapshots([account.id for account in accounts])
        offered: dict[str, str] = {}
        for account in accounts:
            data = snapshots.get(account.id).platform_specific if account.id in snapshots else {}
            read = BrandAccountRead(
                platform=account.platform.value,
                external_account_id=account.external_account_id,
                handle=account.handle,
                display_name=data.get("display_name"),
                description=data.get("description"),
                website_url=data.get("website_url"),
                picture_url=data.get("picture_url"),
                country_code=data.get("country_code"),
            )
            for name, value in read.prefill_values().items():
                if value:
                    offered.setdefault(name, account.platform.value)
        sources = profile.field_sources or {}
        fields = []
        for name in brand_setup.PREFILL_FIELDS:
            source = sources.get(name)
            value = getattr(profile, name)
            fields.append(
                FoundFieldOut(
                    field=name,
                    value=value,
                    source=ApiPlatform(source) if source in ApiPlatform.__members__ else None,
                    kept_yours=source == brand_setup.BRAND_SOURCE and name in offered,
                )
            )
        remaining = []
        if not profile.industry:
            remaining.append("industry")
        if not profile.city:
            remaining.append("city")
        if not (profile.contact_name and profile.contact_email):
            remaining.append("contact")
        if not profile.gstin:
            remaining.append("billing")
        if not self._brands.count_active_products(profile.id):
            remaining.append("products")
        if not self._brands.list_documents(profile.id):
            remaining.append("guidelines")
        return BrandFoundOut(fields=fields, remaining=remaining)

    # ---- Commands -----------------------------------------------------------

    def create(self, user: User, body: BrandProfileWrite) -> tuple[BrandProfileOut, bool]:
        """First save. Brands who registered already have a (NOT_STARTED) profile; for them
        this is the same as an update, so a retried request never fails."""
        profile = self._brands.get_by_user(user.id)
        created = profile is None
        if profile is None:
            name = (body.profile.brand_name if body.profile else None) or ""
            profile = self._brands.add(BrandProfile(user_id=user.id, brand_name=name))
            self._db.commit()
        return self._save(user, profile, body), created

    def update(self, user: User, brand_id: UUID, body: BrandProfileWrite) -> BrandProfileOut:
        return self._save(user, self._owned(user, brand_id), body)

    def add_by_handle(
        self, user: User, brand_id: UUID, body: AddByHandleRequest
    ) -> BrandProfileOut:
        """D01 "Add by handle instead": saved without signing in. YouTube and Bluesky are
        looked up publicly; Instagram is saved by its handle alone (no public API)."""
        profile = self._owned(user, brand_id)
        handle = body.handle.strip().removeprefix("@").strip()
        platform = Platform(body.platform.value)
        if platform == Platform.BLUESKY:
            from app.integrations.social_oauth.bluesky import get_profile

            try:
                read = brand_profile_from_bluesky(get_profile(handle))
            except Exception as exc:
                logger.info("Bluesky lookup failed for %s: %s", handle, exc)
                raise HandleLookupError(
                    "We couldn't find that Bluesky account. Check the handle."
                ) from exc
            provenance = DataProvenance.PUBLIC_OBSERVABLE
            persist = persist_brand_bluesky
        elif platform == Platform.YOUTUBE:
            from app.integrations.social_oauth.youtube import (
                YouTubeLookupNotConfigured,
                youtube_public_lookup,
            )

            try:
                selected = youtube_public_lookup(handle).get("selected")
            except YouTubeLookupNotConfigured as exc:
                raise HandleLookupError(
                    "YouTube lookup by handle isn't set up on this server. Sign in with "
                    "YouTube instead."
                ) from exc
            except Exception as exc:
                logger.info("YouTube lookup failed for %s: %s", handle, exc)
                selected = None
            if not selected:
                raise HandleLookupError("We couldn't find that YouTube channel. Check the handle.")
            read = brand_profile_from_youtube(selected, handle)
            provenance = DataProvenance.PUBLIC_OBSERVABLE
            persist = persist_brand_youtube
        else:
            # Instagram has no public lookup: keep the handle, read nothing, show no tick.
            read = brand_profile_from_instagram_handle(handle)
            provenance = DataProvenance.CREATOR_PROVIDED
            persist = persist_brand_instagram
        try:
            persist(
                self._db,
                brand_id=profile.id,
                profile=read,
                verified_by_oauth=False,
                data_provenance=provenance,
            )
        except ValueError as exc:
            # The adapter's message: the account is already on another profile.
            self._db.rollback()
            raise ConnectionRejectedError(str(exc)) from exc
        self._prefill(profile, read)
        self._refresh(profile)
        self._db.commit()
        self._db.refresh(profile)
        return self._present(profile)

    def upload_document(
        self,
        user: User,
        brand_id: UUID,
        *,
        filename: str,
        content_type: str | None,
        data: bytes,
        background: TaskScheduler | None = None,
    ) -> BrandDocumentOut:
        """D04 creator guidelines: store the PDF as PENDING and count its pages, then
        schedule RAG ingestion (KnowledgeService.ingest) on ``background`` (the endpoint's
        FastAPI BackgroundTasks). Ingestion sets READY, or FAILED for a scan."""
        profile = self._owned(user, brand_id)
        if not filename.lower().endswith(".pdf") and content_type != "application/pdf":
            raise DocumentRejectedError("Only PDF files can be uploaded.")
        if len(data) > MAX_DOCUMENT_BYTES:
            raise DocumentRejectedError("This PDF is over 5 MB.")
        if not data.startswith(b"%PDF"):
            raise DocumentRejectedError("This file isn't a readable PDF.")
        checksum = hashlib.sha256(data).hexdigest()
        if self._brands.find_document_by_checksum(profile.id, checksum):
            raise DocumentRejectedError("This file is already uploaded — we skipped the copy.")

        page_count: int | None = None
        try:
            from pypdf import PdfReader

            page_count = len(PdfReader(io.BytesIO(data)).pages)
        except Exception as exc:
            logger.info("Could not read PDF %s: %s", filename, type(exc).__name__)

        document_id = uuid4()
        name = Path(filename).name[:255] or "guidelines.pdf"
        folder = Path(settings.uploads_dir) / "brands" / str(profile.id)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{document_id}.pdf"
        path.write_bytes(data)
        try:
            document = self._brands.add_document(
                Document(
                    id=document_id,
                    owner_type=BRAND_OWNER,
                    owner_id=profile.id,
                    document_type=GUIDELINES_TYPE,
                    filename=name,
                    title=name,
                    brand_profile_id=profile.id,
                    visibility=INTERNAL_VISIBILITY,
                    storage_uri=path.as_uri(),
                    mime_type="application/pdf",
                    checksum=checksum,
                    page_count=page_count,
                    ingest_status=DocumentIngestStatus.PENDING.value,
                    uploaded_by=user.id,
                )
            )
            self._refresh(profile)
            self._db.commit()
        except Exception:
            # Nothing was saved, so don't leave the file behind.
            self._db.rollback()
            path.unlink(missing_ok=True)
            raise
        self._db.refresh(document)
        if background is not None:
            from app.services.knowledge import ingest_in_background

            background.add_task(ingest_in_background, document.id)
        return _present_document(document, sections=None)

    def dashboard(self, user: User) -> BrandDashboardOut:
        """D05 numbers worked out from the brand's campaigns. Applications, drafts and quarter
        results need proposals and collaborations; they stay empty until those exist."""
        profile = self._brands.get_by_user(user.id)
        if profile is None:
            raise BrandNotFoundError(str(user.id))
        campaigns = self._brands.list_campaigns(profile.id)
        live = [c for c in campaigns if c.status == CampaignStatus.PUBLISHED]
        pending = [
            PendingDecisionOut(
                id=f"brief-{campaign.id}",
                kind="BRIEF",
                title=campaign.title,
                detail=(campaign.parsed_at or campaign.updated_at).isoformat(),
                campaign_id=campaign.id,
                creator_name=None,
                match=None,
            )
            for campaign in campaigns
            if campaign.status == CampaignStatus.PARSED
        ]
        biggest = max(live, key=lambda c: c.budget_max or 0, default=None)
        return BrandDashboardOut(
            pending=pending,
            live_campaigns=len(live),
            committed_spend_inr=0.0,
            budget_inr=float(sum((c.budget_max or 0) for c in live)),
            creators_signed=0,
            active_collaborations=0,
            active_collaborations_detail=None,
            quarter=BrandQuarterOut(
                spent_share=0.0 if biggest and biggest.budget_max else None,
                spent_campaign=biggest.title if biggest else None,
                median_cpm_inr=None,
                completed_collaborations=0,
                invitations_accepted=None,
                best_views=None,
                best_views_label=None,
            ),
            median_cpm_inr=None,
        )

    # ---- Saving a setup step ----------------------------------------------------

    def _owned(self, user: User, brand_id: UUID) -> BrandProfile:
        profile = self._brands.get(brand_id)
        if profile is None:
            raise BrandNotFoundError(str(brand_id))
        if profile.user_id != user.id:
            raise BrandForbiddenError(str(brand_id))
        return profile

    def _save(self, user: User, profile: BrandProfile, body: BrandProfileWrite) -> BrandProfileOut:
        brand_id = profile.id
        try:
            # 1. Connected accounts first: they pre-fill fields the step may then overwrite.
            for ref in body.social_accounts or []:
                _, read = self._connections.import_brand_connection(
                    user, profile, ref.connection_id
                )
                if read is not None:
                    self._prefill(profile, read)

            # 2. The step's own sections.
            if body.profile is not None:
                self._apply_profile(profile, body.profile)
            if body.products is not None:
                self._apply_products(brand_id, body.products)

            # 3. Progress, completeness and publishing.
            if profile.status == BrandProfileStatus.NOT_STARTED:
                profile.status = BrandProfileStatus.DRAFT.value
            has_accounts = bool(self._brands.list_accounts(brand_id))
            if not body.draft:
                completed = [step for step in profile.completed_steps or [] if step in _STEP_VALUES]
                if body.setup_step.value not in completed:
                    completed.append(body.setup_step.value)
                profile.completed_steps = completed
                profile.setup_step = brand_setup.advance(
                    brand_setup.parse_step(profile.setup_step),
                    body.setup_step,
                    has_accounts=has_accounts,
                ).value
            completeness = self._refresh(profile)
            if body.publish:
                if not completeness.can_publish:
                    raise BrandIncompleteError(str(completeness.score))
                profile.status = BrandProfileStatus.PUBLISHED.value
                profile.is_discoverable = True
                profile.published_at = profile.published_at or _now()
            self._db.commit()
        except (BrandError, ConnectionRejectedError):
            self._db.rollback()
            raise
        except IntegrityError as exc:
            # uq_brand_name_ci raced past the check.
            self._db.rollback()
            raise BrandNameTakenError(str(brand_id)) from exc
        self._db.refresh(profile)
        return self._present(profile)

    def _apply_profile(self, profile: BrandProfile, fields: BrandProfileFields) -> None:
        data = fields.model_dump(exclude_unset=True, mode="json")
        if "brand_name" in data:
            name = (data["brand_name"] or "").strip()
            if not name:
                data.pop("brand_name")
            elif self._brands.name_taken(name, except_id=profile.id):
                raise BrandNameTakenError(name)
        sources = dict(profile.field_sources or {})
        for name, value in data.items():
            if name == "country_code" and not value:
                continue
            if name in brand_setup.PREFILL_FIELDS and value != getattr(profile, name):
                # Typed by the brand: a later account never overwrites it.
                sources[name] = brand_setup.BRAND_SOURCE
            setattr(profile, name, value)
        profile.field_sources = sources

    def _apply_products(self, brand_id: UUID, writes: list[BrandProductWrite]) -> None:
        existing = {product.id: product for product in self._brands.list_products(brand_id)}
        names = {product.name.strip().lower(): product.id for product in existing.values()}
        for write in writes:
            product = existing.get(write.id) if write.id else None
            if write.id and product is None:
                raise ProductNotFoundError(str(write.id))
            key = write.name.strip().lower()
            owner = names.get(key)
            if owner is not None and (product is None or owner != product.id):
                raise ProductNameTakenError(write.name)
            if product is None:
                product = self._brands.add_product(BrandProduct(brand_id=brand_id, name=write.name))
                existing[product.id] = product
            names.pop(product.name.strip().lower(), None)
            names[key] = product.id
            product.name = write.name.strip()
            product.category = (write.category or "").strip() or None
            if "description" in write.model_fields_set:
                product.description = (write.description or "").strip() or None
            product.price_inr = write.price_inr
            retiring = write.status == BrandProductStatusApi.RETIRED
            product.status = BrandProductStatus.RETIRED if retiring else BrandProductStatus.ACTIVE
            product.retired_at = (product.retired_at or _now()) if retiring else None
        self._db.flush()

    def _prefill(self, profile: BrandProfile, read: BrandAccountRead) -> None:
        current = {name: getattr(profile, name) for name in brand_setup.PREFILL_FIELDS}
        updates, sources = brand_setup.prefill(
            current, dict(profile.field_sources or {}), read.platform, read.prefill_values()
        )
        if "brand_name" in updates and self._brands.name_taken(
            updates["brand_name"], except_id=profile.id
        ):
            # Another brand already uses that name: leave it for the brand to choose on D03.
            updates.pop("brand_name")
            sources.pop("brand_name", None)
        if "country_code" in updates:
            updates["country_code"] = updates["country_code"][:2].upper()
        for name, value in updates.items():
            setattr(profile, name, value)
        profile.field_sources = sources
        self._db.flush()

    def _refresh(self, profile: BrandProfile) -> brand_setup.BrandCompleteness:
        completeness = brand_setup.compute_completeness(self._facts(profile))
        profile.completeness_score = Decimal(str(completeness.score))
        # A brand that reaches the publish threshold is visible to creators without a separate
        # "publish" step; there is no unpublish, so a later dip below 60 % never hides it again.
        if completeness.can_publish and (
                not profile.is_discoverable or profile.status != BrandProfileStatus.PUBLISHED.value):
            profile.status = BrandProfileStatus.PUBLISHED.value
            profile.is_discoverable = True
            profile.published_at = profile.published_at or _now()
        return completeness

    def _facts(self, profile: BrandProfile) -> brand_setup.BrandFacts:
        return brand_setup.BrandFacts(
            completed_steps=frozenset(
                BrandSetupStep(step)
                for step in profile.completed_steps or []
                if step in _STEP_VALUES
            ),
            has_accounts=bool(self._brands.list_accounts(profile.id)),
            company_values={
                name: getattr(profile, name) for name in brand_setup.COMPANY_REQUIRED_FIELDS
            },
            active_products=self._brands.count_active_products(profile.id),
            documents=len(self._brands.list_documents(profile.id)),
        )

    # ---- Presenting -------------------------------------------------------------

    def _present(self, profile: BrandProfile) -> BrandProfileOut:
        completeness = brand_setup.compute_completeness(self._facts(profile))
        accounts = self._brands.list_accounts(profile.id)
        snapshots = self._brands.latest_snapshots([account.id for account in accounts])
        documents = self._brands.list_documents(profile.id)
        chunks = self._brands.chunk_counts([document.id for document in documents])
        return BrandProfileOut(
            id=profile.id,
            user_id=profile.user_id,
            status=BrandProfileStatus(profile.status),
            setup_step=brand_setup.parse_step(profile.setup_step),
            completed_steps=[
                BrandSetupStep(step)
                for step in profile.completed_steps or []
                if step in _STEP_VALUES
            ],
            completeness=BrandCompletenessOut(
                score=completeness.score,
                publish_threshold=brand_setup.PUBLISH_THRESHOLD,
                sections=[
                    BrandSectionCompletenessOut(
                        section=section, status=status, weight=brand_setup.SECTION_WEIGHTS[section]
                    )
                    for section, status in completeness.sections.items()
                ],
            ),
            brand_name=profile.brand_name,
            industry=profile.industry,
            vertical=profile.vertical,
            website_url=profile.website_url,
            description=profile.description,
            logo_uri=profile.logo_uri,
            city=profile.city,
            country_code=profile.country_code or "IN",
            contact_name=profile.contact_name,
            contact_email=profile.contact_email,
            gstin=profile.gstin,
            default_payment_terms_days=profile.default_payment_terms_days,
            website_verified_at=profile.website_verified_at,
            field_sources=dict(profile.field_sources or {}),
            social_accounts=[
                _present_account(account, snapshots.get(account.id)) for account in accounts
            ],
            products=[_present_product(p) for p in self._brands.list_products(profile.id)],
            documents=[_present_document(d, sections=chunks.get(d.id)) for d in documents],
            campaign_count=self._brands.count_campaigns(profile.id),
            is_discoverable=profile.is_discoverable,
            published_at=profile.published_at,
            updated_at=profile.updated_at,
        )


_STEP_VALUES = {step.value for step in BrandSetupStep}


def _present_product(product: BrandProduct) -> BrandProductOut:
    return BrandProductOut(
        id=product.id,
        name=product.name,
        category=product.category,
        description=product.description,
        price_inr=_float(product.price_inr),
        status=BrandProductStatusApi(BrandProductStatus(product.status).value),
        retired_at=product.retired_at,
    )


def _document_error(document: Document) -> str:
    """A plain message for a FAILED document; the stored detail stays in the log."""
    from app.services.knowledge import NO_TEXT_LAYER

    if document.ingest_error in (None, NO_TEXT_LAYER):
        return SCANNED_PDF_ERROR
    return INGEST_FAILED_ERROR


def _present_document(document: Document, *, sections: int | None) -> BrandDocumentOut:
    status = DocumentIngestStatus(document.ingest_status)
    return BrandDocumentOut(
        id=document.id,
        filename=document.filename,
        document_type=document.document_type,
        page_count=document.page_count,
        ingest_status=status,
        sections=sections,
        error=_document_error(document) if status == DocumentIngestStatus.FAILED else None,
        created_at=document.created_at,
    )


def _present_account(
    account: SocialAccount, snapshot: SocialMetricSnapshot | None
) -> SocialAccountOut:
    data = snapshot.platform_specific if snapshot is not None else {}
    if account.external_account_id is None:
        status = SocialAccountStatus.HANDLE_ONLY
    elif not account.verified_by_oauth:
        status = SocialAccountStatus.PUBLIC
    else:
        status = SocialAccountStatus.VERIFIED
    return SocialAccountOut(
        id=account.id,
        platform=ApiPlatform(Platform(account.platform).value),
        handle=account.handle or account.external_account_id or "",
        display_name=data.get("display_name"),
        profile_url=account.profile_url,
        account_type=account.account_type,
        status=status,
        verified_by_oauth=account.verified_by_oauth,
        data_provenance=account.data_provenance,
        # The labels the brand account row knows (frontend BrandAccountRow permissionKeys).
        permissions=(
            ["read_profile_and_followers", "read_only"]
            if account.verified_by_oauth
            else ["public_data"]
        ),
        token_expires_at=None,
        last_synced_at=account.last_synced_at,
        metrics=(
            None
            if snapshot is None
            else SocialMetricsOut(
                followers=snapshot.followers,
                median_views=None,
                average_views=None,
                average_likes=None,
                average_comments=None,
                engagement_rate=None,
                posts_last_30_days=None,
                sample_size=None,
                total_content=snapshot.total_content,
                captured_at=snapshot.captured_at,
            )
        ),
        content_items_count=0,
    )
