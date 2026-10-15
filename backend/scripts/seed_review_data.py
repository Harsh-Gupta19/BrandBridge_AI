"""Seed the brand review accounts into a LOCAL database (gate 1 review).

    cd backend
    DATABASE_URL=postgresql+psycopg://brandbridge:brandbridge@localhost:5432/brandbridge \
        python -m scripts.seed_review_data

Refuses any host but localhost / 127.0.0.1: this is review data, not for Supabase.
Safe to run again: accounts that already exist are left as they are.

Everything goes through the real services (AuthService, BrandService, CampaignService), so
pre-fill, completeness and the brief reader work exactly as they do from the screens. The
connected accounts are finished social_connections rows, saved the way the D01 screen saves
them; no platform is called. Password for every account: BrandTest2026.

- brand.noaccount@example.com  registered only: brand setup starts empty.
- brand.connected@example.com  Instagram and YouTube (@greenleaf.snacks) connected; setup
                               resumes at D02 "What we found".
- brand.live@example.com       Aurum Foods: published, three products, four campaigns
                               (two live, one waiting to be checked, one closed).

Also fills competitor_registry with the seven entries the frontend mock uses.
"""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

import app.models  # noqa: F401  (registers every mapper)
from app.adapters.brand.brand_account_adapter import BrandAccountProfile
from app.core.config import settings
from app.database.session import SessionLocal
from app.models.campaign import Campaign
from app.models.competitor_registry import CompetitorRegistry
from app.models.enums import CampaignStatus, InitiatedBy, Platform, UserRole
from app.models.social_connection import SocialConnection
from app.models.user import User
from app.schemas.auth import BrandRegistrationProfile
from app.schemas.brand import BrandProfileWrite
from app.schemas.campaign import CampaignCheck, CampaignStep, CampaignWrite, RequirementsFields
from app.services.auth_service import AuthService
from app.services.brand import BrandService
from app.services.campaign import CampaignService

PASSWORD = "BrandTest2026"
LOCAL_HOSTS = {"localhost", "127.0.0.1"}

COMPETITORS = [
    ("Haldiram Snacks", "Haldiram's", None, ["haldirams", "haldiram"]),
    ("PepsiCo India", "Lay's", "Chips", ["lays", "lay's"]),
    ("PepsiCo India", "Kurkure", None, ["kurkure"]),
    ("ITC", "Bingo!", None, ["bingo"]),
    ("Guiltfree Industries", "Too Yumm!", None, ["too yumm", "tooyumm"]),
    ("Wholsum Foods", "Slurrp Farm", "Millet snacks", ["slurrp", "slurrp farm"]),
    ("Sproutlife Foods", "Yoga Bar", None, ["yogabar", "yoga bar"]),
]

COMPANY = {
    "industry": "food_beverage",
    "city": "Mumbai, Maharashtra",
    "contact_name": "Aarav Mehta",
    "contact_email": "aarav@aurumfoods.in",
}
PRODUCTS = [
    {"name": "Aurum Gifting Box", "category": "snacks", "price_inr": 1299},
    {"name": "Millet Munchies — Ragi Chips", "category": "snacks", "price_inr": 99},
    {"name": "Jowar Puffs", "category": "snacks", "price_inr": 79},
]
YEAR = date.today().year
CAMPAIGNS = [
    {
        "title": "Millet Munchies — Diwali",
        "product": "Aurum Gifting Box",
        "brief": (
            "We're launching our Diwali gifting box. Looking for Maharashtra food creators who "
            "can do one Reel plus a couple of Stories, 12–26 Oct. Budget around 3 lakh total, "
            "max 18k per creator. Must be honest about health — no miracle claims. Marathi or "
            "Hindi preferred. 30 days exclusivity against other millet brands."
        ),
        "status": CampaignStatus.PUBLISHED,
        "dates": (date(YEAR, 10, 12), date(YEAR, 10, 26)),
        "budget_max": 300_000,
        "days_ago": 1,
    },
    {
        "title": "Ragi chips — always on",
        "product": "Millet Munchies — Ragi Chips",
        "brief": (
            "An always-on programme for our ragi chips: food and fitness creators across India "
            "post one Reel a month showing the chips in a real snack moment. Max 12k per "
            "creator. English or Hindi. No miracle claims."
        ),
        "status": CampaignStatus.PUBLISHED,
        "dates": (date(YEAR, 8, 1), None),
        "budget_max": 60_000,
        "days_ago": 4,
    },
    {
        "title": "Jowar relaunch",
        "product": "Jowar Puffs",
        "brief": (
            "Relaunching Jowar Puffs with a new recipe. We want Pune and Mumbai creators, "
            "ideally parents, to show it as an after-school snack. Budget 1.2 lakh. Stories and "
            "a Reel each."
        ),
        "status": CampaignStatus.PARSED,
        "dates": None,
        "budget_max": 120_000,
        "days_ago": 6,
    },
    {
        "title": "Monsoon snack box",
        "product": "Millet Munchies — Ragi Chips",
        "brief": (
            "Monsoon snack box for Mumbai food creators, one Reel each, 1–20 August. Budget "
            "80k, max 10k per creator. English or Marathi."
        ),
        "status": CampaignStatus.CLOSED,
        "dates": (date(YEAR, 8, 1), date(YEAR, 8, 20)),
        "budget_max": 80_000,
        "days_ago": 50,
    },
]


def _refuse_remote() -> None:
    host = make_url(settings.database_url).host
    if host not in LOCAL_HOSTS:
        sys.exit(f"Refusing to seed {host!r}: review data goes into a local database only.")


def _register(db: Session, email: str, brand_name: str) -> User | None:
    if db.execute(select(User).where(User.email == email)).scalar_one_or_none():
        print(f"  {email}: already there, left as it is")
        return None
    return AuthService(db).register(
        email=email,
        password=PASSWORD,
        roles=[UserRole.BRAND],
        brand_profile=BrandRegistrationProfile(brand_name=brand_name),
    )


def _finished_connection(
    db: Session, user: User, platform: Platform, account: BrandAccountProfile
) -> UUID:
    """A brand connection the worker has finished reading (stage DONE), ready to be saved."""
    connection = SocialConnection(
        user_id=user.id,
        profile_kind=InitiatedBy.BRAND.value,
        platform=platform,
        mode="OAUTH",
        stage="DONE",
        handle=account.handle,
        external_account_id=account.external_account_id,
        progress=100,
        posts_read=0,
        posts_total=0,
        preview={
            "handle": account.handle,
            "display_name": account.display_name,
            "profile_image_url": account.picture_url,
            "followers": account.followers,
        },
        payload=account.to_payload(),
    )
    db.add(connection)
    db.commit()
    return connection.id


def _connect(db: Session, user: User, handle: str, name: str, followers: tuple[int, int]) -> str:
    """Connect Instagram and YouTube on D01; returns the brand profile id."""
    slug = handle.replace(".", "")
    accounts = [
        (
            Platform.INSTAGRAM,
            BrandAccountProfile(
                platform=Platform.INSTAGRAM.value,
                external_account_id=f"review-ig-{slug}",
                handle=handle,
                display_name=name,
                description=f"{name}: millet snacks made in Mumbai.",
                website_url=f"https://{slug}.in",
                followers=followers[0],
                total_content=240,
                profile_url=f"https://www.instagram.com/{handle}/",
                account_type="BUSINESS",
            ),
        ),
        (
            Platform.YOUTUBE,
            BrandAccountProfile(
                platform=Platform.YOUTUBE.value,
                external_account_id=f"review-yt-{slug}",
                handle=handle,
                display_name=name,
                description=f"Recipes and snack ideas from {name}.",
                country_code="IN",
                followers=followers[1],
                total_content=85,
                profile_url=f"https://www.youtube.com/@{slug}",
            ),
        ),
    ]
    ids = [_finished_connection(db, user, platform, account) for platform, account in accounts]
    profile = BrandService(db).create(
        user,
        BrandProfileWrite.model_validate(
            {
                "setup_step": "CONNECT_ACCOUNTS",
                "social_accounts": [{"connection_id": str(i)} for i in ids],
            }
        ),
    )[0]
    return str(profile.id)


def seed_competitors(db: Session) -> None:
    if db.execute(select(CompetitorRegistry.id).limit(1)).first():
        print("  competitor_registry: already filled")
        return
    db.add_all(
        CompetitorRegistry(parent_entity=parent, brand=brand, product_line=line, aliases=aliases)
        for parent, brand, line, aliases in COMPETITORS
    )
    db.commit()
    print(f"  competitor_registry: {len(COMPETITORS)} entries")


def seed_no_account(db: Session) -> None:
    if _register(db, "brand.noaccount@example.com", "Fresh Start Foods"):
        print("  brand.noaccount@example.com: registered (setup not started)")


def seed_connected(db: Session) -> None:
    user = _register(db, "brand.connected@example.com", "Greenleaf Snacks")
    if user is None:
        return
    _connect(db, user, "greenleaf.snacks", "Greenleaf Snacks", (18_200, 12_400))
    print("  brand.connected@example.com: Instagram + YouTube connected, resumes at D02")


def _save(service: BrandService, user: User, brand_id: str, body: dict) -> dict:
    return service.update(user, UUID(brand_id), BrandProfileWrite.model_validate(body)).model_dump()


def seed_live(db: Session) -> None:
    user = _register(db, "brand.live@example.com", "Aurum Foods")
    if user is None:
        return
    brand_id = _connect(db, user, "aurum.foods", "Aurum Foods", (84_200, 46_200))
    brands = BrandService(db)
    _save(brands, user, brand_id, {"setup_step": "WHAT_WE_FOUND"})
    _save(brands, user, brand_id, {"setup_step": "COMPANY", "profile": COMPANY})
    products = _save(brands, user, brand_id, {"setup_step": "PRODUCTS", "products": PRODUCTS})
    _save(brands, user, brand_id, {"setup_step": "COMPLETE", "draft": True, "publish": True})
    product_ids = {p["name"]: str(p["id"]) for p in products["products"]}

    campaigns = CampaignService(db)
    now = datetime.now(UTC)
    for seed in CAMPAIGNS:
        describe = {
            "title": seed["title"],
            "product_id": product_ids[seed["product"]],
            "raw_brief": seed["brief"],
            "preferred_platforms": [],
            "content_formats": [],
        }
        campaign = campaigns.create(
            user, CampaignWrite.model_validate({"step": "DESCRIBE", "describe": describe})
        )
        campaign = campaigns.update(
            user,
            campaign.id,
            CampaignWrite.model_validate(
                {"step": "DESCRIBE", "describe": describe, "read_brief": True}
            ),
        )
        if seed["status"] != CampaignStatus.PARSED:
            # The brand checked the reading on D08 (keeping the seed's dates and budget) and
            # published on D09.
            starts_on, ends_on = seed["dates"] or (campaign.starts_on, campaign.ends_on)
            check = CampaignCheck(
                title=campaign.title,
                objective=campaign.objective,
                budget_min=campaign.budget_min,
                budget_max=seed["budget_max"],
                starts_on=starts_on,
                ends_on=ends_on,
                requirements=RequirementsFields.model_validate(
                    campaign.requirements.model_dump(exclude={"confirmed_at"}, mode="json")
                ),
                is_discoverable=True,
            )
            campaigns.update(
                user,
                campaign.id,
                CampaignWrite(step=CampaignStep.CHECK_BRIEF, check=check),
            )
            campaigns.update(
                user, campaign.id, CampaignWrite(step=CampaignStep.SHORTLIST, publish=True)
            )

        # Back-date it, and close the finished one (closing has no screen yet).
        row = db.get(Campaign, campaign.id)
        assert row is not None
        when = now - timedelta(days=seed["days_ago"])
        if seed["status"] == CampaignStatus.CLOSED:
            row.status = CampaignStatus.CLOSED
        row.parsed_at = when
        if row.confirmed_at:
            row.confirmed_at = when
            row.published_at = when
        row.updated_at = when
        db.commit()
    print(f"  brand.live@example.com: Aurum Foods published, {len(CAMPAIGNS)} campaigns")


def main() -> None:
    _refuse_remote()
    print(f"Seeding review data into {make_url(settings.database_url).render_as_string()}")
    with SessionLocal() as db:
        seed_competitors(db)
        seed_no_account(db)
        seed_connected(db)
        seed_live(db)
    print(f"Done. Password for every account: {PASSWORD}")


if __name__ == "__main__":
    main()
