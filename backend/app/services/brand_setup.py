"""Brand setup rules: step order, where "Save and continue" leads, completeness and pre-fill.

Pure functions over plain values, so the rules are unit-tested without a database. The
frontend mirror is frontend/src/features/brands/setup/brandSetupFlow.ts; change both together.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.schemas.brand import BrandSetupSection, BrandSetupStep
from app.schemas.creator import SectionStatus

STEP_ORDER: list[BrandSetupStep] = [
    BrandSetupStep.CONNECT_ACCOUNTS,
    BrandSetupStep.WHAT_WE_FOUND,
    BrandSetupStep.COMPANY,
    BrandSetupStep.PRODUCTS,
    BrandSetupStep.COMPLETE,
]

# Share of the profile each section is worth. Sums to 1. Campaigns don't count.
SECTION_WEIGHTS: dict[BrandSetupSection, float] = {
    BrandSetupSection.CONNECT: 0.15,
    BrandSetupSection.COMPANY: 0.5,
    BrandSetupSection.PRODUCTS: 0.35,
}

# Sections that must be done before the profile is complete and campaigns open. A brand may
# skip connecting accounts (V8: "a brand that skips connecting can still publish").
REQUIRED_SECTIONS = (BrandSetupSection.COMPANY, BrandSetupSection.PRODUCTS)

# Company fields a complete profile needs: exactly the ones D03 requires.
COMPANY_REQUIRED_FIELDS = ("brand_name", "industry", "city", "contact_name", "contact_email")

PUBLISH_THRESHOLD = 0.6

# Fields a connected account can fill in, and the order accounts are trusted in (D02).
PREFILL_FIELDS = ("brand_name", "logo_uri", "description", "website_url", "country_code")
PREFILL_ORDER = ("INSTAGRAM", "YOUTUBE", "BLUESKY")
# field_sources value for a field the brand typed: never overwritten by an account.
BRAND_SOURCE = "BRAND"


def _is_skipped(step: BrandSetupStep, *, has_accounts: bool) -> bool:
    """ "What we found" only makes sense when an account was read."""
    return step == BrandSetupStep.WHAT_WE_FOUND and not has_accounts


def next_step(step: BrandSetupStep, *, has_accounts: bool) -> BrandSetupStep | None:
    """Where "Save and continue" leads from ``step``. ``None`` after the last screen."""
    index = STEP_ORDER.index(step)
    for candidate in STEP_ORDER[index + 1 :]:
        if not _is_skipped(candidate, has_accounts=has_accounts):
            return candidate
    return None


def advance(
    current: BrandSetupStep, saved: BrandSetupStep, *, has_accounts: bool
) -> BrandSetupStep:
    """The step to resume at after ``saved`` was saved. Never moves backwards."""
    following = next_step(saved, has_accounts=has_accounts) or BrandSetupStep.COMPLETE
    if STEP_ORDER.index(following) > STEP_ORDER.index(current):
        return following
    return current


def parse_step(value: str | None) -> BrandSetupStep:
    """A stored step, or the end of setup for a value this version doesn't know."""
    try:
        return BrandSetupStep(value) if value else BrandSetupStep.CONNECT_ACCOUNTS
    except ValueError:
        return BrandSetupStep.COMPLETE


@dataclass(frozen=True)
class BrandFacts:
    """What completeness is computed from. Built by the brand service."""

    completed_steps: frozenset[BrandSetupStep] = frozenset()
    has_accounts: bool = False
    company_values: dict[str, str | None] = field(default_factory=dict)
    active_products: int = 0
    documents: int = 0


@dataclass(frozen=True)
class BrandCompleteness:
    score: float
    sections: dict[BrandSetupSection, SectionStatus] = field(default_factory=dict)

    @property
    def can_publish(self) -> bool:
        return self.score >= PUBLISH_THRESHOLD

    @property
    def is_complete(self) -> bool:
        """Every required section done: the brand can create campaigns."""
        return all(self.sections.get(s) == SectionStatus.DONE for s in REQUIRED_SECTIONS)


def missing_company_fields(values: dict[str, str | None]) -> list[str]:
    return [name for name in COMPANY_REQUIRED_FIELDS if not (values.get(name) or "").strip()]


def _status(done: bool, started: bool) -> SectionStatus:
    if done:
        return SectionStatus.DONE
    return SectionStatus.IN_PROGRESS if started else SectionStatus.NOT_STARTED


def compute_completeness(facts: BrandFacts) -> BrandCompleteness:
    """Done sections count fully, sections in progress count half."""
    company_filled = not missing_company_fields(facts.company_values)
    company_started = any(
        (facts.company_values.get(n) or "").strip() for n in COMPANY_REQUIRED_FIELDS
    )
    statuses = {
        BrandSetupSection.CONNECT: _status(facts.has_accounts, False),
        BrandSetupSection.COMPANY: _status(
            company_filled and BrandSetupStep.COMPANY in facts.completed_steps, company_started
        ),
        BrandSetupSection.PRODUCTS: _status(
            facts.active_products > 0 and BrandSetupStep.PRODUCTS in facts.completed_steps,
            facts.active_products > 0 or facts.documents > 0,
        ),
    }
    credit = {SectionStatus.DONE: 1.0, SectionStatus.IN_PROGRESS: 0.5, SectionStatus.NOT_STARTED: 0}
    score = sum(SECTION_WEIGHTS[section] * credit[status] for section, status in statuses.items())
    return BrandCompleteness(score=round(score, 3), sections=statuses)


def prefill(
    current: dict[str, str | None],
    sources: dict[str, str],
    platform: str,
    found: dict[str, str | None],
) -> tuple[dict[str, str], dict[str, str]]:
    """Which brand fields an account's data may fill in.

    Only empty fields are filled, or fields an account of lower priority filled; a field the
    brand typed (source BRAND) is never overwritten. Returns (values to set, new sources).
    """
    rank = {name: index for index, name in enumerate(PREFILL_ORDER)}
    updates: dict[str, str] = {}
    new_sources = dict(sources)
    for name in PREFILL_FIELDS:
        value = (found.get(name) or "").strip()
        if not value:
            continue
        source = sources.get(name)
        if source == BRAND_SOURCE:
            continue
        has_value = bool((current.get(name) or "").strip())
        if has_value:
            if source is None:
                # A value with no source was typed at sign-up (the brand name) — keep it. Only
                # country_code holds a default ('IN') an account may replace.
                if name != "country_code":
                    continue
            elif not (source in rank and rank[platform] < rank[source]):
                # Filled by an account of the same or higher priority.
                continue
        updates[name] = value
        new_sources[name] = platform
    return updates, new_sources
