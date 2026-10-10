"""Creator setup rules: step order, where "Save and continue" leads, and completeness.

Pure functions over plain values, so the rules are unit-tested without a database. The
frontend mirror is frontend/src/features/creators/setup/setupFlow.ts.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.schemas.creator import (
    CreatorSetupSection,
    CreatorSetupStep,
    SectionStatus,
)

STEP_ORDER: list[CreatorSetupStep] = [
    CreatorSetupStep.CONNECT_ACCOUNTS,
    CreatorSetupStep.FIRST_SYNC,
    CreatorSetupStep.BASICS,
    CreatorSetupStep.CONTENT,
    CreatorSetupStep.RATES_AVAILABILITY,
    CreatorSetupStep.VALUES,
    CreatorSetupStep.REVIEW,
]

# Share of the whole profile each section is worth. Sums to 1.
SECTION_WEIGHTS: dict[CreatorSetupSection, float] = {
    CreatorSetupSection.CONNECT: 0.2,
    CreatorSetupSection.PROFILE: 0.3,
    CreatorSetupSection.RATES: 0.3,
    CreatorSetupSection.VALUES: 0.2,
}

# A profile can be published at or above this score.
PUBLISH_THRESHOLD = 0.6


def _is_skipped(step: CreatorSetupStep, *, has_accounts: bool) -> bool:
    """First Sync only makes sense when an account was read; a manual profile skips it."""
    return step == CreatorSetupStep.FIRST_SYNC and not has_accounts


def next_step(step: CreatorSetupStep, *, has_accounts: bool) -> CreatorSetupStep | None:
    """Where "Save and continue" leads from ``step``. ``None`` after the last screen."""
    index = STEP_ORDER.index(step)
    for candidate in STEP_ORDER[index + 1 :]:
        if not _is_skipped(candidate, has_accounts=has_accounts):
            return candidate
    return None


def advance(
    current: CreatorSetupStep,
    saved: CreatorSetupStep,
    *,
    has_accounts: bool,
) -> CreatorSetupStep:
    """The step to resume at after ``saved`` was saved. Never moves a creator backwards, so
    going back to fix an earlier screen keeps their place."""
    following = next_step(saved, has_accounts=has_accounts) or CreatorSetupStep.REVIEW
    if STEP_ORDER.index(following) > STEP_ORDER.index(current):
        return following
    return current


@dataclass(frozen=True)
class CompletenessFacts:
    """What completeness is computed from. Built by the creator service."""

    completed_steps: frozenset[CreatorSetupStep] = frozenset()
    has_accounts: bool = False
    display_name: str = ""
    headline: str | None = None
    city: str | None = None
    languages: tuple[str, ...] = ()
    categories: tuple[str, ...] = ()
    content_formats: tuple[str, ...] = ()
    custom_formats: tuple[str, ...] = ()
    has_priced_rate: bool = False
    min_rate_inr: float | None = None
    max_campaigns_month: int | None = None
    responds_within_hours: int | None = None
    collaboration_types: tuple[str, ...] = ()
    excluded_categories: tuple[str, ...] = ()
    values_statement: str | None = None


@dataclass(frozen=True)
class Completeness:
    score: float
    sections: dict[CreatorSetupSection, SectionStatus] = field(default_factory=dict)

    @property
    def can_publish(self) -> bool:
        return self.score >= PUBLISH_THRESHOLD


def _status(done: bool, started: bool) -> SectionStatus:
    if done:
        return SectionStatus.DONE
    return SectionStatus.IN_PROGRESS if started else SectionStatus.NOT_STARTED


def compute_completeness(facts: CompletenessFacts) -> Completeness:
    """Done sections count fully, sections in progress count half."""
    basics = bool(facts.display_name.strip() and facts.headline and facts.city and facts.languages)
    content = bool(facts.categories and (facts.content_formats or facts.custom_formats))
    limits = (
        facts.min_rate_inr is not None
        and facts.max_campaigns_month is not None
        and facts.responds_within_hours is not None
        and bool(facts.collaboration_types)
    )
    statuses = {
        CreatorSetupSection.CONNECT: _status(facts.has_accounts, False),
        CreatorSetupSection.PROFILE: _status(basics and content, basics or content),
        # Prices only matter for paid work; barter or gifting alone needs just the limits.
        CreatorSetupSection.RATES: _status(
            limits and (facts.has_priced_rate or "PAID" not in facts.collaboration_types),
            facts.has_priced_rate or limits,
        ),
        CreatorSetupSection.VALUES: _status(
            CreatorSetupStep.VALUES in facts.completed_steps,
            bool(facts.excluded_categories or facts.values_statement),
        ),
    }
    credit = {SectionStatus.DONE: 1.0, SectionStatus.IN_PROGRESS: 0.5, SectionStatus.NOT_STARTED: 0}
    score = sum(SECTION_WEIGHTS[section] * credit[status] for section, status in statuses.items())
    return Completeness(score=round(score, 3), sections=statuses)
