"""A brand or campaign save re-encodes its own search vectors (app/services/search_refresh.py)."""

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.brand_product import BrandProduct
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.search_representation import BrandRepresentation, CampaignRepresentation
from app.schemas.search import SearchRequest
from app.services import search_refresh
from app.services.search import SearchIndexUnavailable, SearchService
from tests.unit.test_global_search import FakeEncoder, db  # noqa: F401 - the shared fixture


@pytest.fixture()
def encoder(monkeypatch):
    fake = FakeEncoder()
    monkeypatch.setattr(settings, "search_refresh_on_save", True)
    monkeypatch.setattr(search_refresh, "_encoder", lambda: fake)
    return fake


def _current(db, model, column, entity_id):  # noqa: F811 - db is the fixture
    db.expire_all()
    return db.scalar(select(model).where(column == entity_id, model.is_current.is_(True)))


def test_saving_a_product_description_refreshes_the_brand_and_its_campaigns(db, encoder):  # noqa: F811
    brand = db.scalar(select(BrandProfile).where(BrandProfile.brand_name == "Protein Kitchen"))
    campaign = db.scalar(select(Campaign).where(Campaign.title == "Protein launch"))
    product = db.scalar(select(BrandProduct).where(BrandProduct.brand_id == brand.id))
    campaign.product_id = product.id
    product.description = "Baked ragi chips for festive gifting"
    db.commit()
    # Stale vectors: brand search refuses until they are refreshed.
    with pytest.raises(SearchIndexUnavailable):
        SearchService(db, encoder).search(SearchRequest(q="protein", kind="brand"))

    search_refresh.refresh_brand(db.get_bind(), brand.id)

    brand_row = _current(db, BrandRepresentation, BrandRepresentation.brand_id, brand.id)
    campaign_row = _current(
        db, CampaignRepresentation, CampaignRepresentation.campaign_id, campaign.id
    )
    assert "Baked ragi chips for festive gifting" in brand_row.source_text
    assert "Baked ragi chips for festive gifting" in campaign_row.source_text
    assert SearchService(db, encoder).search(SearchRequest(q="protein", kind="brand")).items
    # Only these two changed, so only they were encoded; a second refresh encodes nothing.
    assert encoder.encoded == 2
    search_refresh.refresh_brand(db.get_bind(), brand.id)
    assert encoder.encoded == 2


def test_hidden_brands_load_no_model_and_failures_never_raise(db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "search_refresh_on_save", True)

    def no_model():
        raise AssertionError("the model must not load for an entity without a vector")

    monkeypatch.setattr(search_refresh, "_encoder", no_model)
    hidden = db.scalar(select(BrandProfile).where(BrandProfile.brand_name == "Secret Brand"))
    hidden_campaigns = db.scalars(
        select(Campaign.id).where(Campaign.brand_profile_id == hidden.id)).all()
    for campaign_id in hidden_campaigns:  # its campaigns are public, but the brand is not
        search_refresh.refresh_campaign(db.get_bind(), campaign_id)
    search_refresh.refresh_brand(db.get_bind(), hidden.id)

    def broken():
        raise RuntimeError("encoder exploded")

    monkeypatch.setattr(search_refresh, "_encoder", broken)
    brand = db.scalar(select(BrandProfile).where(BrandProfile.brand_name == "Protein Kitchen"))
    brand.description = "changed"
    db.commit()
    search_refresh.refresh_brand(db.get_bind(), brand.id)  # logged, not raised


def test_switched_off_does_nothing(db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "search_refresh_on_save", False)
    monkeypatch.setattr(search_refresh, "_encoder", lambda: pytest.fail("must not encode"))
    brand = db.scalar(select(BrandProfile).where(BrandProfile.brand_name == "Protein Kitchen"))
    search_refresh.refresh_brand(db.get_bind(), brand.id)


def test_saving_a_creator_profile_refreshes_the_creator_vector(db, encoder):  # noqa: F811
    from app.models.creator_profile import CreatorProfile
    from app.models.creator_representation import CreatorRepresentation

    shown = db.scalar(select(CreatorProfile).where(CreatorProfile.display_name == "Recipe Creator"))
    hidden = db.scalar(select(CreatorProfile).where(CreatorProfile.display_name == "Hidden Creator"))
    shown.bio = "Millet breakfast bowls every Sunday"
    db.commit()
    before = encoder.encoded

    search_refresh.refresh_creator(db.get_bind(), shown.id)

    row = _current(db, CreatorRepresentation, CreatorRepresentation.creator_id, shown.id)
    assert "Millet breakfast bowls every Sunday" in row.source_text
    assert encoder.encoded == before + 1
    # A creator who is not discoverable has no vector: nothing is encoded.
    search_refresh.refresh_creator(db.get_bind(), hidden.id)
    assert encoder.encoded == before + 1
    assert _current(db, CreatorRepresentation, CreatorRepresentation.creator_id, hidden.id) is None
