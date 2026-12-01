"""Topic 5 P14 (T5_WORKER_WARM): after a watch tick, the same process refreshes the analysed
creators' search vectors (their clusters are rebuilt after every run by the queue's after_run);
off, the tick is unchanged (SQLite, stub runtimes)."""

from app.core.config import settings
from app.services.content_analysis_runs import ContentAnalysisQueue
from app.services.content_worker import COMMERCIAL, LANGUAGE, OUTPUT01
from scripts import content_intelligence as cli
from tests.support.content_db import creator, register
from tests.support.content_worker_stubs import StubRuntimes
from tests.unit.test_content_analysis_api import client
from tests.unit.test_content_analysis_runs import (  # noqa: F401  (db fixture)
    CAPTIONS,
    db,
    owner_of,
    run_url,
)
from tests.unit.test_content_intelligence_cli import deps


def _queued(session, n=1):
    register(session, OUTPUT01, COMMERCIAL, LANGUAGE)
    profiles = []
    for _ in range(n):
        profile, _ = creator(session, CAPTIONS)
        client(session, owner_of(session, profile)).post(run_url(profile))
        profiles.append(profile)
    return profiles


def _tick(session):
    d, _ = deps(session)
    args = cli.parser().parse_args(["worker", "--watch", "--once"])
    return cli.tick(args, d, StubRuntimes(), ContentAnalysisQueue)


def test_warm_tick_refreshes_the_analysed_creators_in_the_same_process(db, monkeypatch):  # noqa: F811
    profiles = _queued(db, 2)
    seen = []
    monkeypatch.setattr(settings, "t5_worker_warm", True)
    monkeypatch.setattr(cli, "_refresh_creators",
                        lambda ids, deps: (seen.append(sorted(map(str, ids))),
                                           {"search": {"written": len(ids)}})[1])
    report = _tick(db)
    assert report["outcomes"] == {"completed": 2}
    assert seen == [sorted(str(p.id) for p in profiles)]
    assert report["warm"] == {"search": {"written": 2}}


def test_without_the_flag_the_tick_is_unchanged(db, monkeypatch):  # noqa: F811
    _queued(db)
    called = []
    monkeypatch.setattr(settings, "t5_worker_warm", False)
    monkeypatch.setattr(cli, "_refresh_creators", lambda ids, deps: called.append(ids))
    report = _tick(db)
    assert report["outcomes"] == {"completed": 1}
    assert "warm" not in report and called == []


def test_an_empty_tick_refreshes_nothing(db, monkeypatch):  # noqa: F811
    called = []
    monkeypatch.setattr(settings, "t5_worker_warm", True)
    monkeypatch.setattr(cli, "_refresh_creators", lambda ids, deps: called.append(ids))
    report = _tick(db)
    assert report["outcomes"] == {} and called == []


def test_the_tick_rebuilds_clusters_after_each_run_and_warm_adds_the_search_refresh(
        db, monkeypatch):  # noqa: F811
    _queued(db)
    monkeypatch.setattr(settings, "t5_worker_warm", True)
    monkeypatch.setattr(cli, "_refresh_creators",
                        lambda ids, deps: {"search": {"written": len(ids)}})
    report = _tick(db)
    assert report["outcomes"] == {"completed": 1}
    # the queue's after_run tried the creator's clusters once (too few posts here to build any)
    assert sum(report["clusters"].values()) == 1
    assert report["warm"] == {"search": {"written": 1}}
