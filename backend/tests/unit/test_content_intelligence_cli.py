"""scripts/content_intelligence.py: every command with stub runtimes / encoder on SQLite."""

import hashlib
import json
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest
from sqlalchemy import select

from app.core import content_policy as policy
from app.models.creator_content_cluster import CreatorContentCluster
from app.models.model_version import ModelVersion
from app.services import content_models as cm
from app.services.content_retention import ContentRetentionService
from app.services.content_worker import COMMERCIAL, LANGUAGE, OUTPUT01
from scripts import content_intelligence as cli
from tests.support.content_db import creator, register
from tests.support.content_worker_stubs import TASKS, VERSIONS, StubRuntimes


@pytest.fixture
def db(content_db):
    return content_db


class StubEncoder:
    """E5SearchEncoder's interface; a topic word decides the vector direction."""

    name = policy.ENCODER_NAME
    revision = policy.ENCODER_REVISION
    recipe = "stub"

    def _vec(self, text):
        v = np.full(384, 0.01, dtype=np.float32)
        v[0 if "paneer" in text.lower() else 1] += 1.0
        seed = int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)
        v += np.random.default_rng(seed).normal(0, 0.01, 384).astype(np.float32)
        return v / np.linalg.norm(v)

    def documents(self, documents):
        return np.stack([self._vec(d.text) for d in documents])

    def query(self, text):
        return self._vec(text)


def deps(db, **overrides):
    seen = {"isolation": [], "out": []}

    @contextmanager
    def session(isolation_level=None):
        seen["isolation"].append(isolation_level)
        yield db

    d = cli.Deps(session=session, runtimes=StubRuntimes, encoder=StubEncoder, env={},
                 input=lambda prompt: "", isatty=lambda: True,
                 out=lambda text: seen["out"].append(text))
    for key, value in overrides.items():
        setattr(d, key, value)
    return d, seen


def analysed(db, captions=None):
    models = register(db, OUTPUT01, COMMERCIAL, LANGUAGE)
    profile, items = creator(db, captions or ["Paneer tikka at home"] * 4
                             + ["Morning yoga flow"] * 3)
    return models, profile, items


# ---- register-models ----------------------------------------------------------------------------

def fake_registration(output_type, artifact="/models/x"):
    return cm.Registration(output_type, {
        "model_version": VERSIONS[output_type], "algorithm": "stub",
        "feature_version": "output01_preprocess_v1", "trained_at": datetime(2026, 11, 20, tzinfo=UTC),
        "taxonomy_version": "1.1-draft", "output_schema_version": "stub_v1",
        "encoder_name": policy.ENCODER_NAME, "encoder_revision": policy.ENCODER_REVISION,
        "manifest_sha256": "a" * 64, "artifact_path": artifact, "unavailable_label_ids": [],
        "metrics": {"validation_status": "not_human_reviewed"}})


def test_register_models_is_idempotent_and_never_changes_a_row(db, monkeypatch):
    monkeypatch.setattr(cm, "output01", lambda *a, **k: fake_registration(OUTPUT01))
    monkeypatch.setattr(cm, "auxiliary", lambda output, *a, **k: fake_registration(
        COMMERCIAL if output == "02" else LANGUAGE))
    env = {k: "/staged" for k in ("OUTPUT01_BUNDLE_DIR", "OUTPUT01_ENCODER_DIR",
                                  "OUTPUT02_BUNDLE_DIR", "OUTPUT03_BUNDLE_DIR")}
    d, _ = deps(db, env=env)
    first = cli.main(["register-models", "--trained-at-01", "2026-11-12"], d)["models"]
    assert [(m["output_type"], m["result"], m["status"]) for m in first] == [
        (OUTPUT01, "registered", "candidate"), (COMMERCIAL, "registered", "candidate"),
        (LANGUAGE, "registered", "candidate")]
    rows = {r.task: r for r in db.scalars(select(ModelVersion))}
    assert set(rows) == set(TASKS.values()) and not any(r.is_active for r in rows.values())
    again = cli.main(["register-models", "--trained-at-01", "2026-11-12"], d)["models"]
    assert {m["result"] for m in again} == {"already_registered"}
    assert [m["id"] for m in again] == [m["id"] for m in first]


def test_register_models_names_missing_settings_by_key_only(db):
    d, _ = deps(db, env={"OUTPUT02_BUNDLE_DIR": "/x"})
    with pytest.raises(SystemExit, match="OUTPUT01_BUNDLE_DIR, OUTPUT01_ENCODER_DIR"):
        cli.main(["register-models", "--outputs", "01", "--trained-at-01", "2026-11-12"], d)


@pytest.mark.parametrize("uri", [
    "https://acct.blob.core.windows.net/models/output01/bundle?sv=2026&sig=abc",
    "https://acct.blob.core.windows.net/models/output01/bundle&sig=abc",
])
def test_artifact_path_never_stores_a_credential(uri):
    with pytest.raises(cm.RegistrationError):
        cm._artifact_path(Path("/b"), uri)
    assert cm._artifact_path(Path("/b"), "https://acct.blob.core.windows.net/models/o1") == (
        "https://acct.blob.core.windows.net/models/o1")


def test_trained_at_comes_from_the_version_stamp_or_must_be_given():
    when, source = cm._trained_at("output02_20261120T052014625384Z_f8b957a0", None)
    assert (when, source) == (datetime(2026, 11, 20, 5, 20, 14, tzinfo=UTC),
                              "model_version_timestamp")
    with pytest.raises(cm.RegistrationError, match="pass it explicitly"):
        cm._trained_at("output01_aligned_v13_x", None)
    assert cm._trained_at("output01_aligned_v13_x", datetime(2026, 11, 12)) == (
        datetime(2026, 11, 12, tzinfo=UTC), "given")


def test_register_models_refuses_output01_without_its_training_date(db, monkeypatch):
    with pytest.raises(cm.RegistrationError, match="--trained-at-01"):
        cm.output01(Path("/staged"), Path("/staged"))  # refused before any file is read
    monkeypatch.setattr(cm, "output01", lambda *a, **k: fake_registration(OUTPUT01))
    env = {"OUTPUT01_BUNDLE_DIR": "/staged", "OUTPUT01_ENCODER_DIR": "/staged"}
    d, _ = deps(db, env=env)
    with pytest.raises(SystemExit, match="--trained-at-01"):
        cli.main(["register-models", "--outputs", "01"], d)
    assert list(db.scalars(select(ModelVersion))) == []


# ---- worker / refresh-summaries -----------------------------------------------------------------

def test_worker_runs_the_registered_models_and_summarises_with_them(db):
    _, profile, _ = analysed(db)
    d, _ = deps(db)
    report = cli.main(["worker", "--no-store-vectors"], d)
    assert report["creators"] == 1 and report["counts"][OUTPUT01]["written"] == 7
    assert report["summaries"] == {"refreshed": 1}
    db.refresh(profile)
    assert profile.content_analysis["output01"]["content_areas"] == [
        "food_and_cooking", "health_and_wellness"]
    assert cli.main(["worker", "--no-store-vectors"], d)["counts"][OUTPUT01] == {}


def test_refresh_summaries_with_given_or_active_models(db):
    models, profile, _ = analysed(db)
    d, _ = deps(db)
    cli.main(["worker", "--no-store-vectors"], d)
    ids = [str(m.id) for m in models.values()]
    assert cli.main(["refresh-summaries", "--all", "--model-ids", *ids], d) == {
        "summaries": {"unchanged": 1}, "models": "given"}
    # No active model: --all selects nobody, and a named creator is left untouched
    # (no empty summary that would read as "analysed").
    assert cli.main(["refresh-summaries", "--all"], d)["summaries"] == {}
    assert cli.main(["refresh-summaries", "--creator", str(profile.id)], d)["summaries"] == {
        "no_predictions": 1}
    db.refresh(profile)
    assert profile.content_analysis["output01"]["posts"]["completed"] == 7


@pytest.mark.parametrize("command", [["refresh-summaries"], ["build-clusters", "--role", "passage"]])
def test_summaries_and_clusters_need_creator_or_all(db, command):
    d, _ = deps(db)
    with pytest.raises(SystemExit):
        cli.main(command, d)  # no target: an implicit "everyone" is refused
    with pytest.raises(SystemExit):
        cli.main([*command, "--all", "--creator", str(uuid4())], d)


def test_all_selects_only_analysed_creators_and_dry_run_writes_nothing(db):
    models, done, _ = analysed(db)
    waiting, _ = creator(db, ["Paneer butter masala"] * 3)
    d, _ = deps(db)
    cli.main(["worker", "--no-store-vectors", "--creator", str(done.id)], d)
    ids = [str(m.id) for m in models.values()]
    done.content_analysis = {}  # forget the worker's summary, so --all has one to write
    db.commit()

    dry = cli.main(["refresh-summaries", "--all", "--model-ids", *ids, "--dry-run"], d)
    assert dry["dry_run"] is True and dry["selected"] == 1 and dry["would_write"] == 1
    db.refresh(done)
    assert "output01" not in (done.content_analysis or {})
    clusters_dry = cli.main(["build-clusters", "--role", "passage", "--all", "--model-ids", *ids,
                             "--dry-run"], d)
    assert clusters_dry == {"role": "passage", "dry_run": True, "selected": 1,
                            "would_write_at_most": 1}

    assert cli.main(["refresh-summaries", "--all", "--model-ids", *ids], d)["summaries"] == {
        "refreshed": 1}
    db.refresh(done)
    db.refresh(waiting)
    assert done.content_analysis["output01"]["posts"]["completed"] == 7
    assert "output01" not in (waiting.content_analysis or {})
    # Naming the unprocessed creator explicitly still writes nothing.
    assert cli.main(["refresh-summaries", "--creator", str(waiting.id), "--model-ids", *ids],
                    d)["summaries"] == {"no_predictions": 1}
    db.refresh(waiting)
    assert "output01" not in (waiting.content_analysis or {})


# ---- build-clusters ------------------------------------------------------------------------------

def test_build_clusters_with_the_run_models(db):
    # Clusters need at least content_policy.MIN_COMPLETED_POSTS (10) analysed posts.
    models, profile, _ = analysed(db, ["Paneer tikka at home"] * 7 + ["Morning yoga flow"] * 4)
    d, _ = deps(db)
    cli.main(["worker", "--store-vectors"], d)
    ids = [str(m.id) for m in models.values()]
    report = cli.main(["build-clusters", "--role", "passage", "--all", "--model-ids", *ids], d)
    assert report == {"role": "passage", "creators": {"rebuilt": 1}, "clusters": 2,
                      "encoder_revision": policy.ENCODER_REVISION}
    clusters = list(db.scalars(select(CreatorContentCluster).where(
        CreatorContentCluster.creator_id == profile.id, CreatorContentCluster.is_current)))
    assert {c.label for c in clusters} == {"food_and_cooking", "health_and_wellness"}
    assert {c.embedding_role for c in clusters} == {"passage"}
    assert cli.main(["build-clusters", "--role", "passage", "--all", "--model-ids", *ids], d)[
        "creators"] == {"unchanged": 1}
    query = cli.main(["build-clusters", "--role", "query", "--all", "--model-ids", *ids], d)
    assert query["creators"] == {"rebuilt": 1}


def test_build_clusters_refuses_an_encoder_with_another_revision(db):
    analysed(db)

    class Other(StubEncoder):
        revision = "0" * 40

    d, _ = deps(db, encoder=Other)
    with pytest.raises(ValueError, match="pinned project encoder"):
        cli.main(["build-clusters", "--role", "passage", "--all"], d)


# ---- prune ---------------------------------------------------------------------------------------

def stub_prune(monkeypatch, *, counts=None, lock_held=False):
    calls = []

    def fake(self, older_than, *, apply=False, now=None):
        calls.append(("apply" if apply else "dry", older_than.days))
        if apply and lock_held:
            raise RuntimeError("A content worker is running; prune after it finishes.")
        return counts or {"content_item_predictions_output01": 3, "content_item_embeddings": 2}

    monkeypatch.setattr(ContentRetentionService, "prune", fake)
    return calls


def test_prune_is_a_read_committed_dry_run_by_default(db, monkeypatch):
    calls = stub_prune(monkeypatch)
    d, seen = deps(db)
    report = cli.main(["prune", "--older-than", "90d"], d)
    assert report["applied"] is False and sum(report["dry_run"].values()) == 5
    assert calls == [("dry", 90)] and seen["isolation"] == ["READ COMMITTED"]


def test_prune_apply_needs_a_terminal_and_the_typed_confirmation(db, monkeypatch):
    calls = stub_prune(monkeypatch)
    d, _ = deps(db, isatty=lambda: False)
    assert "interactive terminal" in cli.main(["prune", "--older-than", "90d", "--apply"],
                                              d)["refused"]
    d, _ = deps(db, input=lambda prompt: "yes")
    assert "did not match" in cli.main(["prune", "--older-than", "90d", "--apply"], d)["refused"]
    assert ("apply", 90) not in calls
    prompts = []
    d, seen = deps(db, input=lambda prompt: prompts.append(prompt) or "prune 5 rows")
    report = cli.main(["prune", "--older-than", "90d", "--apply"], d)
    assert report["applied"] is True and calls[-1] == ("apply", 90)
    assert "prune 5 rows" in prompts[0]
    assert seen["isolation"] == ["READ COMMITTED", "READ COMMITTED"]


def test_prune_is_refused_while_a_worker_holds_the_lock(db, monkeypatch):
    stub_prune(monkeypatch, lock_held=True)
    d, _ = deps(db, input=lambda prompt: "prune 5 rows")
    report = cli.main(["prune", "--older-than", "90d", "--apply"], d)
    assert report["applied"] is False and "worker is running" in report["refused"]


def test_cli_prints_json_and_never_the_database_url(db, monkeypatch):
    stub_prune(monkeypatch, counts={"content_item_embeddings": 0})
    d, seen = deps(db)
    cli.main(["prune", "--older-than", "12h"], d)
    printed = json.loads(seen["out"][-1])
    assert printed["older_than"] == "12:00:00" and "postgresql" not in seen["out"][-1]
