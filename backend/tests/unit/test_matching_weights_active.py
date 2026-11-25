"""The adopted weights (scoring-v2 = E5b-brand) and how the engine picks its weights: the
active match_ranker row's scoring file, else scoring-v1; rollback = retire the active row."""

import hashlib
from types import SimpleNamespace
from uuid import uuid4

import pytest
import yaml

from app.core.matching import config as mc
from app.services import matching_config as mcfg
from app.services.pair_scoring import PairScoringService

V2_SHA256 = "9f2c8675de31f8798da8127140c7d90c8cf5da9be4cc782c20e06017cb4b6bbd"
CANDIDATE_SHA256 = "357ddee470144ea313da0fa4274598e91974f928117f6cf7fa7cd53695bab511"
# The brand side of the candidate scoring-v2-full (sha above), as learned on the AI train labels.
CANDIDATE_BRAND_SIDE = {
    "AWARENESS": {"content_fit": 0.0501, "category_fit": 0.2903, "reach_fit": 0.0,
                  "engagement": 0.085, "cluster_engagement": 0.0001, "authenticity": 0.0001,
                  "budget_fit": 0.5744},
    "LAUNCH": {"content_fit": 0.35, "category_fit": 0.1, "reach_fit": 0.15, "engagement": 0.12,
               "cluster_engagement": 0.08, "authenticity": 0.05, "budget_fit": 0.15},
    "SALES": {"content_fit": 0.1445, "category_fit": 0.1735, "reach_fit": 0.0,
              "engagement": 0.033, "cluster_engagement": 0.0, "authenticity": 0.0,
              "budget_fit": 0.649},
    "CONTENT": {"content_fit": 0.45, "category_fit": 0.1, "reach_fit": 0.0, "engagement": 0.05,
                "cluster_engagement": 0.05, "authenticity": 0.1, "budget_fit": 0.25},
}
V2_FILE = mc.CONFIG_DIR / "scoring-v2.yaml"


def test_scoring_v2_is_the_learned_brand_side_with_the_hand_creator_side():
    assert hashlib.sha256(V2_FILE.read_bytes()).hexdigest() == V2_SHA256
    v1 = mc.load_matching_config().scoring
    v2 = mc.load_matching_config("scoring-v2")
    assert v2.versions == {"eligibility": "eligibility-v4", "scoring": "scoring-v2",
                           "gate": v2.gate.version}
    assert v2.scoring.brand_side == CANDIDATE_BRAND_SIDE
    assert v2.scoring.creator_side == v1.creator_side
    # everything but the weights is scoring-v1's
    same = {k: v for k, v in v1.model_dump().items()
            if k not in ("version", "brand_side", "creator_side", "learned_from")}
    assert {k: v2.scoring.model_dump()[k] for k in same} == same
    learned = v2.scoring.learned_from
    assert "61f24fabc6d0f5b53f0b56e4b6524808cb0bf0a63e660270c015e85b5fe238f9" in learned[
        "final_test_plan"]
    assert "a5368f5ce8a4214a9b3166d36b02767d5294c22b979ee4145521fa07ec43e66d" in learned[
        "final_test_result"]
    assert CANDIDATE_SHA256 in learned["candidate_file"]
    assert learned["final_test"]["difference_vs_e5_ndcg5_mutual"]["ci95"][0] > 0
    # the default is unchanged: scoring-v1 until a row is active
    assert mc.load_matching_config().scoring.version == "scoring-v1"


def _row(model_version, sha):
    return SimpleNamespace(model_version=model_version, manifest_sha256=sha)


def test_the_engine_reads_the_active_row_else_scoring_v1():
    assert mcfg.resolve(None).config.scoring.version == "scoring-v1"
    active = mcfg.resolve(_row(f"scoring-v2@{V2_SHA256[:12]}", V2_SHA256))
    assert active.config.scoring.version == "scoring-v2" and active.reason is None
    changed = mcfg.resolve(_row("scoring-v2@357ddee47014", CANDIDATE_SHA256))
    assert changed.config.scoring.version == "scoring-v1"
    assert "not the registered file" in changed.reason
    unknown = mcfg.resolve(_row("scoring-v9@000000000000", "0" * 64))
    assert unknown.config.scoring.version == "scoring-v1" and "scoring-v9" in unknown.reason


def test_register_activate_and_roll_back(content_db, tmp_path):
    db = content_db
    service = mcfg.MatchRankerService(db)
    adopted = service.register(V2_FILE, note="adopted after the final test (E5b-brand)",
                               artifact_path="backend/app/core/matching/config/scoring-v2.yaml")
    assert (adopted.status, adopted.is_active) == ("candidate", False)
    assert adopted.model_version == f"scoring-v2@{V2_SHA256[:12]}"
    assert adopted.algorithm == "nonneg_logreg_l2+hand_creator" and adopted.train_rows == 926
    db.commit()
    assert mcfg.active_matching_config(db).scoring.version == "scoring-v1"  # a candidate only

    full = tmp_path / "scoring-v2-full.yaml"
    data = yaml.safe_load(V2_FILE.read_text())
    data["learned_from"] = {"status": "candidate", "date": "2026-11-25"}
    full.write_text(yaml.safe_dump(data))
    not_adopted = service.register(full, note="not adopted (final test)", artifact_path="x")
    db.commit()
    with pytest.raises(mcfg.MatchRankerError, match="already registered"):
        service.register(V2_FILE, note="again", artifact_path="x")
    with pytest.raises(mcfg.MatchRankerError, match="not the registered file"):
        service.activate(not_adopted.model_version, uuid4())

    approver = uuid4()
    row = service.activate(adopted.model_version, approver)
    db.commit()
    assert (row.status, row.is_active, row.approved_by) == ("active", True, approver)
    assert row.approved_at is not None and row.activated_at is not None
    assert mcfg.active_matching_config(db).scoring.version == "scoring-v2"
    assert PairScoringService(db).config.scoring.version == "scoring-v2"
    assert service.show()["engine_uses"] == f"active {adopted.model_version}"

    service.retire(adopted.model_version)  # rollback
    db.commit()
    assert (adopted.status, adopted.is_active) == ("retired", False)
    assert adopted.retired_at is not None
    assert mcfg.active_matching_config(db).scoring.version == "scoring-v1"
    assert PairScoringService(db).config.scoring.version == "scoring-v1"
    with pytest.raises(mcfg.MatchRankerError, match="retired"):
        service.activate(adopted.model_version, approver)


def test_activating_another_row_retires_the_previous_one(content_db, tmp_path):
    db = content_db
    other_dir = tmp_path / "config"
    other_dir.mkdir()
    for path in mc.CONFIG_DIR.glob("*.yaml"):
        (other_dir / path.name).write_bytes(path.read_bytes())
    data = yaml.safe_load(V2_FILE.read_text())
    data["version"] = "scoring-v3"
    (other_dir / "scoring-v3.yaml").write_text(yaml.safe_dump(data))
    service = mcfg.MatchRankerService(db, other_dir)
    first = service.register(other_dir / "scoring-v2.yaml", note="a", artifact_path="a")
    second = service.register(other_dir / "scoring-v3.yaml", note="b", artifact_path="b")
    service.activate(first.model_version, uuid4())
    db.commit()
    service.activate(second.model_version, uuid4())
    db.commit()
    assert (first.status, second.status) == ("retired", "active")
    assert sum(r.is_active for r in mcfg.MatchRankerRepository(db).all()) == 1


def test_the_script_reports_without_apply_and_refuses_without_a_terminal(content_db):
    from contextlib import contextmanager

    from scripts import match_ranker
    from scripts._matching_eval import Deps

    @contextmanager
    def session():
        yield content_db

    deps = Deps(session=session, input=lambda _: "register weights", isatty=lambda: False,
                out=lambda _: None, target=lambda: ("127.0.0.1", 55440, "/brandbridge"))
    dry = match_ranker.main(["register", "--file", str(V2_FILE), "--note", "n"], deps)
    assert dry["dry_run"] and dry["would_register"]["manifest_sha256"] == V2_SHA256
    refused = match_ranker.main(["register", "--file", str(V2_FILE), "--note", "n", "--apply"],
                                deps)
    assert "terminal" in refused["refused"] and refused["applied"] is False
    assert mcfg.MatchRankerRepository(content_db).all() == []
