"""0019_active_role on PostgreSQL: the stored role, the check constraint and down / up.

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.config import Config
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models import BrandProfile, User
from app.models.creator_profile import CreatorProfile
from app.models.enums import UserRole
from app.models.user_role import UserRoleRow
from app.repositories.user_repository import UserRepository
from app.services.profile_summary import ProfileSummaryService, RoleNotHeldError
from tests.integration import test_content_intelligence_cli_pg as base
from tests.support.migrate import downgrade_in_transaction, upgrade_in_transaction

engine = base.engine
db = base.db
BACKEND = base.BACKEND


def _user(db, *roles: UserRole, creator=False, brand=False) -> User:
    user = User(
        id=uuid4(),
        email=f"{uuid4().hex}@example.com",
        hashed_password="x",
        roles=[UserRoleRow(role=role) for role in roles],
    )
    db.add(user)
    db.flush()
    if creator:
        db.add(CreatorProfile(id=uuid4(), user_id=user.id, display_name="Priya Raman",
                              status="DRAFT"))
    if brand:
        db.add(BrandProfile(id=uuid4(), user_id=user.id, brand_name=f"Aurum {uuid4().hex[:6]}",
                            status="DRAFT"))  # setup started
    db.flush()
    return user


def _column_exists(db) -> bool:
    return bool(
        db.scalar(
            sa.text(
                "SELECT count(*) FROM information_schema.columns WHERE table_schema = "
                "current_schema() AND table_name = 'users' AND column_name = 'active_role'"
            )
        )
    )


def test_stored_role_survives_a_new_session(db):
    user = _user(db, UserRole.CREATOR, UserRole.BRAND, creator=True, brand=True)
    me = ProfileSummaryService(db).set_active_role(user, UserRole.BRAND)
    assert me.active_role == UserRole.BRAND
    assert [p.role for p in me.profiles] == [UserRole.CREATOR, UserRole.BRAND]
    assert all(p.profile_id is not None for p in me.profiles)

    with Session(bind=db.connection(), join_transaction_mode="create_savepoint") as fresh:
        again = UserRepository(fresh).get_by_id(user.id)
        assert again is not None and again.active_role == "BRAND"
        assert ProfileSummaryService(fresh).me(again).active_role == UserRole.BRAND


def test_set_active_role_refuses_a_role_not_held(db):
    user = _user(db, UserRole.CREATOR)
    with pytest.raises(RoleNotHeldError):
        ProfileSummaryService(db).set_active_role(user, UserRole.BRAND)
    db.refresh(user)
    assert user.active_role is None


@pytest.mark.parametrize("value", ["ADMIN", "creator", "OTHER"])
def test_check_constraint_rejects_other_values(db, value):
    user = _user(db, UserRole.ADMIN)
    with pytest.raises(DBAPIError, match="ck_users_active_role"), db.begin_nested():
        db.execute(sa.text("UPDATE users SET active_role = :v WHERE id = :id"),
                   {"v": value, "id": user.id})
    for ok in ("CREATOR", "BRAND", None):
        db.execute(sa.text("UPDATE users SET active_role = :v WHERE id = :id"),
                   {"v": ok, "id": user.id})


def test_downgrade_drops_only_the_column_then_round_trips(db):
    user = _user(db, UserRole.CREATOR, UserRole.BRAND)
    db.execute(sa.text("UPDATE users SET active_role = 'BRAND' WHERE id = :id"), {"id": user.id})
    cfg = Config()
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    cfg.attributes["connection"] = db.connection()
    downgrade_in_transaction(cfg, "0018_matching_inputs")
    assert not _column_exists(db)
    assert db.scalar(sa.text("SELECT count(*) FROM users WHERE id = :id"), {"id": user.id}) == 1
    upgrade_in_transaction(cfg)
    assert _column_exists(db)
    assert db.scalar(sa.text("SELECT active_role FROM users WHERE id = :id"), {"id": user.id}) is None
