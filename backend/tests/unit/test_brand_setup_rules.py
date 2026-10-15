"""Brand setup rules (app/services/brand_setup.py), mirrored by the frontend's brandSetupFlow.ts."""

from app.schemas.brand import BrandSetupSection, BrandSetupStep
from app.schemas.creator import SectionStatus
from app.services import brand_setup
from app.services.brand_setup import BrandFacts, compute_completeness

COMPANY = {
    "brand_name": "Aurum Foods",
    "industry": "food_beverage",
    "city": "Mumbai",
    "contact_name": "Aarav",
    "contact_email": "aarav@aurumfoods.in",
}


def test_what_we_found_is_skipped_without_accounts():
    assert (
        brand_setup.next_step(BrandSetupStep.CONNECT_ACCOUNTS, has_accounts=False)
        == BrandSetupStep.COMPANY
    )
    assert (
        brand_setup.next_step(BrandSetupStep.CONNECT_ACCOUNTS, has_accounts=True)
        == BrandSetupStep.WHAT_WE_FOUND
    )
    assert (
        brand_setup.next_step(BrandSetupStep.PRODUCTS, has_accounts=False)
        == BrandSetupStep.COMPLETE
    )


def test_setup_never_moves_backwards_and_unknown_steps_resume_at_the_end():
    assert (
        brand_setup.advance(BrandSetupStep.PRODUCTS, BrandSetupStep.COMPANY, has_accounts=True)
        == BrandSetupStep.PRODUCTS
    )
    assert brand_setup.parse_step("FIRST_CAMPAIGN") == BrandSetupStep.COMPLETE
    assert brand_setup.parse_step(None) == BrandSetupStep.CONNECT_ACCOUNTS


def test_completeness_weights_and_required_sections():
    nothing = compute_completeness(BrandFacts())
    assert nothing.score == 0
    assert not nothing.is_complete

    company_done = compute_completeness(
        BrandFacts(completed_steps=frozenset({BrandSetupStep.COMPANY}), company_values=COMPANY)
    )
    assert company_done.sections[BrandSetupSection.COMPANY] == SectionStatus.DONE
    assert company_done.score == 0.5

    complete = compute_completeness(
        BrandFacts(
            completed_steps=frozenset({BrandSetupStep.COMPANY, BrandSetupStep.PRODUCTS}),
            company_values=COMPANY,
            active_products=1,
        )
    )
    # Connecting is optional: Company 50 % + Products 35 % is a complete, publishable profile.
    assert complete.score == 0.85
    assert complete.is_complete and complete.can_publish


def test_company_needs_every_required_field_and_the_step_saved():
    missing_contact = {**COMPANY, "contact_name": " "}
    assert brand_setup.missing_company_fields(missing_contact) == ["contact_name"]
    partial = compute_completeness(
        BrandFacts(
            completed_steps=frozenset({BrandSetupStep.COMPANY}), company_values=missing_contact
        )
    )
    assert partial.sections[BrandSetupSection.COMPANY] == SectionStatus.IN_PROGRESS
    unsaved = compute_completeness(BrandFacts(company_values=COMPANY))
    assert unsaved.sections[BrandSetupSection.COMPANY] == SectionStatus.IN_PROGRESS


def test_prefill_fills_empty_fields_in_priority_order_and_keeps_what_the_brand_typed():
    current = {"brand_name": "Aurum Foods", "description": None, "country_code": "IN"}
    # YouTube first: fills the empty description and replaces the default country.
    updates, sources = brand_setup.prefill(
        current,
        {},
        "YOUTUBE",
        {"brand_name": "Aurum", "description": "From YT", "country_code": "IN"},
    )
    assert updates == {"description": "From YT", "country_code": "IN"}
    assert sources == {"description": "YOUTUBE", "country_code": "YOUTUBE"}

    # Instagram outranks YouTube, so it replaces YouTube's description.
    current["description"] = "From YT"
    updates, sources = brand_setup.prefill(
        current, sources, "INSTAGRAM", {"description": "From IG"}
    )
    assert updates == {"description": "From IG"} and sources["description"] == "INSTAGRAM"

    # Bluesky ranks lower: nothing changes. A typed field (BRAND) is never overwritten.
    current["description"] = "From IG"
    assert brand_setup.prefill(current, sources, "BLUESKY", {"description": "From BS"})[0] == {}
    typed = {**sources, "description": "BRAND"}
    assert brand_setup.prefill(current, typed, "INSTAGRAM", {"description": "Again"})[0] == {}
