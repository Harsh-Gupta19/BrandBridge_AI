"""Switching the content models between the current set and v1.1 (services/content_model_switch.py
and scripts/ops/switch_content_models.py): the readiness report, the one-transaction change in both
directions, the guards, and that the shadow scoring keeps going once v1.1 is active.
In-memory SQLite, a fake v1.1 runtime; nothing here touches a real database."""

from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models import ModelVersion
from app.repositories.content_intelligence_repo import CONTENT_TASKS, ContentIntelligenceRepository
from app.repositories.content_worker_repo import ContentWorkerRepository
from app.services import content_model_switch as M
from app.services import content_shadow as CS
from scripts._matching_eval import Deps
from scripts.ops import switch_content_models as script
from tests.support.content_db import creator, user
from tests.unit.test_content_shadow import FakeRuntime, _register

NOON = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
NIGHT = datetime(2026, 12, 2, 21, 30, tzinfo=UTC)  # 03:00 IST, the matching job


@pytest.fixture
def db(content_db):
    return content_db


@pytest.fixture
def world(db, tmp_path):
    """The old set active, v1.1 registered as candidates and scoring every post (the real state)."""
    _register(db, tmp_path)
    for output_type, task in CONTENT_TASKS.items():
        db.add(ModelVersion(id=uuid4(), model_version=f"old-{output_type.lower()}", task=task,
                            algorithm="stub", feature_version="x", trained_at=datetime.now(UTC),
                            status="active", is_active=True, approved_at=datetime.now(UTC),
                            activated_at=datetime.now(UTC), validation_report_uri="old-report",
                            metrics={}))
    db.commit()
    creator(db, ["Weekend pasta recipe", "आज की रेसिपी बहुत आसान है"])
    CS.ShadowCatchUp(db, FakeRuntime()).run()
    return db


def service(db, **kw):
    return M.ContentModelSwitch(db, excluded_splits=[], now=kw.pop("now", NOON), **kw)


def statuses(db):
    return {r.model_version.split("@")[0]: (r.status, r.is_active)
            for r in db.scalars(select(ModelVersion).where(ModelVersion.task.in_(CONTENT_TASKS.values())))}


def checks(report):
    return {c["check"]: c for c in report["checks"]}


@pytest.fixture
def clear(monkeypatch):
    """Kept for the tests that name it: there are no known gaps any more."""
    monkeypatch.setattr(M, "KNOWN_GAPS", ())


# ---- the report ------------------------------------------------------------------------------

def test_the_report_is_ready_with_the_data_in_place_and_changes_nothing(world):
    before = statuses(world)
    report = service(world).readiness("v1.1")
    assert report["ready"] is True and report["active_set"] == "v1"
    assert all(c["ok"] for c in report["checks"]) and M.KNOWN_GAPS == ()
    assert [m["promote"].split("@")[0] for m in report["moves"]] == [
        "output01-bundle-v1.1", "commercial_intent-bundle-v1.1", "language-bundle-v1.1"]
    assert all(m["demote"].startswith("old-") for m in report["moves"])
    assert statuses(world) == before


def test_a_known_gap_blocks_the_switch_until_it_is_removed(world, monkeypatch):
    monkeypatch.setattr(M, "KNOWN_GAPS", (("some_gap", "something is not built yet"),))
    report = service(world).readiness("v1.1")
    assert report["ready"] is False and checks(report)["some_gap"]["ok"] is False


def test_the_matching_window_blocks_a_switch(world, clear):
    assert checks(service(world, now=NIGHT).readiness("v1.1"))["matching_window_clear"]["ok"] is False
    assert service(world, now=NOON).readiness("v1.1")["ready"] is True


def test_an_unscored_post_blocks_the_switch_until_allowed(world, clear):
    creator(world, ["a brand new post"])
    blocked = checks(service(world).readiness("v1.1"))["v1.1_coverage"]
    assert blocked["ok"] is False and "1 missing" in blocked["detail"]
    assert checks(service(world, max_missing=1).readiness("v1.1"))["v1.1_coverage"]["ok"]


def test_output02_must_have_been_reviewed_by_a_person(world, clear):
    row = world.scalar(select(ModelVersion).where(ModelVersion.model_version.like("commercial%v1.1%")))
    row.metrics = {**row.metrics, "validation_status": "not_human_reviewed"}
    world.commit()
    assert checks(service(world).readiness("v1.1"))["commercial_intent_reviewed"]["ok"] is False


def test_v1_1_must_use_the_pinned_encoder(world, clear):
    assert checks(service(world).readiness("v1.1"))["encoder_pinned"]["ok"] is True
    row = world.scalar(select(ModelVersion).where(ModelVersion.model_version.like("language%v1.1%")))
    row.encoder_revision = "some-other-revision"
    world.commit()
    blocked = checks(service(world).readiness("v1.1"))["encoder_pinned"]
    assert blocked["ok"] is False and "output03_language" in blocked["detail"]


def test_the_way_back_needs_an_earlier_active_model(db, tmp_path):
    _register(db, tmp_path)  # v1.1 candidates only; nothing was ever active
    report = service(db).readiness("v1")
    assert report["ready"] is False and "no earlier active model" in checks(report)["registered"]["detail"]


# ---- the change ------------------------------------------------------------------------------

def test_switching_demotes_never_retires_and_every_reader_follows(world, clear):
    approver = user(world).id
    world.commit()
    out = service(world).apply("v1.1", approved_by=approver, validation_report="https://x/report")
    world.commit()
    assert len(out["promoted"]) == 3 and len(out["demoted"]) == 3
    assert statuses(world) == {
        "old-output01": ("candidate", False), "old-commercial_intent": ("candidate", False),
        "old-language": ("candidate", False), "output01-bundle-v1.1": ("active", True),
        "commercial_intent-bundle-v1.1": ("active", True), "language-bundle-v1.1": ("active", True)}
    active = ContentIntelligenceRepository(world).active_models()
    assert {t: m.model_version.split("@")[0] for t, m in active.items()} == {
        "OUTPUT01": "output01-bundle-v1.1", "COMMERCIAL_INTENT": "commercial_intent-bundle-v1.1",
        "LANGUAGE": "language-bundle-v1.1"}
    new = world.scalar(select(ModelVersion).where(ModelVersion.model_version.like("output01%v1.1%")))
    assert new.approved_by == approver and new.approved_at and new.activated_at
    assert new.validation_report_uri == "https://x/report"
    assert new.metrics["switch_history"][-1]["to"] == "v1.1"
    # both sets stay runnable: a worker can still score the standby
    assert len(ContentWorkerRepository(world).runnable_models()) == 6


def test_the_way_back_restores_the_earlier_set(world, clear):
    approver = user(world).id
    world.commit()
    service(world).apply("v1.1", approved_by=approver)
    world.commit()
    assert service(world).readiness("v1")["ready"] is True
    service(world).apply("v1", approved_by=approver)
    world.commit()
    assert {k: v for k, v in statuses(world).items() if v[1]} == {
        "old-output01": ("active", True), "old-commercial_intent": ("active", True),
        "old-language": ("active", True)}
    assert service(world).active_set() == "v1"


def test_a_switch_to_the_set_already_active_is_refused(world, clear):
    approver = user(world).id
    world.commit()
    service(world).apply("v1.1", approved_by=approver)
    world.commit()
    with pytest.raises(M.SwitchError, match="already on v1.1"):
        service(world).apply("v1.1", approved_by=approver)


def test_nothing_changes_when_it_is_not_ready_or_the_approver_is_unknown(world):
    before = statuses(world)
    with pytest.raises(M.SwitchError, match="Not ready"):
        service(world, now=NIGHT).apply("v1.1", approved_by=user(world).id)  # inside the matching window
    assert statuses(world) == before


def test_an_unknown_approver_changes_nothing(world, clear):
    before = statuses(world)
    with pytest.raises(M.SwitchError, match="not a user"):
        service(world).apply("v1.1", approved_by=uuid4())
    assert statuses(world) == before


def test_the_shadow_scoring_goes_on_after_v1_1_is_active(world, clear):
    approver = user(world).id
    world.commit()
    service(world).apply("v1.1", approved_by=approver)
    world.commit()
    creator(world, ["posted after the switch"])
    assert CS.ShadowCatchUp(world, FakeRuntime()).run()["posts"] == 1
    assert ContentShadowRepositoryFor(world).shadow_candidates()  # still found, now as active rows


def ContentShadowRepositoryFor(db):  # noqa: N802
    from app.repositories.content_shadow_repo import ContentShadowRepository
    return ContentShadowRepository(db)


# ---- the command -----------------------------------------------------------------------------

def deps(db, *, answers=(), tty=True):
    lines: list[str] = []
    typed = iter(answers)

    @contextmanager
    def session():
        yield db

    return Deps(session=session, input=lambda prompt: next(typed, ""), isatty=lambda: tty,
                out=lines.append, target=lambda: ("localhost", 5432, "/test")), lines


def run(db, argv, **kw):
    d, lines = deps(db, **kw)
    return script.main(argv, d), lines


def approver(db):
    row = user(db)
    db.commit()
    return row.email


@pytest.fixture
def ready(world, clear, monkeypatch):
    monkeypatch.setattr(M, "in_matching_window", lambda now: False)
    return world


def test_report_and_a_dry_run_write_nothing(ready):
    before = statuses(ready)
    result, lines = run(ready, ["report"])
    assert result["ready"] is True and result["written"] is False and lines[-1] == "READY"
    result, lines = run(ready, ["switch", "--to", "v1.1", "--approved-by", approver(ready)])
    assert result["written"] is False and "Dry run" in lines[-1]
    assert statuses(ready) == before


def test_apply_needs_a_terminal_both_phrases_and_an_approver(ready):
    email = approver(ready)
    base = ["switch", "--to", "v1.1", "--approved-by", email, "--apply"]
    before = statuses(ready)
    assert "terminal" in run(ready, base, tty=False)[0]["refused"]
    assert "approved-by" in run(ready, ["switch", "--to", "v1.1", "--apply"])[0]["refused"]
    assert "not a user" in run(ready, base[:4] + ["nobody@example.test", "--apply"],
                               answers=["BACKUP TAKEN", "SWITCH CONTENT MODELS TO v1.1"])[0]["refused"]
    assert "backup" in run(ready, base, answers=["no"])[0]["refused"]
    assert "confirmation" in run(ready, base, answers=["BACKUP TAKEN", "yes"])[0]["refused"]
    assert statuses(ready) == before


def test_apply_with_both_phrases_switches_and_a_not_ready_report_refuses(ready, monkeypatch):
    email = approver(ready)
    argv = ["switch", "--to", "v1.1", "--approved-by", email, "--apply"]
    monkeypatch.setattr(M, "in_matching_window", lambda now: True)
    assert "not ready" in run(ready, argv, answers=["BACKUP TAKEN", "SWITCH CONTENT MODELS TO v1.1"])[0]["refused"]
    assert service(ready).active_set() == "v1"
    monkeypatch.setattr(M, "in_matching_window", lambda now: False)
    result, _ = run(ready, argv, answers=["BACKUP TAKEN", "SWITCH CONTENT MODELS TO v1.1"])
    assert result["written"] is True and "refused" not in result
    assert service(ready).active_set() == "v1.1"
