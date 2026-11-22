"""The frozen creator split: service and CLI on SQLite (creator_profiles.ml_split, 0016)."""

from collections import Counter
from contextlib import contextmanager

import pytest
from sqlalchemy import select

from app.models.creator_profile import CreatorProfile
from app.models.enums import Platform
from app.models.social_metric_snapshot import SocialMetricSnapshot
from app.services.creator_split import CreatorSplitService, SplitAlreadyAssignedError
from scripts import creator_splits as cli
from tests.support.content_db import creator


@pytest.fixture
def db(content_db):
    # The shared content-intelligence SQLite schema has no metric snapshots; the split reads them.
    SocialMetricSnapshot.__table__.create(content_db.get_bind(), checkfirst=True)
    return content_db


def population(db, eligible=20):
    profiles = [creator(db, [f"post {i}"] * (10 + i % 3),
                        Platform.INSTAGRAM if i % 2 else Platform.YOUTUBE)[0]
                for i in range(eligible)]
    too_few, _ = creator(db, ["one of nine"] * 9)
    return profiles, too_few


def deps(db, **overrides):
    seen = {"out": []}

    @contextmanager
    def session(isolation_level=None):
        yield db

    d = cli.Deps(session=session, input=lambda prompt: "", isatty=lambda: True,
                 out=lambda text: seen["out"].append(text))
    for key, value in overrides.items():
        setattr(d, key, value)
    return d, seen


def splits(db):
    return {str(p.id): p.ml_split for p in db.scalars(select(CreatorProfile))}


def test_plan_is_read_only_and_covers_eligible_creators_only(db):
    profiles, too_few = population(db)
    report = CreatorSplitService(db).plan().report()
    assert (report["creators"], report["eligible"], report["not_eligible"]) == (21, 20, 1)
    assert report["counts"] == {"train": 14, "validation": 3, "test": 3}
    assert set(splits(db).values()) == {None}  # nothing written


def test_assign_writes_once_and_new_creators_stay_outside(db):
    profiles, too_few = population(db)
    forced = [str(profiles[0].id)]
    before = {p.id: p.updated_at for p in db.scalars(select(CreatorProfile))}
    report = CreatorSplitService(db).assign(forced)
    assert report["written"] == 20 and report["forced_test"] == 1
    stored = splits(db)
    assert stored[str(profiles[0].id)] == "test" and stored[str(too_few.id)] is None
    assert Counter(v for v in stored.values() if v) == {"train": 14, "validation": 3, "test": 3}
    rows = list(db.scalars(select(CreatorProfile).where(CreatorProfile.ml_split.is_not(None))))
    assert all(r.ml_split_assigned_at is not None for r in rows)
    db.expire_all()
    assert all(p.updated_at == before[p.id] for p in db.scalars(select(CreatorProfile)))

    with pytest.raises(SplitAlreadyAssignedError, match="frozen"):
        CreatorSplitService(db).assign()
    late, _ = creator(db, ["new creator post"] * 40)
    shown = CreatorSplitService(db).show()
    assert shown["counts"] == {"train": 14, "validation": 3, "test": 3}
    assert shown["creators_outside_split"] == 2  # the ineligible one and the late joiner
    assert splits(db)[str(late.id)] is None
    assert CreatorSplitService(db).export("test") == sorted(
        k for k, v in splits(db).items() if v == "test")


def test_cli_dry_run_confirmation_and_refusals(db, tmp_path):
    profiles, _ = population(db)
    ids = tmp_path / "held_out.txt"
    ids.write_text(f"{profiles[1].id}\n{profiles[2].id}\n")

    d, _ = deps(db)
    dry = cli.main(["assign", "--force-test-file", str(ids)], d)
    assert dry["applied"] is False and dry["force_test_ids"] == 2 and dry["forced_test"] == 2
    assert set(splits(db).values()) == {None}

    no_tty, _ = deps(db, isatty=lambda: False)
    assert "interactive terminal" in cli.main(["assign", "--apply"], no_tty)["refused"]
    wrong, _ = deps(db, input=lambda prompt: "yes")
    assert "did not match" in cli.main(["assign", "--apply"], wrong)["refused"]
    assert set(splits(db).values()) == {None}

    right, _ = deps(db, input=lambda prompt: prompt.split("'")[1])
    done = cli.main(["assign", "--force-test-file", str(ids), "--apply"], right)
    assert done["applied"] is True and done["written"] == 20
    assert splits(db)[str(profiles[1].id)] == splits(db)[str(profiles[2].id)] == "test"
    again = cli.main(["assign", "--apply"], right)
    assert "frozen" in again["refused"]

    out = tmp_path / "train.txt"
    exported = cli.main(["export", "--split", "train", "--output", str(out)], d)
    assert exported["creators"] == 14 and len(out.read_text().split()) == 14

    reset = cli.main(["reset", "--apply"], right)
    assert reset == {"assigned": 20, "cleared": 20}
    assert set(splits(db).values()) == {None}


def test_cli_never_prints_the_database_url(db, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:hidden-pw@db.example/x")
    population(db, eligible=10)
    d, seen = deps(db)
    cli.main(["analyze"], d)
    assert "hidden-pw" not in "".join(seen["out"])
