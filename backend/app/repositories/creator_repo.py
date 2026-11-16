"""Repository for creator_profiles, creator_preferences, rate_card_items, rate_card_bundles
and creator_availability.

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.creator_availability import CreatorAvailability
from app.models.creator_preference import CreatorPreference
from app.models.creator_profile import CreatorProfile
from app.models.rate_card_bundle import RateCardBundle
from app.models.rate_card_item import RateCardItem


class CreatorRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    # ---- creator_profiles ---------------------------------------------------

    def get(self, creator_id: UUID) -> CreatorProfile | None:
        return self._db.get(CreatorProfile, creator_id)

    def get_by_user(self, user_id: UUID) -> CreatorProfile | None:
        stmt = select(CreatorProfile).where(CreatorProfile.user_id == user_id)
        return self._db.execute(stmt).scalar_one_or_none()

    def add(self, profile: CreatorProfile) -> CreatorProfile:
        self._db.add(profile)
        self._db.flush()
        return profile

    # ---- creator_preferences ------------------------------------------------

    def get_preferences(self, creator_id: UUID) -> CreatorPreference | None:
        return self._db.get(CreatorPreference, creator_id)

    def ensure_preferences(self, creator_id: UUID) -> CreatorPreference:
        preferences = self.get_preferences(creator_id)
        if preferences is None:
            # No collaboration type until the creator picks one; ticking Paid opens the rates.
            preferences = CreatorPreference(creator_id=creator_id, preferred_models=[])
            self._db.add(preferences)
            self._db.flush()
        return preferences

    def list_discoverable(self) -> list[CreatorProfile]:
        """Every creator a campaign may be matched with (eligibility stage 1 search space)."""
        stmt = (
            select(CreatorProfile)
            .where(CreatorProfile.is_discoverable.is_(True))
            .order_by(CreatorProfile.created_at)
        )
        return list(self._db.execute(stmt).scalars())

    def list_profiles(self, creator_ids: Sequence[UUID] | None) -> list[CreatorProfile]:
        """The given creators, or every creator when ``creator_ids`` is None."""
        stmt = select(CreatorProfile).order_by(CreatorProfile.created_at)
        if creator_ids is not None:
            if not creator_ids:
                return []
            stmt = stmt.where(CreatorProfile.id.in_(creator_ids))
        return list(self._db.execute(stmt).scalars())

    def preferences_for(self, creator_ids: Sequence[UUID]) -> dict[UUID, CreatorPreference]:
        if not creator_ids:
            return {}
        stmt = select(CreatorPreference).where(CreatorPreference.creator_id.in_(creator_ids))
        return {row.creator_id: row for row in self._db.execute(stmt).scalars()}

    def active_rates_for(self, creator_ids: Sequence[UUID]) -> dict[UUID, list[RateCardItem]]:
        rates: dict[UUID, list[RateCardItem]] = {}
        if not creator_ids:
            return rates
        stmt = select(RateCardItem).where(
            RateCardItem.creator_id.in_(creator_ids), RateCardItem.active.is_(True)
        )
        for row in self._db.execute(stmt).scalars():
            rates.setdefault(row.creator_id, []).append(row)
        return rates

    def availability_for(
        self, creator_ids: Sequence[UUID]
    ) -> dict[UUID, list[CreatorAvailability]]:
        ranges: dict[UUID, list[CreatorAvailability]] = {}
        if not creator_ids:
            return ranges
        stmt = select(CreatorAvailability).where(CreatorAvailability.creator_id.in_(creator_ids))
        for row in self._db.execute(stmt).scalars():
            ranges.setdefault(row.creator_id, []).append(row)
        return ranges

    # ---- rate_card_items ----------------------------------------------------

    def list_active_rates(self, creator_id: UUID) -> list[RateCardItem]:
        stmt = (
            select(RateCardItem)
            .where(RateCardItem.creator_id == creator_id, RateCardItem.active.is_(True))
            .order_by(RateCardItem.created_at)
        )
        return list(self._db.execute(stmt).scalars())

    def replace_active_rates(self, creator_id: UUID, rows: list[RateCardItem]) -> None:
        """Make ``rows`` the active rate card.

        An unchanged price keeps its row. A changed or removed price is closed
        (active = false, effective_to = today) rather than deleted, so the price history
        stays for matching and negotiation.
        """

        def key(item: RateCardItem) -> tuple:
            return (item.platform, item.content_type, item.label or "")

        def same(old: RateCardItem, new: RateCardItem) -> bool:
            return (
                Decimal(old.rate_amount) == Decimal(new.rate_amount)
                and old.is_negotiable == new.is_negotiable
                and old.usage_days == new.usage_days
                and old.rate_format == new.rate_format
            )

        incoming = {key(row): row for row in rows}
        today = date.today()
        for existing in self.list_active_rates(creator_id):
            replacement = incoming.get(key(existing))
            if replacement is not None and same(existing, replacement):
                incoming.pop(key(existing))
                continue
            existing.active = False
            existing.effective_to = today
        # Close the old rows before inserting, so the partial unique index never sees two.
        self._db.flush()
        for row in incoming.values():
            row.creator_id = creator_id
            self._db.add(row)
        self._db.flush()

    # ---- rate_card_bundles --------------------------------------------------

    def list_bundles(self, creator_id: UUID) -> list[RateCardBundle]:
        stmt = (
            select(RateCardBundle)
            .where(RateCardBundle.creator_id == creator_id)
            .order_by(RateCardBundle.created_at)
        )
        return list(self._db.execute(stmt).scalars())

    def replace_bundles(self, creator_id: UUID, bundles: list[RateCardBundle]) -> None:
        self._db.execute(delete(RateCardBundle).where(RateCardBundle.creator_id == creator_id))
        for bundle in bundles:
            bundle.creator_id = creator_id
            self._db.add(bundle)
        self._db.flush()

    # ---- creator_availability -----------------------------------------------

    def list_availability(self, creator_id: UUID) -> list[CreatorAvailability]:
        stmt = (
            select(CreatorAvailability)
            .where(CreatorAvailability.creator_id == creator_id)
            .order_by(CreatorAvailability.start_date)
        )
        return list(self._db.execute(stmt).scalars())

    def replace_availability(self, creator_id: UUID, ranges: list[CreatorAvailability]) -> None:
        self._db.execute(
            delete(CreatorAvailability).where(CreatorAvailability.creator_id == creator_id)
        )
        for entry in ranges:
            entry.creator_id = creator_id
            self._db.add(entry)
        self._db.flush()
