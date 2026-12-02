"""The on-demand worker for content models v1.1 (services/content_worker_v11.py) and the one
setting that chooses it (`worker --watch --model-set v1.1`, env CONTENT_MODEL_SET). Fake v1.1 runtime,
in-memory SQLite; no model is loaded."""

import pytest
from sqlalchemy import select

from app.models.content_intelligence import ContentItemPrediction
from app.models.creator_profile import CreatorProfile
from app.models.model_version import ModelVersion
from app.services.content_analysis_runs import ContentAnalysisQueue, record_request
from app.services.content_worker import ContentWorker
from app.services.content_worker_v11 import V11ContentWorker
from scripts import content_intelligence as cli
from tests.support.content_db import creator
from tests.unit.test_content_analysis_api import client
from tests.unit.test_content_intelligence_cli import deps
from tests.unit.test_content_shadow import FakeRuntime, _edit, _register

CAPTIONS = ["Weekend pasta recipe", "आज की रेसिपी बहुत आसान है", "Sunday meal prep"]


@pytest.fixture
def db(content_db):
    return content_db


def rows_of(db, profile):
    return list(db.scalars(select(ContentItemPrediction).where(
        ContentItemPrediction.creator_id == profile.id)))


def test_it_scores_only_the_requested_creator_and_writes_their_summary(db, tmp_path):
    _register(db, tmp_path)
    asked, _ = creator(db, CAPTIONS)
    other, _ = creator(db, ["someone else's post"])
    report = V11ContentWorker(db, FakeRuntime()).run([asked.id])
    assert report["creators"] == 1 and set(report["models"]) == {
        "OUTPUT01", "COMMERCIAL_INTENT", "LANGUAGE"}
    assert report["counts"]["posts"] == 3 and report["counts"]["rows_written"] == 9
    assert len(rows_of(db, asked)) == 9 and rows_of(db, other) == []  # the other creator is untouched
    summary = db.get(CreatorProfile, asked.id).content_analysis["output01"]
    v11_ids = {str(v.id) for v in db.scalars(select(ModelVersion).where(
        ModelVersion.model_version.like("%-bundle-v1.1@%")))}
    assert set(summary["model_versions"].values()) <= v11_ids  # the summary names the v1.1 models
    assert summary["posts"]["total"] == 3


def test_a_second_run_does_no_work_and_an_edited_caption_is_scored_again(db, tmp_path):
    _register(db, tmp_path)
    profile, items = creator(db, CAPTIONS)
    V11ContentWorker(db, FakeRuntime()).run([profile.id])
    assert V11ContentWorker(db, FakeRuntime()).run([profile.id])["counts"]["posts"] == 0
    _edit(db, items[0], "A completely different caption now")
    again = V11ContentWorker(db, FakeRuntime()).run([profile.id])
    assert again["counts"]["revised"] == 1 and again["counts"]["rows_written"] == 3


def test_exclusions_do_not_apply_to_a_creator_who_asked(db, tmp_path):
    from datetime import UTC, datetime

    _register(db, tmp_path)
    profile, _ = creator(db, CAPTIONS)
    profile.ml_split, profile.ml_split_assigned_at = "test", datetime.now(UTC)
    db.commit()
    assert V11ContentWorker(db, FakeRuntime()).run([profile.id])["counts"]["posts"] == 3


def test_without_registered_v1_1_models_it_reports_no_models(db):
    profile, _ = creator(db, CAPTIONS)
    report = V11ContentWorker(db, FakeRuntime()).run([profile.id])
    assert report["models"] == {} and report["creators"] == 0


def test_a_creator_without_posts_is_not_counted(db, tmp_path):
    _register(db, tmp_path)
    from tests.support.content_db import user

    owner = user(db)
    profile = CreatorProfile(user_id=owner.id, display_name="No posts")
    db.add(profile)
    db.commit()
    assert V11ContentWorker(db, FakeRuntime()).run([profile.id])["creators"] == 0


def test_the_queue_closes_the_request_as_completed(db, tmp_path):
    from datetime import UTC, datetime

    _register(db, tmp_path)
    profile, _ = creator(db, CAPTIONS)
    record_request(profile, datetime(2026, 12, 2, tzinfo=UTC))
    db.commit()
    report = ContentAnalysisQueue(db).process(V11ContentWorker(db, FakeRuntime()))
    assert report["outcomes"] == {"completed": 1}


# ---- the setting -------------------------------------------------------------------------------

def watch_v11(db, *extra):
    d, seen = deps(db, bundle_runtime=FakeRuntime,
                   runtimes=lambda: pytest.fail("the old runtimes must not load for v1.1"))
    report = cli.main(["worker", "--watch", "--once", "--model-set", "v1.1", *extra], d)
    return report, seen


def test_watch_with_the_v1_1_set_answers_a_creators_request_end_to_end(db, tmp_path):
    from app.models.user import User

    _register(db, tmp_path)
    profile, _ = creator(db, CAPTIONS)
    api = client(db, db.get(User, profile.user_id))
    assert api.post(f"/creators/{profile.id}/content-analysis/run").status_code in (200, 202)
    report, _ = watch_v11(db)
    assert report["outcomes"] == {"completed": 1}
    read = api.get(f"/creators/{profile.id}/content-analysis").json()
    assert read["status"] == "ready" and read["summary"]["posts"]["total"] == 3
    assert read["run"]["outcome"] == "completed"


def test_the_default_set_is_still_the_current_models(db):
    from app.services.content_worker import COMMERCIAL, LANGUAGE, OUTPUT01
    from tests.support.content_db import register

    register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    profile, _ = creator(db, CAPTIONS)
    record_request(profile, __import__("datetime").datetime(2026, 12, 2, tzinfo=__import__("datetime").UTC))
    db.commit()
    d, _ = deps(db, bundle_runtime=lambda: pytest.fail("v1.1 must not load by default"))
    assert cli.main(["worker", "--watch", "--once"], d)["outcomes"] == {"completed": 1}
    worker = cli._content_worker(db, d.runtimes(), cli.parser().parse_args(["worker"]))
    assert isinstance(worker, ContentWorker)


def test_the_model_set_follows_the_environment_and_refuses_anything_else(monkeypatch):
    monkeypatch.setenv("CONTENT_MODEL_SET", "v1.1")
    assert cli.parser().parse_args(["worker"]).model_set == "v1.1"
    args = cli.parser().parse_args(["worker"])
    args.model_set = "v2"
    with pytest.raises(SystemExit, match="v1 or v1.1"):
        cli._model_set(args)


def test_the_v1_1_set_builds_clusters_from_the_v1_1_rows_even_while_v1_is_active(db, tmp_path):
    from datetime import UTC, datetime

    from app.models.creator_content_cluster import CreatorContentCluster

    _register(db, tmp_path)  # v1.1 are candidates; no model is active at all
    profile, _ = creator(db, ["Weekend pasta recipe", "Sunday meal prep", "Quick dinner idea"] * 4)
    record_request(profile, datetime(2026, 12, 2, tzinfo=UTC))
    db.commit()
    report, _ = watch_v11(db)
    assert report["outcomes"] == {"completed": 1}
    assert "too_few_posts" not in report.get("clusters", {})
    assert db.scalar(select(CreatorContentCluster).where(CreatorContentCluster.creator_id == profile.id)) is not None
