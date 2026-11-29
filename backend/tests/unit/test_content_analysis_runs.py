"""Run on continue: POST /creators/{id}/content-analysis/run and `worker --watch` (SQLite, stub
runtimes; no model is loaded)."""

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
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


def test_watch_holds_the_watch_lock_per_tick_and_logs_one_line_per_tick(db):
    profile, _ = creator(db, CAPTIONS)
    record_request(profile, datetime(2026, 11, 22, tzinfo=UTC))
    db.commit()
    report, seen = watch_once(db)
    assert report["outcomes"] == {"no_models": 1}
    locks = db.info["locks"]
    assert locks.index("watch") < locks.index("hold") and locks[-1] == "unwatch"
    tick, result = (json.loads(line) for line in seen["out"])  # each output is one JSON line
    assert all("\n" not in line for line in seen["out"])
    assert tick["tick"] == 1 and tick["seconds"] >= 0 and result["watch"] is True


def test_a_second_watcher_skips_while_another_holds_the_lock(db):
    register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    profile, _ = creator(db, CAPTIONS)
    record_request(profile, datetime(2026, 11, 22, tzinfo=UTC))
    db.commit()
    db.info["watch_lock_taken"] = True  # another container is answering the queue
    report, seen = watch_once(db)
    assert report["outcomes"] == {} and report["ticks_skipped_another_watcher"] == 1
    assert json.loads(seen["out"][0])["skipped"] == "another_watcher"
    assert "hold" not in db.info["locks"]  # no model run was started
    db.refresh(profile)
    assert profile.content_analysis["run_request"]["completed_at"] is None


# ---- queue-count (the scheduled job's pre-check) -------------------------------------------------

def test_queue_count_prints_the_open_requests_the_watch_would_take(db):
    test_creator, _ = creator(db, CAPTIONS)
    train_creator, _ = creator(db, CAPTIONS)
    done, _ = creator(db, CAPTIONS)
    in_split(db, test_creator, "test")
    in_split(db, train_creator, "train")
    for profile in (test_creator, train_creator, done):
        record_request(profile, datetime(2026, 11, 22, tzinfo=UTC))
    db.commit()
    ContentAnalysisQueue(db).close(done.id, done.content_analysis["run_request"]["requested_at"],
                                   "completed")

    d, seen = deps(db)
    assert cli.main(["queue-count"], d) == 2
    assert cli.main(["queue-count", "--split", "test"], d) == 1
    assert cli.main(["queue-count", "--split", "validation"], d) == 0
    assert seen["out"] == ["2", "1", "0"]  # a bare number, for the job script
    assert db.info["locks"] == []  # no lock, no worker


def test_queue_count_imports_no_model_runtime():
    code = ("import sys; from scripts import content_intelligence as c; "
            "c.parser().parse_args(['queue-count']); "
            "from app.services.content_analysis_runs import ContentAnalysisQueue; "
            "heavy = [m for m in ('torch', 'transformers', 'sentence_transformers', 'sklearn', "
            "'xgboost', 'app.services.content_worker') if m in sys.modules]; "
            "print(','.join(heavy))")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          cwd=Path(__file__).resolve().parents[2], timeout=120, check=True)
    assert done.stdout.strip() == ""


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


# ---- clusters after a run, and saves that queue a run ---------------------------------------------

CLUSTER_CAPTIONS = ["Paneer tikka at home"] * 7 + ["Morning yoga flow"] * 4


def activate(db, models):
    for model in models.values():
        model.status, model.is_active = "active", True
        model.approved_at = model.activated_at = datetime.now(UTC)
        model.validation_report_uri = "reports/stub.md"
    db.commit()


def test_watch_stores_the_vectors_and_rebuilds_the_clusters_after_the_run(db):
    from sqlalchemy import func, select

    from app.models.content_intelligence import ContentItemEmbedding
    from app.models.creator_content_cluster import CreatorContentCluster

    activate(db, register(db, OUTPUT01, COMMERCIAL, LANGUAGE))
    profile, _ = creator(db, CLUSTER_CAPTIONS)
    client(db, owner_of(db, profile)).post(run_url(profile))

    report, _ = watch_once(db, "--store-vectors")

    assert report["outcomes"] == {"completed": 1}
    assert report["clusters"] == {"rebuilt": 1}
    assert db.scalar(select(func.count()).select_from(ContentItemEmbedding)) == 11
    clusters = list(db.scalars(select(CreatorContentCluster).where(
        CreatorContentCluster.creator_id == profile.id, CreatorContentCluster.is_current)))
    assert {c.label for c in clusters} == {"food_and_cooking", "health_and_wellness"}
    assert {c.embedding_role for c in clusters} == {"query"}


def test_a_cluster_failure_never_fails_the_request(db):
    from app.ai.embeddings.search_encoder import EncoderUnavailable

    def no_encoder():
        raise EncoderUnavailable("no model here")

    activate(db, register(db, OUTPUT01, COMMERCIAL, LANGUAGE))
    profile, _ = creator(db, CLUSTER_CAPTIONS)
    client(db, owner_of(db, profile)).post(run_url(profile))

    report, _ = watch_once(db, encoder=no_encoder)

    assert report["outcomes"] == {"completed": 1}
    assert report["clusters"] == {"failed:EncoderUnavailable": 1}
    db.refresh(profile)
    assert profile.content_analysis["run_request"]["outcome"] == "completed"


def test_queue_records_a_request_only_while_posts_lack_predictions(db):
    from app.services.creator_content_analysis import CreatorContentAnalysisService

    register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    profile, _ = creator(db, CAPTIONS)
    empty, _ = creator(db, [])
    service = CreatorContentAnalysisService(db)

    assert service.queue(empty) == "no_posts"
    assert service.queue(profile) == "queued"
    db.commit()
    db.refresh(profile)
    first = profile.content_analysis["run_request"]
    assert first["completed_at"] is None
    assert service.queue(profile) == "queued"  # the open request is kept as it is
    assert profile.content_analysis["run_request"] == first

    watch_once(db)  # every post now has a current prediction
    db.refresh(profile)
    answered = profile.content_analysis["run_request"]
    assert service.queue(profile) == "up_to_date"
    assert profile.content_analysis["run_request"] == answered
