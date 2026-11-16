"""Campaign and product representations (Build Manual v1.2 Supplement, F5b).

The other half of F5: a product and a published campaign become vectors in the same space as
creators, so discovery stage 2 compares like with like and every score can be reproduced from
stored text. Same encoder, same unit-length vectors, same version-and-swap discipline as the
creator side (``app.services.representation``).

Recipes (the text that is embedded; a recipe change is a new version):

  prod-r1   "{name}. Category: {category}. {description}"        brand names -> [BRAND]
  camp-r1   "{title}. Objective: {objective}. Category: {categories}.
             Product: {product text}  |  Brand: {brand description}   (BRAND_FALLBACK)
             Brief: {key messages}"                              [BRAND] / [COMPETITOR]

Budget, dates and rates are left out on purpose: they are structured data for the rules and
the features, and a vector must not drift because a budget changed. Both texts are encoded as
*queries*: they search the creators' passage vectors.

Versions: ``multilingual-e5-small/camp-r1`` and ``.../prod-r1`` (encoder short name and
recipe, no date). ``representation_version`` is stored on every row and pinned by scores.

The campaign table is shared with Global Search (0014_search_representations): search
stores a ``passage`` row per campaign, discovery a ``query`` row; both current at once.

Transactions: ``RepresentationBuilder`` writes and flushes but commits only when asked
(``commit=True``, the default for scripts). The campaign service calls it with
``commit=False`` inside the publish transaction, so a campaign is never PUBLISHED without
its vector unless the encoder is not installed (see ``settings.require_campaign_vector``).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.embeddings.encoder import (
    EMBEDDING_DIMENSIONS,
    EncoderUnavailableError,
    TextEncoder,
    encoder_revision,
    get_encoder,
    source_hash,
)
from app.ai.embeddings.masking import mask_names
from app.domain import vocab
from app.models.brand_product import BrandProduct
from app.models.brand_product_representation import BrandProductRepresentation
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_representation import (
    QUERY_ROLE,
    CampaignRepresentation,
    TextSource,
)
from app.models.campaign_requirement import CampaignRequirement
from app.models.enums import CampaignStatus
from app.repositories.brand_repo import BrandRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.representation_repo import RepresentationRepository

logger = logging.getLogger(__name__)

PRODUCT_RECIPE = "prod-r1"
CAMPAIGN_RECIPE = "camp-r1"
BRAND_DESCRIPTION_CHARS = 400  # the fallback when a campaign has no product
KEY_MESSAGE_CHARS = 700  # the brief's share of the campaign text
_LABELLED_LINES = ("key messages", "creative direction", "creators", "interests", "type")
# Lines or sentences about money, dates and rates never enter the text.
_EXCLUDED = re.compile(
    r"₹|\brs\.?\s?\d|\binr\b|\bbudget|\bcompensation|\bpayment|\bper creator\b|\bper person\b"
    r"|\busage rights?\b|\btimeline\b|\bdeadline|\bgo-live\b|\bdrafts? (?:on|by)\b"
    r"|\b\d{1,2}\s?(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s?\d{0,4}\b"
    r"|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s\d{1,2}\b|\b20\d\d\b"
    r"|\b\d+\s?(?:k|l|lakh|cr|crore)\b|\brates?\b|\bfee\b|\bpaid collaboration\b",
    re.IGNORECASE,
)
_SENTENCES = re.compile(r"(?<=[.!?])\s+")


class RepresentationError(Exception):
    """The encoder ran but failed: the caller must roll back (503 on publish)."""


def representation_version(encoder_name: str, recipe: str) -> str:
    """'multilingual-e5-small/camp-r1', within 32 characters. No date: re-running on another
    day changes nothing unless the model or the recipe did."""
    short = encoder_name.rsplit("/", 1)[-1]
    return f"{short[: 32 - len(recipe) - 1]}/{recipe}"


# ---- text recipes (pure) ----------------------------------------------------------------


def product_source_text(
    product: BrandProduct, brand_names: Sequence[str | None] = ()
) -> tuple[str, bool]:
    """prod-r1. ('[BRAND] Gifting Box. Category: gifting. ...', has_description)."""
    description = (product.description or "").strip()
    parts = [product.name.strip()]
    if product.category:
        parts.append(f"Category: {product.category.strip()}")
    if description:
        parts.append(description)
    text = mask_names(". ".join(p for p in parts if p), brand_names=brand_names)
    return text, bool(description)


def brief_key_messages(brief: str | None, raw_brief: str | None) -> str:
    """What the brand wants said, without money, dates or rates.

    A structured brief (the generator's "Key messages:", "Creative direction:" lines) gives
    those lines. A brand's own words (raw_brief) are kept sentence by sentence, dropping any
    sentence about budget, dates, rates or compensation. Capped at KEY_MESSAGE_CHARS.
    """
    text = (brief or "").strip()
    labelled: list[str] = []
    for line in text.splitlines():
        label, sep, value = line.partition(":")
        if sep and label.strip().lower() in _LABELLED_LINES and value.strip():
            labelled.append(value.strip())
    if labelled:
        return _cap(" ".join(labelled))
    source = (raw_brief or text).strip()
    kept = [s.strip() for s in _SENTENCES.split(source) if s.strip() and not _EXCLUDED.search(s)]
    return _cap(" ".join(kept))


def _cap(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= KEY_MESSAGE_CHARS:
        return text
    cut = text[:KEY_MESSAGE_CHARS]
    return cut[: cut.rfind(" ")] if " " in cut else cut


@dataclass(frozen=True)
class CampaignText:
    text: str
    text_source: TextSource
    categories: list[str] = field(default_factory=list)


def campaign_source_text(
    campaign: Campaign,
    requirements: CampaignRequirement | None,
    *,
    product_text: str | None,
    brand: BrandProfile | None,
    brand_names: Sequence[str | None] = (),
    competitor_names: Sequence[str | None] = (),
) -> CampaignText:
    """camp-r1. The product text fills the product slot; without a product the brand
    description does (BRAND_FALLBACK), so a weak vector is visible as weak."""
    categories: list[str] = []
    raw_categories = [requirements.category if requirements else None]
    raw_categories += list(requirements.preferred_categories or []) if requirements else []
    raw_categories += list(campaign.creator_categories or [])
    for raw in raw_categories:
        cat = vocab.normalise_category(raw) or (raw or "").strip().lower()
        if cat and cat not in categories:
            categories.append(cat)

    parts = [campaign.title.strip()]
    if campaign.objective:
        parts.append(f"Objective: {campaign.objective}")
    if categories:
        parts.append(f"Category: {' '.join(categories)}")
    if product_text:
        parts.append(f"Product: {product_text}")
        source = TextSource.PRODUCT
    else:
        description = (brand.description if brand else None) or ""
        description = re.sub(r"\s+", " ", description).strip()[:BRAND_DESCRIPTION_CHARS]
        if description:
            parts.append(f"Brand: {description}")
        source = TextSource.BRAND_FALLBACK
    messages = brief_key_messages(campaign.brief, campaign.raw_brief)
    if messages:
        parts.append(f"Brief: {messages}")
    text = mask_names(
        ". ".join(p.rstrip(".") for p in parts if p),
        brand_names=brand_names,
        competitor_names=competitor_names,
    )
    return CampaignText(text=text, text_source=source, categories=categories)


# ---- the builder --------------------------------------------------------------------------


@dataclass
class BuildReport:
    version: str
    built: list[UUID] = field(default_factory=list)
    unchanged: list[UUID] = field(default_factory=list)
    skipped: list[UUID] = field(default_factory=list)  # nothing to embed / not eligible

    @property
    def summary(self) -> str:
        return (
            f"{len(self.built)} built, {len(self.unchanged)} already current, "
            f"{len(self.skipped)} skipped at {self.version}"
        )


class RepresentationBuilder:
    """Builds product and campaign vectors. Flushes always; commits only when asked."""

    def __init__(self, db: Session, encoder: TextEncoder | None = None) -> None:
        self._db = db
        self._given = encoder
        self._campaigns = CampaignRepository(db)
        self._brands = BrandRepository(db)
        self._rows = RepresentationRepository(db)

    # -- encoder ---------------------------------------------------------------------

    @property
    def encoder(self) -> TextEncoder:
        """Loaded on first use; raises EncoderUnavailableError when the ML stack is absent."""
        if self._given is None:
            self._given = get_encoder()
        return self._given

    def _encode_query(self, text: str) -> list[float]:
        try:
            [vector] = self.encoder.encode([text], kind="query")
        except EncoderUnavailableError:
            raise
        except Exception as exc:  # the model ran and failed: a transient error
            raise RepresentationError(str(exc)) from exc
        if len(vector) != EMBEDDING_DIMENSIONS:
            raise RepresentationError(
                f"{self.encoder.name} returned {len(vector)} dimensions, "
                f"expected {EMBEDDING_DIMENSIONS}"
            )
        return vector

    # -- names to mask -----------------------------------------------------------------

    def _brand_names(self, brand: BrandProfile | None) -> list[str | None]:
        if brand is None:
            return []
        names: list[str | None] = [brand.brand_name]
        names += [a.handle for a in self._brands.list_accounts(brand.id) if a.handle]
        return names

    def _competitor_names(self, campaign_id: UUID) -> list[str | None]:
        names: list[str | None] = []
        for _policy, entry in self._campaigns.list_competitor_policies(campaign_id):
            names += [entry.brand, entry.parent_entity, entry.product_line, *(entry.aliases or [])]
        return names

    # -- products ----------------------------------------------------------------------

    def refresh_product(
        self, product: BrandProduct, *, force: bool = False, commit: bool = True
    ) -> BrandProductRepresentation:
        """The product's current row, built or rebuilt when the text or model changed."""
        brand = self._brands.get(product.brand_id)
        text, has_description = product_source_text(product, self._brand_names(brand))
        version = representation_version(self.encoder.name, PRODUCT_RECIPE)
        current = self._rows.current_product(product.id)
        if (
            current is not None
            and not force
            and current.representation_version == version
            and current.source_text == text
        ):
            return current
        row = BrandProductRepresentation(
            product_id=product.id,
            representation_version=version,
            encoder_name=self.encoder.name[:80],
            source_text=text,
            embedding=self._encode_query(text),
            has_description=has_description,
            is_current=False,
        )
        self._rows.add(row)
        self._rows.make_current_product(row)
        if commit:
            self._db.commit()
        return row

    def rebuild_products(
        self, product_ids: Sequence[UUID] | None = None, *, force: bool = False
    ) -> BuildReport:
        report = BuildReport(version=representation_version(self.encoder.name, PRODUCT_RECIPE))
        for product in self._rows.list_products(product_ids):
            before = self._rows.current_product(product.id)
            row = self.refresh_product(product, force=force, commit=False)
            (report.built if before is None or row.id != before.id else report.unchanged).append(
                product.id
            )
            self._db.commit()
        return report

    # -- campaigns ---------------------------------------------------------------------

    def refresh_campaign(
        self, campaign: Campaign, *, force: bool = False, commit: bool = True
    ) -> CampaignRepresentation:
        """The campaign's current row, built or rebuilt when the text or model changed. The
        product's row is refreshed first so ``product_repr_id`` points at a current one."""
        requirements = self._campaigns.get_requirements(campaign.id)
        brand = self._brands.get(campaign.brand_profile_id)
        brand_names = self._brand_names(brand)
        product = self._campaigns.get_product(campaign.product_id) if campaign.product_id else None
        product_row = self.refresh_product(product, force=force, commit=False) if product else None
        built = campaign_source_text(
            campaign,
            requirements,
            product_text=product_row.source_text if product_row else None,
            brand=brand,
            brand_names=brand_names,
            competitor_names=self._competitor_names(campaign.id),
        )
        version = representation_version(self.encoder.name, CAMPAIGN_RECIPE)
        current = self._rows.current_campaign(campaign.id)
        if (
            current is not None
            and not force
            and current.representation_version == version
            and current.source_text == built.text
            and current.product_repr_id == (product_row.id if product_row else None)
        ):
            return current
        row = CampaignRepresentation(
            campaign_id=campaign.id,
            representation_version=version,
            encoder_name=self.encoder.name[:80],
            encoder_revision=encoder_revision(self.encoder),
            recipe_version=CAMPAIGN_RECIPE,
            embedding_role=QUERY_ROLE,
            source_text=built.text,
            source_hash=source_hash(built.text),
            embedding=self._encode_query(built.text),
            product_id=product.id if product else None,
            product_repr_id=product_row.id if product_row else None,
            text_source=built.text_source.value,
            is_current=False,
        )
        self._rows.add(row)
        self._rows.make_current_campaign(row)
        if commit:
            self._db.commit()
        return row

    def rebuild_campaigns(
        self,
        campaign_ids: Sequence[UUID] | None = None,
        *,
        status: CampaignStatus | None = CampaignStatus.PUBLISHED,
        force: bool = False,
    ) -> BuildReport:
        report = BuildReport(version=representation_version(self.encoder.name, CAMPAIGN_RECIPE))
        for campaign in self._rows.list_campaigns(campaign_ids, status=status):
            before = self._rows.current_campaign(campaign.id)
            row = self.refresh_campaign(campaign, force=force, commit=False)
            (report.built if before is None or row.id != before.id else report.unchanged).append(
                campaign.id
            )
            self._db.commit()
        return report
