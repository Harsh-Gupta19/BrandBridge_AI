"""Campaign and product representations (F5b): masking, the two recipes, and the builder on
SQLite with a fake encoder (no model download).

pytest tests/unit/test_campaign_representation.py
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from pgvector.sqlalchemy import VECTOR
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (registers every mapper)
from app.ai.embeddings.encoder import EMBEDDING_DIMENSIONS, EncoderUnavailableError
from app.ai.embeddings.masking import mask_names, name_variants
from app.database.base import Base
from app.models.brand_product import BrandProduct
from app.models.brand_product_representation import BrandProductRepresentation
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_representation import CampaignRepresentation
from app.models.campaign_requirement import CampaignRequirement
from app.models.enums import CampaignStatus
from app.models.user import User
from app.services.campaign_representation import (
    CAMPAIGN_RECIPE,
    KEY_MESSAGE_CHARS,
    PRODUCT_RECIPE,
    RepresentationBuilder,
    RepresentationError,
    brief_key_messages,
    campaign_source_text,
    product_source_text,
    representation_version,
)

TABLES = {
    "users", "brand_profiles", "brand_products", "campaigns", "campaign_requirements",
    "campaign_competitor_policies", "competitor_registry", "social_accounts",
    "brand_product_representations", "campaign_representations",
}  # fmt: skip


@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(_type, _compiler, **_kwargs):
    return "JSON"


@compiles(VECTOR, "sqlite")
def compile_vector_sqlite(_type, _compiler, **_kwargs):
    return "TEXT"


class FakeEncoder:
    """Deterministic unit vectors; dimension 1 encodes the text length mod 7."""

    name = "intfloat/multilingual-e5-small"
    dimensions = EMBEDDING_DIMENSIONS

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str]]] = []

    def encode(
        self, texts: Sequence[str], *, kind: str = "passage", batch_size: int = 64
    ) -> list[list[float]]:
        self.calls.append((kind, list(texts)))
        out = []
        for text in texts:
            vector = [0.0] * EMBEDDING_DIMENSIONS
            vector[0] = 1.0
            vector[1] = float(len(text) % 7)
            norm = math.sqrt(sum(v * v for v in vector))
            out.append([v / norm for v in vector])
        return out


class FailingEncoder(FakeEncoder):
    def encode(self, texts, *, kind="passage", batch_size=64):
        raise RuntimeError("CUDA fell over")


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def add_now(connection, _record) -> None:
        connection.create_function(
            "now", 0, lambda: datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
        )

    tables = [t for name, t in Base.metadata.tables.items() if name in TABLES]
    Base.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(bind=engine, autoflush=False)
    with factory() as session:
        yield session
    engine.dispose()


def seed(db: Session, *, product: bool = True, description: str | None = "Baked ragi chips."):
    user = User(email="aarav@aurumfoods.in", hashed_password="x", is_active=True)
    db.add(user)
    db.flush()
    brand = BrandProfile(
        user_id=user.id,
        brand_name="Aurum Foods Pvt Ltd",
        industry="Food & beverages",
        description="Aurum Foods makes millet snacks in Mumbai. Follow @aurumfoods for more.",
    )
    db.add(brand)
    db.flush()
    item = None
    if product:
        item = BrandProduct(
            brand_id=brand.id, name="Aurum Ragi Chips", category="snacks", description=description
        )
        db.add(item)
        db.flush()
    campaign = Campaign(
        brand_profile_id=brand.id,
        product_id=item.id if item else None,
        title="Aurum Diwali gifting box",
        objective="LAUNCH",
        status=CampaignStatus.READY,
        raw_brief=(
            "We want Maharashtra food creators for our Diwali gifting box. Honest about health, "
            "no miracle claims. Budget is roughly 3 lakh, max Rs 18,000 per creator. "
            "Go live 20 Oct 2026 to 5 Nov 2026. Marathi or Hindi preferred. Don't mention "
            "Nourish Bites."
        ),
        budget_amount=300000,
    )
    db.add(campaign)
    db.flush()
    db.add(
        CampaignRequirement(
            campaign_id=campaign.id,
            category="food",
            preferred_categories=["lifestyle", "Health"],
            confirmed_at=datetime.now(UTC),
        )
    )
    db.flush()
    return brand, item, campaign


# ---- masking -------------------------------------------------------------------------------


def test_name_variants_drop_legal_suffixes_and_keep_the_distinctive_word() -> None:
    assert name_variants(["Alexandra Spice & Beverages Pvt Ltd"]) == [
        "alexandra spice & beverages pvt ltd",
        "alexandra spice & beverages",
        "alexandra",
    ]
    # Short or generic first words are not masked on their own.
    assert "the" not in name_variants(["The Good Bug"])
    assert name_variants([None, " "]) == []


def test_mask_names_brand_competitor_handles_and_hashtags() -> None:
    text = (
        "Aurum Foods Pvt Ltd Diwali box by Aurum (@aurumfoods). Tag #AurumDiwali and #ad. "
        "Don't mention Nourish Bites or Haldiram's."
    )
    masked = mask_names(
        text,
        brand_names=["Aurum Foods Pvt Ltd", "aurumfoods"],
        competitor_names=["Nourish Bites", "Haldiram's", "haldirams"],
    )
    assert masked == (
        "[BRAND] Diwali box by [BRAND] (). Tag and ad. Don't mention [COMPETITOR] or [COMPETITOR]."
    )
    assert mask_names(None) == ""
    assert mask_names("No names here", brand_names=[]) == "No names here"


# ---- recipes -------------------------------------------------------------------------------


def test_product_recipe_masks_the_brand_and_flags_a_missing_description() -> None:
    product = SimpleNamespace(name="Aurum Gifting Box", category="gifting", description=None)
    text, has_description = product_source_text(product, ["Aurum Foods Pvt Ltd"])
    assert text == "[BRAND] Gifting Box. Category: gifting"
    assert has_description is False
    product.description = "Six millet treats by Aurum."
    text, has_description = product_source_text(product, ["Aurum Foods Pvt Ltd"])
    assert text == "[BRAND] Gifting Box. Category: gifting. Six millet treats by [BRAND]."
    assert has_description is True


def test_key_messages_prefer_labelled_lines_and_drop_money_and_dates() -> None:
    structured = (
        "Campaign: X\nKey messages: real ingredients, real taste.\n"
        "Creative direction: taste test with family.\n"
        "Compensation: up to ₹17,500 per creator.\nTimeline: go-live 17 Nov 2026."
    )
    assert brief_key_messages(structured, None) == (
        "real ingredients, real taste. taste test with family."
    )
    raw = (
        "Honest about health, no miracle claims. Budget is roughly 3 lakh, max Rs 18,000 per "
        "creator. Go live 20 Oct 2026. Marathi or Hindi preferred."
    )
    assert brief_key_messages(None, raw) == (
        "Honest about health, no miracle claims. Marathi or Hindi preferred."
    )
    assert len(brief_key_messages(None, "word " * 400)) <= KEY_MESSAGE_CHARS
    assert brief_key_messages(None, None) == ""


def test_campaign_recipe_with_product_and_brand_fallback() -> None:
    campaign = SimpleNamespace(
        title="Aurum Diwali gifting box",
        objective="LAUNCH",
        creator_categories=[],
        brief=None,
        raw_brief="Festive home cooks wanted. Max ₹18,000 per creator. No Nourish Bites.",
    )
    requirements = SimpleNamespace(category="food", preferred_categories=["Health", "food"])
    brand = SimpleNamespace(description="Aurum Foods makes millet snacks.")
    built = campaign_source_text(
        campaign,
        requirements,
        product_text="[BRAND] Gifting Box. Category: gifting",
        brand=brand,
        brand_names=["Aurum Foods Pvt Ltd"],
        competitor_names=["Nourish Bites"],
    )
    assert built.text_source.value == "PRODUCT"
    assert built.categories == ["food", "nutrition"]
    assert built.text == (
        "[BRAND] Diwali gifting box. Objective: LAUNCH. Category: food nutrition. "
        "Product: [BRAND] Gifting Box. Category: gifting. "
        "Brief: Festive home cooks wanted. No [COMPETITOR]"
    )  # parts are joined with ". " and the last one keeps no trailing stop
    fallback = campaign_source_text(
        campaign, requirements, product_text=None, brand=brand, brand_names=["Aurum Foods"]
    )
    assert fallback.text_source.value == "BRAND_FALLBACK"
    assert "Brand: [BRAND] makes millet snacks." in fallback.text
    assert "₹" not in fallback.text and "18,000" not in fallback.text


def test_version_strings() -> None:
    assert representation_version("intfloat/multilingual-e5-small", CAMPAIGN_RECIPE) == (
        "multilingual-e5-small/camp-r1"
    )
    assert len(representation_version("x" * 60, PRODUCT_RECIPE)) <= 32


# ---- the builder ---------------------------------------------------------------------------


def test_builder_writes_product_then_campaign_rows_and_skips_unchanged(db: Session) -> None:
    brand, product, campaign = seed(db)
    encoder = FakeEncoder()
    builder = RepresentationBuilder(db, encoder)

    row = builder.refresh_campaign(campaign)
    assert row.is_current and row.text_source == "PRODUCT"
    assert row.representation_version == "multilingual-e5-small/camp-r1"
    assert row.product_id == product.id
    product_row = db.get(BrandProductRepresentation, row.product_repr_id)
    assert product_row is not None and product_row.is_current and product_row.has_description
    assert product_row.source_text == "[BRAND] Ragi Chips. Category: snacks. Baked ragi chips."
    assert row.source_text.startswith("[BRAND] Diwali gifting box. Objective: LAUNCH. ")
    assert "Category: food lifestyle nutrition" in row.source_text
    assert "Nourish Bites" in row.source_text  # not a listed competitor of this campaign
    assert "18,000" not in row.source_text and "2026" not in row.source_text
    # both texts were encoded as queries, once each
    assert [kind for kind, _ in encoder.calls] == ["query", "query"]

    # Same text, same model: nothing is re-embedded.
    again = builder.refresh_campaign(campaign)
    assert again.id == row.id and len(encoder.calls) == 2

    # A changed product description rebuilds the product and the campaign, keeping history.
    product.description = "Baked ragi chips, 40% less fat."
    db.flush()
    newer = builder.refresh_campaign(campaign)
    assert newer.id != row.id and newer.is_current
    assert db.get(CampaignRepresentation, row.id).is_current is False
    assert newer.product_repr_id != product_row.id
    assert db.get(BrandProductRepresentation, product_row.id).is_current is False
    current_products = (
        db.execute(
            select(BrandProductRepresentation).where(
                BrandProductRepresentation.is_current.is_(True)
            )
        )
        .scalars()
        .all()
    )
    assert len(current_products) == 1


def test_builder_uses_the_brand_description_without_a_product(db: Session) -> None:
    _, _, campaign = seed(db, product=False)
    row = RepresentationBuilder(db, FakeEncoder()).refresh_campaign(campaign)
    assert row.text_source == "BRAND_FALLBACK" and row.product_id is None
    assert "Brand: [BRAND] makes millet snacks in Mumbai. Follow for more." in row.source_text


def test_builder_reports_and_force(db: Session) -> None:
    _, product, campaign = seed(db)
    db.commit()
    campaign.status = CampaignStatus.PUBLISHED
    db.commit()
    builder = RepresentationBuilder(db, FakeEncoder())
    report = builder.rebuild_campaigns()
    assert report.built == [campaign.id] and report.unchanged == []
    assert builder.rebuild_campaigns().unchanged == [campaign.id]
    assert builder.rebuild_campaigns(force=True).built == [campaign.id]
    products = builder.rebuild_products()
    assert products.unchanged == [product.id]
    assert "already current" in products.summary


def test_encoder_failure_is_a_representation_error(db: Session) -> None:
    _, _, campaign = seed(db)
    with pytest.raises(RepresentationError, match="CUDA"):
        RepresentationBuilder(db, FailingEncoder()).refresh_campaign(campaign)
    assert db.execute(select(CampaignRepresentation)).first() is None


def test_missing_ml_stack_surfaces_as_encoder_unavailable(db: Session, monkeypatch) -> None:
    import app.services.campaign_representation as module

    def no_encoder():
        raise EncoderUnavailableError("sentence-transformers is not installed")

    monkeypatch.setattr(module, "get_encoder", no_encoder)
    _, _, campaign = seed(db)
    with pytest.raises(EncoderUnavailableError):
        RepresentationBuilder(db).refresh_campaign(campaign)
