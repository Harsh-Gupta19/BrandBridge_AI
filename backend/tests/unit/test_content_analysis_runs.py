"""Run on continue: POST /creators/{id}/content-analysis/run and `worker --watch` (SQLite, stub
runtimes; no model is loaded)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.models.creator_profile import CreatorProfile
from app.models.enums import UserRole
from app.models.user import User
from app.services.content_analysis_runs import ContentAnalysisQueue, record_request
from app.services.content_worker import COMMERCIAL, LANGUAGE, OUTPUT01, ContentWorker
from scripts import content_intelligence as cli
from tests.support.content_db import creator, register, user
from tests.support.content_worker_stubs import StubRuntimes
from tests.unit.test_content_analysis_api import client
from tests.unit.test_content_intelligence_cli import deps

CAPTIONS = ["Paneer tikka at home"] * 3 + ["Morning yoga flow"]


@pytest.fixture
def db(content_db):
    return content_db


def run_url(profile):
    return f"/creators/{profile.id}/content-analysis/run"


def owner_of(db, profile):
    return db.get(User, profile.user_id)


def in_split(db, profile, split):
    profile.ml_split = split
    profile.ml_split_assigned_at = datetime.now(UTC)
    db.commit()


def watch_once(db, *extra, **overrides):
    d, seen = deps(db, **overrides)
    report = cli.main(["worker", "--watch", "--once", *extra], d)
    return report, seen


# ---- the request ---------------------------------------------------------------------------------

def test_owner_queues_a_run_and_asking_again_keeps_the_same_request(db):
    register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    profile, _ = creator(db, CAPTIONS)
    api = client(db, owner_of(db, profile))

    first = api.post(run_url(profile))
    assert first.status_code == 202
    body = first.json()
    assert body["status"] == "queued"
    assert body["run"]["requested_at"] and body["run"]["completed_at"] is None

    again = api.post(run_url(profile))
    assert again.status_code == 202
    assert again.json()["run"]["requested_at"] == body["run"]["requested_at"]

    read = api.get(f"/creators/{profile.id}/content-analysis").json()
    assert read["status"] == "pending"
    assert read["run"]["requested_at"] == body["run"]["requested_at"]


def test_only_the_owner_may_ask_and_a_missing_profile_is_404(db):
    profile, _ = creator(db, CAPTIONS)
    stranger = user(db, UserRole.CREATOR)
    db.commit()
    assert client(db, stranger).post(run_url(profile)).status_code == 403
    missing = client(db, stranger).post(f"/creators/{uuid4()}/content-analysis/run")
    assert missing.status_code == 404
    db.refresh(profile)
    assert "run_request" not in (profile.content_analysis or {})


def test_disabled_and_no_posts_queue_nothing(db):
    profile, _ = creator(db, CAPTIONS)
    off = client(db, owner_of(db, profile), enabled=False).post(run_url(profile))
    assert off.status_code == 200 and off.json()["status"] == "disabled"

    empty, _ = creator(db, [])
    answer = client(db, owner_of(db, empty)).post(run_url(empty))
    assert answer.status_code == 200 and answer.json() == {
        "creator_id": str(empty.id), "status": "no_posts", "run": None}
    for row in (profile, empty):
        db.refresh(row)
        assert "run_request" not in (row.content_analysis or {})


def test_an_up_to_date_summary_queues_nothing(db):
    models = register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    profile, _ = creator(db, CAPTIONS)
    ContentWorker(db, StubRuntimes(), store_vectors=True,
                  summary_model_ids=[m.id for m in models.values()]).run()
    answer = client(db, owner_of(db, profile)).post(run_url(profile))
    assert answer.status_code == 200 and answer.json()["status"] == "up_to_date"


# ---- the watching worker -------------------------------------------------------------------------

def test_watch_runs_the_models_for_a_request_and_closes_it(db):
    register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    profile, _ = creator(db, CAPTIONS)
    api = client(db, owner_of(db, profile))
    api.post(run_url(profile))

    report, _ = watch_once(db)
    assert report["outcomes"] == {"completed": 1}

    read = api.get(f"/creators/{profile.id}/content-analysis").json()
    assert read["status"] == "ready"
    assert read["summary"]["posts"]["total"] == 4
    assert read["run"]["completed_at"] and read["run"]["outcome"] == "completed"

    # Nothing left: the next tick does no work.
    assert watch_once(db)[0]["outcomes"] == {}


def test_split_limits_the_watch_and_other_requests_wait(db):
    register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    test_creator, _ = creator(db, CAPTIONS)
    train_creator, _ = creator(db, CAPTIONS)
    unsplit, _ = creator(db, CAPTIONS)
    in_split(db, test_creator, "test")
    in_split(db, train_creator, "train")
    for profile in (test_creator, train_creator, unsplit):
        client(db, owner_of(db, profile)).post(run_url(profile))

    report, seen = watch_once(db, "--split", "test")
    assert report["outcomes"] == {"completed": 1} and report["splits"] == ["test"]
    assert '"waiting_outside_split": 2' in seen["out"][0]
    for profile, done in ((test_creator, True), (train_creator, False), (unsplit, False)):
        db.refresh(profile)
        assert bool(profile.content_analysis["run_request"]["completed_at"]) is done
        assert bool((profile.content_analysis or {}).get("output01")) is done


def test_requests_are_taken_oldest_first_up_to_the_limit(db):
    register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    start = datetime(2026, 11, 22, tzinfo=UTC)
    profiles = [creator(db, CAPTIONS)[0] for _ in range(3)]
    for minutes, profile in zip((2, 0, 1), profiles, strict=True):
        record_request(profile, start + timedelta(minutes=minutes))
    db.commit()
    taken = ContentAnalysisQueue(db).open_requests(limit=2)
    assert [creator_id for creator_id, _ in taken] == [profiles[1].id, profiles[2].id]


def test_a_request_made_during_the_run_stays_open(db):
    profile, _ = creator(db, CAPTIONS)
    record_request(profile, datetime(2026, 11, 22, 10, tzinfo=UTC))
    db.commit()
    queue = ContentAnalysisQueue(db)
    [(_, seen_at)] = queue.open_requests(limit=5)

    # While the worker runs, the creator's request is replaced by a newer one.
    profile.content_analysis = {**profile.content_analysis, "run_request": {
        "requested_at": "2026-11-22T10:05:00+00:00", "completed_at": None, "outcome": None}}
    db.commit()
    assert queue.close(profile.id, seen_at, "completed") is False
    db.refresh(profile)
    assert profile.content_analysis["run_request"]["completed_at"] is None


def test_a_failing_creator_is_closed_as_failed_and_the_queue_goes_on(db, monkeypatch):
    register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    broken, _ = creator(db, CAPTIONS)
    fine, _ = creator(db, CAPTIONS)
    record_request(broken, datetime(2026, 11, 22, 10, tzinfo=UTC))
    record_request(fine, datetime(2026, 11, 22, 11, tzinfo=UTC))
    db.commit()
    original = ContentWorker.run_creator

    def run_creator(self, creator_id, models, report):
        if creator_id == broken.id:
            raise RuntimeError("model crashed")
        return original(self, creator_id, models, report)

    monkeypatch.setattr(ContentWorker, "run_creator", run_creator)
    report, _ = watch_once(db)
    assert report["outcomes"] == {"failed": 1, "completed": 1}
    db.refresh(broken)
    state = broken.content_analysis["run_request"]
    assert state["outcome"] == "failed" and state["error"] == "RuntimeError"
    assert "model crashed" not in str(broken.content_analysis)


def test_without_registered_models_the_request_closes_as_no_models(db):
    profile, _ = creator(db, CAPTIONS)
    record_request(profile, datetime(2026, 11, 22, tzinfo=UTC))
    db.commit()
    assert watch_once(db)[0]["outcomes"] == {"no_models": 1}


def test_watch_keeps_going_after_a_tick_error_and_stops_on_interrupt(db):
    calls = {"session": 0, "sleep": 0}
    real, _ = deps(db)

    def session(isolation_level=None):
        calls["session"] += 1
        if calls["session"] == 1:
            raise ConnectionError("database unreachable")
        return real.session(isolation_level)

    def sleep(_seconds):
        calls["sleep"] += 1
        if calls["sleep"] == 2:
            raise KeyboardInterrupt

    restored = []
    d, seen = deps(db, session=session, sleep=sleep,
                   on_stop=lambda: lambda: restored.append(True))
    report = cli.main(["worker", "--watch", "--interval", "0"], d)
    assert report["ticks"] == 2 and report["tick_errors"] == 1
    assert restored == [True]
    assert '"error": "ConnectionError"' in seen["out"][0]
    assert "unreachable" not in "".join(seen["out"])


@pytest.mark.parametrize("argv", [["worker", "--split", "test"],
                                  ["worker", "--watch", "--creator", str(uuid4())]])
def test_watch_options_are_not_mixed_with_a_one_off_run(db, argv):
    d, _ = deps(db)
    with pytest.raises(SystemExit):
        cli.main(argv, d)


# ---- re-reading posts keeps the request ----------------------------------------------------------

def test_a_new_sync_keeps_the_run_request(db):
    from app.services.creator import CreatorService

    profile, _ = creator(db, CAPTIONS)
    record_request(profile, datetime(2026, 11, 22, tzinfo=UTC))
    db.commit()
    CreatorService(db)._after_import(db.get(CreatorProfile, profile.id))
    db.commit()
    db.refresh(profile)
    assert profile.content_analysis["run_request"]["requested_at"].startswith("2026-11-22")
