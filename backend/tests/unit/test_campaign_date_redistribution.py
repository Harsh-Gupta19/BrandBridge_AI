"""Task D: redistribute seeded campaign dates (scheme B), brief date shifting, apply / undo."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.database.base import Base
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.creator_profile import CreatorProfile
from app.models.document import Document
from app.models.enums import CampaignStatus, DataProvenance, InitiatedBy, ProposalStatus
from app.models.proposal import Proposal
from app.models.user import User
from app.repositories.campaign_dates_repo import CampaignDatesRepository
from app.services.campaign_date_redistribution import (
    END_CAP,
    FIRST_START,
    LAST_START,
    MIN_WINDOW_DAYS,
    CampaignDateRedistribution,
    CampaignDates,
    PlanChangedError,
    UndoMismatchError,
    fmt,
    plan,
    running_per_week,
    shift_text,
)
from scripts.ops import redistribute_campaign_dates as script


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(_type, _compiler, **_kw) -> str:
    return "JSON"


SEED = uuid5(NAMESPACE_URL, "brandbridge-seed")


def seeded() -> UUID:
    return uuid5(SEED, uuid4().hex)


BRIEF = ("Campaign: Leather sneakers\n- The product ships free by 16 Sep 2026\n"
         "Timeline: drafts on BrandBridge by 23 Sep 2026 (1 revision round); "
         "go-live 24 Sep 2026 – 28 Nov 2026; insights screenshot within 7 days\n"
         "Hard rules: must attend in person in Manali on 24 Sep 2026; Diwali 2026 edit")


# ---- pure: text ------------------------------------------------------------------------------

def test_shift_text_moves_every_date_and_sets_the_go_live_range_exactly():
    offset = date(2026, 11, 20) - date(2026, 9, 24)
    out, n, found, old = shift_text(BRIEF, offset, date(2026, 11, 20), date(2026, 12, 31))
    assert "go-live 20 Nov 2026 – 31 Dec 2026" in out
    assert "ships free by 12 Nov 2026" in out           # 16 Sep + 57 days
    assert "drafts on BrandBridge by 19 Nov 2026" in out
    assert "in Manali on 20 Nov 2026" in out           # the attendance day = the new start
    assert "Diwali 2026 edit" in out                   # not a full date: untouched
    assert "Sep 2026" not in out and "28 Nov 2026" not in out
    assert (n, found, old) == (5, True, date(2026, 9, 24))


def test_shift_text_hyphen_range_invalid_dates_and_empty_text():
    out, n, found, _ = shift_text("go-live 1 Oct 2026 - 5 Oct 2026; 31 Feb 2026",
                                  timedelta(days=3), date(2026, 12, 1), date(2026, 12, 20))
    assert out == "go-live 1 Dec 2026 - 20 Dec 2026; 31 Feb 2026"
    assert (n, found) == (2, True)
    assert shift_text(None, timedelta(1), date.today(), date.today()) == (None, 0, False, None)
    assert shift_text("", timedelta(1), date.today(), date.today())[0] == ""
    assert fmt(date(2026, 12, 7)) == "7 Dec 2026"


def test_a_brief_without_go_live_still_shifts_its_dates():
    out, n, found, old = shift_text("Ships by 1 Oct 2026.", timedelta(days=10),
                                    date(2026, 12, 1), date(2026, 12, 20))
    assert out == "Ships by 11 Oct 2026." and (n, found, old) == (1, False, None)


# ---- pure: plan ------------------------------------------------------------------------------

def _c(start: date, days: int, *, activity=False, brief=None) -> CampaignDates:
    return CampaignDates(id=uuid4(), starts_on=start, ends_on=start + timedelta(days=days),
                         brief=brief, raw_brief=brief, has_activity=activity)


def test_plan_spreads_starts_in_original_order_keeps_length_and_caps_the_end():
    camps = [_c(date(2026, 7, 1) + timedelta(days=3 * i), d)
             for i, d in enumerate([20, 41, 120, 179, 10, 30, 60, 90, 25, 13])]
    result = plan(reversed(camps))  # input order does not matter
    changes = result.changes
    assert [c.id for c in changes] == [c.id for c in camps]  # ordered by the old start
    assert changes[0].new_starts_on == FIRST_START and changes[-1].new_starts_on == LAST_START
    starts = [c.new_starts_on for c in changes]
    assert starts == sorted(starts)
    for old, ch in zip(camps, changes, strict=True):
        length = old.ends_on - old.starts_on
        assert ch.new_ends_on <= END_CAP or ch.new_ends_on == ch.new_starts_on + timedelta(
            days=MIN_WINDOW_DAYS - 1)
        if ch.new_starts_on + length <= END_CAP:
            assert ch.new_ends_on - ch.new_starts_on == length  # the original length is kept
        else:
            window = (ch.new_ends_on - ch.new_starts_on).days + 1
            assert ch.new_ends_on == END_CAP or window == MIN_WINDOW_DAYS
            assert window >= MIN_WINDOW_DAYS


def test_plan_never_makes_a_window_shorter_than_14_days_when_capped():
    late = plan([_c(date(2026, 7, 1), 5), _c(date(2026, 8, 1), 100)])
    capped = late.changes[1]  # starts 17 Dec, 100 days long -> capped
    assert capped.new_starts_on == LAST_START
    assert capped.new_ends_on == END_CAP
    assert (capped.new_ends_on - capped.new_starts_on).days + 1 >= MIN_WINDOW_DAYS
    short = late.changes[0]  # 6-day campaign keeps its own (short) length: never stretched
    assert (short.new_ends_on - short.new_starts_on).days == 5


def test_plan_skips_campaigns_with_activity_and_missing_dates():
    busy = _c(date(2026, 8, 1), 20, activity=True)
    undated = CampaignDates(id=uuid4(), starts_on=None, ends_on=None, brief=None,
                            raw_brief=None)
    result = plan([busy, undated, _c(date(2026, 8, 2), 20)])
    assert [c.id for c in result.changes] != [busy.id]
    assert {why for _, why in result.skipped} == {"has a proposal or collaboration",
                                                 "no start or end date"}
    assert len(result.changes) == 1


def test_plan_and_fingerprint_are_deterministic_and_sensitive():
    camps = [_c(date(2026, 9, 1) + timedelta(days=i), 30, brief=BRIEF) for i in range(5)]
    first, again = plan(camps), plan(list(reversed(camps)))
    assert first.fingerprint == again.fingerprint and len(first.fingerprint) == 16
    edited = [*camps[:-1], CampaignDates(camps[-1].id, camps[-1].starts_on, camps[-1].ends_on,
                                         BRIEF + " edited", BRIEF)]
    assert plan(edited).fingerprint != first.fingerprint
    assert all(c.go_live_found for c in first.changes)
    assert first.changes[0].go_live_matched is False  # brief says 24 Sep, campaign 1 Sep


def test_running_per_week():
    weeks = running_per_week([(date(2026, 11, 20), date(2026, 11, 30)),
                              (date(2026, 12, 10), date(2026, 12, 12))], date(2026, 11, 16), 5)
    assert [n for _, n in weeks] == [1, 1, 1, 1, 0]  # 30 Nov is in the third week


# ---- database (SQLite) -----------------------------------------------------------------------

@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def add_now(connection, _record) -> None:
        connection.create_function(
            "now", 0, lambda: datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f"))

    tables = ["users", "brand_profiles", "creator_profiles", "campaigns", "campaign_requirements",
              "documents", "proposals", "collaborations"]
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[t] for t in tables])
    session = sessionmaker(bind=engine, autoflush=False)()
    yield session
    session.close()
    engine.dispose()


def _brand(db, *, seed=True, owner_seed=None) -> BrandProfile:
    owner = User(id=seeded() if (seed if owner_seed is None else owner_seed) else uuid4(),
                 email=f"{uuid4().hex[:8]}@example.com", hashed_password="x")
    brand = BrandProfile(id=seeded() if seed else uuid4(), user_id=owner.id,
                         brand_name=f"Brand {uuid4().hex[:6]}")
    db.add_all([owner, brand])
    return brand


def _campaign(db, brand, *, seed=True, status=CampaignStatus.PUBLISHED,
              start=date(2026, 9, 24), days=65, brief=BRIEF) -> Campaign:
    c = Campaign(id=seeded() if seed else uuid4(), brand_profile_id=brand.id, title="Sprint",
                 status=status, starts_on=start, ends_on=start + timedelta(days=days),
                 brief=brief, raw_brief=brief)
    db.add(c)
    return c


def _snapshot(db) -> dict:
    return {c.id: (c.starts_on, c.ends_on, c.brief, c.raw_brief)
            for c in db.scalars(select(Campaign))}


@pytest.fixture()
def world(db):
    brand = _brand(db)
    moving = [_campaign(db, brand, start=date(2026, 7, 1) + timedelta(days=9 * i))
              for i in range(4)]
    with_proposal = _campaign(db, brand)
    creator = CreatorProfile(id=seeded(), user_id=uuid4(), display_name="Kabita",
                             data_provenance=DataProvenance.SYNTHETIC)
    db.add(creator)
    db.flush()
    db.add(Proposal(id=uuid4(), campaign_id=with_proposal.id, creator_profile_id=creator.id,
                    status=ProposalStatus.SUBMITTED, initiated_by=InitiatedBy.CREATOR))
    closed = _campaign(db, brand, status=CampaignStatus.CLOSED)
    app_brand = _brand(db, seed=False)
    app_made = _campaign(db, app_brand, seed=False)
    mixed_owner = _campaign(db, _brand(db, owner_seed=False))     # seeded brand, app owner
    uploaded = _brand(db)
    db.add(Document(id=uuid4(), owner_type="BRAND", owner_id=uploaded.id,
                    brand_profile_id=uploaded.id, document_type="GUIDELINE", filename="g.pdf",
                    storage_uri="x/g.pdf", uploaded_by=uploaded.user_id, title="Guidelines"))
    with_upload = _campaign(db, uploaded)
    db.commit()
    return {"moving": moving, "untouched": [with_proposal, closed, app_made, mixed_owner,
                                            with_upload], "proposal": with_proposal}


def test_repo_selects_only_seeded_published_campaigns(db, world):
    rows = CampaignDatesRepository(db).seeded_published()
    ids = {r.id for r in rows}
    assert {c.id for c in world["moving"]} <= ids
    assert world["proposal"].id in ids
    assert next(r for r in rows if r.id == world["proposal"].id).has_activity
    for c in world["untouched"][1:]:  # closed, app-created, app-owned brand, uploaded document
        assert c.id not in ids


def test_apply_then_undo_restores_everything(db, world):
    before = _snapshot(db)
    service = CampaignDateRedistribution(db)
    reviewed = service.compute()
    assert len(reviewed.changes) == 4 and len(reviewed.skipped) == 1
    written = []
    applied = service.apply(reviewed.fingerprint, before_write=written.append)
    assert written == [applied] and applied.fingerprint == reviewed.fingerprint
    db.expire_all()
    after = _snapshot(db)
    for c in world["untouched"]:
        assert after[c.id] == before[c.id]
    moved = [after[c.id] for c in world["moving"]]
    assert moved[0][0] == FIRST_START and all(m[0] >= FIRST_START for m in moved)
    assert all("go-live " + fmt(m[0]) + " – " + fmt(m[1]) in m[2] for m in moved)
    assert service.compute().fingerprint != reviewed.fingerprint  # nothing left to replay

    rows = [{"id": str(c.id), "old_starts_on": c.old_starts_on.isoformat(),
             "old_ends_on": c.old_ends_on.isoformat(),
             "new_starts_on": c.new_starts_on.isoformat(),
             "new_ends_on": c.new_ends_on.isoformat(), "old_brief": c.old_brief or "",
             "new_brief": c.new_brief or "", "old_raw_brief": c.old_raw_brief or "",
             "new_raw_brief": c.new_raw_brief or ""} for c in applied.changes]
    assert service.undo(rows) == 4
    db.expire_all()
    assert _snapshot(db) == before


def test_apply_refuses_a_plan_that_is_not_the_reviewed_one(db, world):
    before = _snapshot(db)
    with pytest.raises(PlanChangedError):
        CampaignDateRedistribution(db).apply("0" * 16)
    db.expire_all()
    assert _snapshot(db) == before


def test_a_failure_before_the_write_rolls_back(db, world):
    before = _snapshot(db)
    service = CampaignDateRedistribution(db)

    def boom(_plan):
        raise OSError("disk full")

    with pytest.raises(OSError):
        service.apply(service.compute().fingerprint, before_write=boom)
    db.expire_all()
    assert _snapshot(db) == before


def test_undo_refuses_when_a_campaign_changed_after_the_apply(db, world):
    service = CampaignDateRedistribution(db)
    applied = service.apply(service.compute().fingerprint)
    rows = [{"id": str(c.id), "old_starts_on": c.old_starts_on.isoformat(),
             "old_ends_on": c.old_ends_on.isoformat(),
             "new_starts_on": c.new_starts_on.isoformat(),
             "new_ends_on": c.new_ends_on.isoformat(), "old_brief": c.old_brief or "",
             "new_brief": c.new_brief or "", "old_raw_brief": c.old_raw_brief or "",
             "new_raw_brief": c.new_raw_brief or ""} for c in applied.changes]
    edited = db.get(Campaign, world["moving"][0].id)
    edited.ends_on = date(2026, 12, 30)  # a brand edited it after the apply
    db.commit()
    snapshot = _snapshot(db)
    with pytest.raises(UndoMismatchError):
        service.undo(rows)
    db.expire_all()
    assert _snapshot(db) == snapshot  # all or nothing


# ---- the script ------------------------------------------------------------------------------

def _deps(db, *, target=("127.0.0.1", 55499, "/throwaway"), tty=True, typed=""):
    out: list[str] = []

    @contextmanager
    def session():
        yield db

    deps = script.Deps(session=session, input=lambda _p: typed, isatty=lambda: tty,
                       out=out.append, target=lambda: target, today=lambda: date(2026, 11, 29),
                       now=lambda: datetime(2026, 11, 30, 18, 0, tzinfo=UTC))
    return deps, out


def _fingerprint(out: list[str]) -> str:
    return next(line.split()[-1] for line in out if line.startswith("\nFINGERPRINT"))


def test_dry_run_reports_and_writes_nothing(db, world):
    before = _snapshot(db)
    deps, out = _deps(db)
    assert script.main([], deps) == 0
    text = "\n".join(out)
    assert "seeded PUBLISHED campaigns to move: 4  |  left alone: 1" in text
    assert "has a proposal or collaboration" in text
    assert "running per week" in text and "creator availability: no change" in text
    assert "go-live range found in 4/4 briefs" in text
    assert "dry run: nothing written" in text and _fingerprint(out)
    db.expire_all()
    assert _snapshot(db) == before


def test_script_apply_writes_the_undo_file_and_undo_restores(db, world, tmp_path):
    before = _snapshot(db)
    deps, out = _deps(db, typed=script.PHRASE)
    script.main([], deps)
    fp = _fingerprint(out)
    assert script.main(["--apply", "--expect", fp, "--backup-dir", str(tmp_path)], deps) == 0
    files = list(tmp_path.glob("redistribute_20261130T180000Z_*.csv"))
    assert len(files) == 1 and fp in files[0].name
    assert len(script.read_undo(files[0])) == 4
    db.expire_all()
    assert _snapshot(db) != before

    undo, undo_out = _deps(db, typed=script.UNDO_PHRASE)
    assert script.main(["--undo", str(files[0])], undo) == 0
    assert any("restored 4 campaigns" in line for line in undo_out)
    db.expire_all()
    assert _snapshot(db) == before


@pytest.mark.parametrize(("argv", "kw", "message"), [
    (["--apply", "--expect", "x" * 16], {}, "is not this plan"),
    (["--apply", "--expect", "FP"], {"tty": False}, "interactive terminal"),
    (["--apply", "--expect", "FP"], {"typed": "yes"}, "confirmation did not match"),
    (["--apply", "--expect", "FP", "--yes-local"],
     {"target": ("aws-0-ap-south-1.pooler.supabase.com", 5432, "/postgres")}, "--yes-local"),
    (["--apply", "--expect", "FP"], {"target": ("127.0.0.1", 55440, "/brandbridge")},
     "LOCAL COPY"),
    (["--yes-local"], {}, "only goes with"),
])
def test_script_refusals_write_nothing(db, world, tmp_path, argv, kw, message):
    before = _snapshot(db)
    probe, probe_out = _deps(db)
    script.main([], probe)
    argv = [a if a != "FP" else _fingerprint(probe_out) for a in argv]
    deps, out = _deps(db, **kw)
    assert script.main([*argv, "--backup-dir", str(tmp_path)], deps) == 2
    assert any(message in line for line in out)
    assert not list(tmp_path.iterdir())
    db.expire_all()
    assert _snapshot(db) == before


def test_apply_without_expect_is_a_usage_error():
    with pytest.raises(SystemExit):
        script.main(["--apply"])


def test_an_ai_sample_guideline_does_not_hide_a_seeded_campaign(db):
    brand = _brand(db)
    sampled = _campaign(db, brand)
    db.add(Document(id=uuid4(), owner_type="BRAND", owner_id=brand.id, brand_profile_id=brand.id,
                    document_type="GUIDELINE", filename=f"ai-sample-guideline-{brand.id}.md",
                    storage_uri="x/s.md", uploaded_by=brand.user_id, title="Sample guideline"))
    db.commit()
    assert sampled.id in {r.id for r in CampaignDatesRepository(db).seeded_published()}


# ---- a window chosen on the command line --------------------------------------------------------
# (--first-start / --last-start / --end-cap; the defaults stay 20 Nov, 17 Dec, 31 Dec 2026)

from app.services import campaign_date_redistribution as redistribution  # noqa: E402

JAN = ("--first-start", "2026-12-15", "--last-start", "2027-02-14", "--end-cap", "2027-02-28")


def _window(first=date(2026, 12, 15), last=date(2027, 2, 14), cap=date(2027, 2, 28)):
    assert hasattr(redistribution, "Window"), "the service has no Window yet"
    return redistribution.Window(first, last, cap)


def _main(argv, deps) -> int:
    try:
        return script.main(argv, deps)
    except SystemExit as exc:  # argparse usage errors
        return int(exc.code or 0)


def test_the_default_window_is_the_original_one_and_changes_no_fingerprint():
    default = _window(FIRST_START, LAST_START, END_CAP)
    campaigns = [_c(date(2026, 7, 1) + timedelta(days=9 * i), 30) for i in range(5)]
    assert redistribution.Window() == default
    assert plan(campaigns, window=default).fingerprint == plan(campaigns).fingerprint
    assert plan(campaigns).window == default


def test_a_different_window_gives_a_different_fingerprint_and_new_dates():
    campaigns = [_c(date(2026, 7, 1) + timedelta(days=9 * i), 30) for i in range(5)]
    january = plan(campaigns, window=_window())
    assert january.fingerprint != plan(campaigns).fingerprint
    assert january.window == _window()
    assert min(c.new_starts_on for c in january.changes) == date(2026, 12, 15)
    assert max(c.new_starts_on for c in january.changes) == date(2027, 2, 14)
    assert max(c.new_ends_on for c in january.changes) <= date(2027, 2, 28)
    # the window is a fingerprint input: the same dates under another window still differ
    other = _window(cap=date(2027, 3, 31))
    assert plan(campaigns, window=other).fingerprint != january.fingerprint


@pytest.mark.parametrize(("first", "last", "cap"), [
    (date(2026, 12, 20), date(2026, 12, 15), date(2027, 2, 28)),  # first after last
    (date(2026, 12, 15), date(2027, 3, 1), date(2027, 2, 28)),    # last after the cap
    (date(2026, 12, 15), date(2026, 12, 14), date(2026, 12, 13)),  # all three out of order
])
def test_a_window_must_have_first_le_last_le_cap(first, last, cap):
    assert hasattr(redistribution, "Window")
    with pytest.raises(ValueError, match="first.*last.*cap"):
        redistribution.Window(first, last, cap).validate()
    redistribution.Window(first, first, first).validate()  # equal dates are allowed


def test_the_dry_run_header_shows_the_default_window(db, world):
    deps, out = _deps(db)
    assert _main([], deps) == 0
    text = "\n".join(out)
    assert "window: first start 2026-11-20, last start 2026-12-17, end cap 2026-12-31" in text
    assert "(default)" in text


def test_the_dry_run_header_shows_a_custom_window_and_writes_nothing(db, world):
    before = _snapshot(db)
    deps, out = _deps(db)
    assert _main(list(JAN), deps) == 0
    text = "\n".join(out)
    assert "window: first start 2026-12-15, last start 2027-02-14, end cap 2027-02-28" in text
    assert "(default)" not in text
    assert "--first-start 2026-12-15" in text and "--end-cap 2027-02-28" in text  # the apply hint
    db.expire_all()
    assert _snapshot(db) == before
    default_deps, default_out = _deps(db)
    _main([], default_deps)
    assert _fingerprint(out) != _fingerprint(default_out)


def test_the_running_per_week_table_follows_a_custom_window(db, world):
    deps, out = _deps(db)
    assert _main(list(JAN), deps) == 0
    text = "\n".join(out)
    assert "2026-12-14" in text and "2027-02-22" in text  # Mondays around the window
    assert "2026-11-16" not in text


@pytest.mark.parametrize("argv", [
    ["--first-start", "2026-12-20", "--last-start", "2026-12-15"],
    ["--first-start", "2026-12-15", "--last-start", "2027-03-01", "--end-cap", "2027-02-28"],
    ["--end-cap", "2026-12-10"],  # the default last start (17 Dec) would be after this cap
    ["--first-start", "15/12/2026"],
    ["--first-start", "not-a-date"],
])
def test_an_invalid_window_is_refused_before_anything_is_read(db, world, argv):
    before = _snapshot(db)
    deps, out = _deps(db)
    assert _main(argv, deps) == 2
    db.expire_all()
    assert _snapshot(db) == before


def test_apply_with_a_window_applies_exactly_that_window(db, world, tmp_path):
    deps, out = _deps(db, typed=script.PHRASE)
    assert _main(list(JAN), deps) == 0
    fp = _fingerprint(out)
    assert _main([*JAN, "--apply", "--expect", fp, "--backup-dir", str(tmp_path)], deps) == 0
    db.expire_all()
    starts = sorted(_snapshot(db)[c.id][0] for c in world["moving"])
    assert starts[0] == date(2026, 12, 15) and starts[-1] == date(2027, 2, 14)


def test_apply_refuses_when_the_window_differs_from_the_reviewed_one(db, world, tmp_path):
    before = _snapshot(db)
    deps, out = _deps(db, typed=script.PHRASE)
    assert _main(list(JAN), deps) == 0
    january_fp = _fingerprint(out)
    # the fingerprint was reviewed for the January window; applying with the default window
    default_deps, default_out = _deps(db, typed=script.PHRASE)
    assert _main(["--apply", "--expect", january_fp, "--backup-dir", str(tmp_path)],
                 default_deps) == 2
    assert any("is not this plan" in line for line in default_out)
    # ... or with another window
    other, other_out = _deps(db, typed=script.PHRASE)
    changed = ["--first-start", "2026-12-16", "--last-start", "2027-02-14",
               "--end-cap", "2027-02-28"]
    assert _main([*changed, "--apply", "--expect", january_fp, "--backup-dir", str(tmp_path)],
                 other) == 2
    assert not list(tmp_path.iterdir())
    db.expire_all()
    assert _snapshot(db) == before


def test_the_service_refuses_a_plan_reviewed_under_another_window(db, world):
    before = _snapshot(db)
    service = CampaignDateRedistribution(db)
    reviewed = service.compute(window=_window())
    with pytest.raises(PlanChangedError, match="window"):
        service.apply(reviewed.fingerprint)  # default window: not the reviewed plan
    db.expire_all()
    assert _snapshot(db) == before
    applied = service.apply(reviewed.fingerprint, window=_window())
    assert applied.window == _window()
