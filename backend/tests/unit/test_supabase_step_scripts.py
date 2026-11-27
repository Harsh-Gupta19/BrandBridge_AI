"""The RUNBOOK §5 scripts that write: scripts/log_phase9_runs.py and scripts/search_index.py.
Both accept any database (Supabase too), print the target first, and refuse every write without
an interactive terminal and the typed phrase."""

import hashlib
import json
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core import content_policy
from app.database.base import Base
from app.models.creator_representation import CreatorRepresentation
from app.models.experiment_run import ExperimentRun
from scripts import log_phase9_runs as lp
from scripts import search_index as si
from scripts._matching_eval import Deps

SUPABASE = ("db.example.supabase.co", 5432, "/postgres")


@pytest.fixture
def db(monkeypatch):
    from tests.support.content_db import open_session

    engine, session = open_session(monkeypatch)
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[t] for t in (
        "experiment_runs", "brand_representations", "campaign_representations")])
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _deps(session=None, *, tty=True, typed="", target=SUPABASE, out=None, cls=Deps):
    @contextmanager
    def opened():
        if session is None:
            raise AssertionError("no database session may be opened")
        yield session

    return cls(session=opened, input=lambda _: typed, isatty=lambda: tty,
               out=(out.append if out is not None else (lambda _: None)), target=lambda: target)


# ---- log_phase9_runs --------------------------------------------------------------------------


def _results(tmp_path, monkeypatch):
    validation = {"dataset_version": "v" * 32, "note": "agreement with the AI rater",
                  "variants": {"E5": {"description": "hand", "ndcg5_mutual": {"mean": 0.88}},
                               "E5c": {"not_run": "models not active"}}}
    training = {"dataset_version": "t" * 32, "runs": {
        "all_train_labels": {"validation": {}, "chosen_l2": 0.01, "training_fit": {},
                             "adopt": True}}}
    test = {"dataset_version": "h" * 32, "note": "agreement with people", "plan_sha256": "p",
            "decision": {"outcome": "E5b-brand"},
            "variants": {"E5": {"description": "hand"}, "E5b-brand": {"description": "brand"}},
            "rubric_separately": {"note": "rubric", "variants": {"E5": {"description": "hand"}}}}
    files = {}
    for name, data in (("validation", validation), ("training", training), ("test", test)):
        raw = json.dumps(data).encode()
        (tmp_path / f"{name}.json").write_bytes(raw)
        files[name] = (f"{name}.json", hashlib.sha256(raw).hexdigest())
    monkeypatch.setattr(lp, "FILES", files)
    return ["--dir", str(tmp_path)]


def test_logging_prints_the_target_first_and_refuses_changed_or_missing_files(tmp_path,
                                                                                monkeypatch):
    out: list = []
    missing = lp.main(["test", "--dir", str(tmp_path)], _deps(out=out))
    assert out[0] == "target: db.example.supabase.co:5432/postgres"
    assert "not found" in missing["refused"] and ".local" in missing["refused"]
    args = _results(tmp_path, monkeypatch)
    (tmp_path / "test.json").write_text("{}")
    assert "SHA-256 differs" in lp.main(["test", *args], _deps())["refused"]


def test_logging_dry_run_lists_the_rows_and_apply_needs_a_terminal_and_the_phrase(
        tmp_path, monkeypatch):
    args = _results(tmp_path, monkeypatch)
    dry = lp.main(["validation", *args], _deps())
    assert dry["dry_run"] and dry["would_write"] == [
        "phase9-validation-E5-20261125T184552Z",
        "phase9-train-all_train_labels-20261125T184510Z"]  # E5c not run: no row
    test = lp.main(["test", *args], _deps())
    assert "phase9-test-E5-rubric-20261125T190147Z" in test["would_write"]
    assert "terminal" in lp.main(["test", *args, "--apply"], _deps(tty=False))["refused"]
    assert "did not match" in lp.main(["test", *args, "--apply"], _deps(typed="no"))["refused"]


def test_logging_writes_after_the_phrase_on_any_target(tmp_path, monkeypatch, db):
    args = _results(tmp_path, monkeypatch)
    done = lp.main(["test", *args, "--apply"], _deps(db, typed="log test runs"))
    assert done["written"] == 3 and "refused" not in done
    rows = db.scalars(select(ExperimentRun)).all()
    assert {r.variant for r in rows} == {"E5", "E5b-brand", "E5-rubric"}
    assert all(r.metrics["split"] == "test" and r.split_strategy == "splits_v1" for r in rows)
    assert next(r for r in rows if r.variant == "E5").metrics["decision"] == {
        "outcome": "E5b-brand"}


# ---- search_index -----------------------------------------------------------------------------


def _vector(db, revision, current, creator=None):
    db.add(CreatorRepresentation(
        id=uuid4(), creator_id=creator or uuid4(), source_text="t", source_hash="h",
        encoder_name="e5", encoder_revision=revision, recipe_version="r",
        representation_version="v", embedding_role="passage", overall_embedding=[0.0] * 384,
        is_current=current, created_at=datetime.now(UTC)))
    db.commit()


def _search_deps(db=None, **kw):
    return _deps(db, cls=si.Deps, **kw)


def test_status_and_prune_refuse_while_a_current_row_is_on_another_revision(db):
    pinned = content_policy.ENCODER_REVISION
    _vector(db, "614241f6" + "0" * 32, current=True)
    _vector(db, "614241f6" + "0" * 32, current=False)
    out: list = []
    status = si.main(["status"], _search_deps(db, out=out))
    assert out[0].startswith("target: db.example.supabase.co")
    assert status["current_rows_not_on_pinned_revision"]["creator"] == 1
    refused = si.main(["prune", "--apply"], _search_deps(db, typed="delete old vectors"))
    assert "rebuild and verify" in refused["refused"]
    db.execute(CreatorRepresentation.__table__.update().values(encoder_revision=pinned)
               .where(CreatorRepresentation.is_current.is_(True)))
    db.commit()
    dry = si.main(["prune"], _search_deps(db))
    assert dry["dry_run"] and dry["would_delete"]["creator"] == 1
    assert "terminal" in si.main(["prune", "--apply"], _search_deps(db, tty=False))["refused"]
    done = si.main(["prune", "--apply"], _search_deps(db, typed="delete old vectors"))
    assert done["deleted"]["creator"] == 1 and done["applied"]
    assert db.scalar(select(func.count()).select_from(CreatorRepresentation)) == 1
    _vector(db, pinned, current=False)  # an old row of the pinned revision is kept
    assert si.main(["prune"], _search_deps(db))["would_delete"]["creator"] == 0
