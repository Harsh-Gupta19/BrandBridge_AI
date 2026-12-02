"""HY ops scripts: the campaign-requirements backfill (dry run, typed apply) and the readiness
report (coverage, parser vs annotations)."""

from __future__ import annotations

import contextlib
import json
from datetime import UTC, datetime
from types import SimpleNamespace

import numpy as np
import pytest
from sqlalchemy.orm import sessionmaker

from app.ai.prompts.campaign_parser_v2 import ContentDraftOutput, ContentValue
from app.core import content_policy
from app.database.base import Base
from app.models.campaign_requirement import CampaignRequirement
from app.services import campaign_content_requirements as ccr
from scripts import backfill_campaign_requirements as backfill
from scripts import matching_hy_readiness as readiness
from scripts._matching_eval import Deps
from tests.unit import test_eligibility_service as v3
from tests.unit import test_match_repo as repo_tests

CONTENT_TABLES = ("creator_content_items", "content_item_predictions", "content_item_embeddings")


@pytest.fixture
def db():
    engine = repo_tests.make_engine()
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[t] for t in CONTENT_TABLES])
    with sessionmaker(bind=engine)() as session:
        yield session
    engine.dispose()


class FakeEncoder:
    revision = content_policy.ENCODER_REVISION

    def query(self, text):
        return np.full(384, 0.05, dtype=np.float32)


def deps(db, phrase="", tty=True, out=None):
    return Deps(session=lambda: contextlib.nullcontext(db), input=lambda _prompt: phrase,
                isatty=lambda: tty, out=(out or []).append, target=lambda: ("localhost", 5432, "/t"))


def v(ident, confidence=0.8):
    return {"id": ident, "confidence": confidence, "evidence": "quote"}


def _annotations(tmp_path, campaigns, brief="A brief about makeup reviews for the launch."):
    sub = "beauty_and_personal_care__makeup"
    with (tmp_path / "batch_01_annotations.jsonl").open("w") as a, \
            (tmp_path / "batch_01_input.jsonl").open("w") as i:
        for cid in campaigns:
            a.write(json.dumps({"campaign_id": str(cid), "subcategories": [v(sub)],
                                "subject_tags": "not_stated", "editorial_formats": [v("review")],
                                "intent": [v("inform")], "commercial_intent": [v("brand_sponsored")],
                                "language_groups": [v("hindi")], "conflicts": [],
                                "unmapped_terms": []}) + "\n")
            i.write(json.dumps({"campaign_id": str(cid), "brief": brief, "languages": ["hi", "mr"],
                                "platforms": ["INSTAGRAM"], "content_types": ["REEL"],
                                "declared_category_ids": [], "objective": "AWARENESS",
                                "collaboration_model": "PAID"}) + "\n")
    return tmp_path


def test_backfill_dry_run_then_typed_apply(db, tmp_path):
    from uuid import uuid4

    campaign = v3.campaign(db)
    campaign.raw_brief = "A brief about makeup reviews for the launch."
    derived = v3.campaign(db)
    ccr.store(db.get(CampaignRequirement, derived.id), {"intents": ["teach"]}, {},
              source=ccr.SOURCE_PARSER, brief_sha256="x")
    db.commit()
    folder = _annotations(tmp_path, [campaign.id, derived.id, uuid4()])
    dry = backfill.run(backfill.parser().parse_args(["--annotations", str(folder)]), deps(db))
    assert dry["dry_run"] and dry["counts"] == {
        "kept: derived by campaign_parser_v2": 1, "not in this database": 1, "to import": 1}
    row = db.get(CampaignRequirement, campaign.id)
    assert row.subcategories == []  # the dry run wrote nothing
    args = backfill.parser().parse_args(["--annotations", str(folder), "--apply"])
    assert backfill.run(args, deps(db, phrase="no"), FakeEncoder())["refused"]
    assert backfill.run(args, deps(db, tty=False), FakeEncoder())["refused"]
    done = backfill.run(args, deps(db, phrase=backfill.PHRASE), FakeEncoder())
    assert done["applied"] and done["imported"] == 1 and done["vectors_written"] == 1
    db.expire_all()
    row = db.get(CampaignRequirement, campaign.id)
    assert row.subcategories == ["beauty_and_personal_care__makeup"]
    assert row.language_groups == ["hindi", "other_indian_languages_and_dialects"]  # mr added
    assert row.extraction_confidence["content"]["source"] == "annotation_v2_1"
    assert row.requirement_text and len(row.requirement_embedding) == 384
    assert db.get(CampaignRequirement, derived.id).intents == ["teach"]  # parser values kept


def test_readiness_reports_coverage_and_is_not_ready_without_the_models(db):
    campaign = v3.campaign(db)
    campaign.objective = "AWARENESS"
    campaign.confirmed_at = datetime.now(UTC)
    db.commit()
    out = readiness.run(readiness.parser().parse_args([]), deps(db))
    assert out["ready"] is False and out["content"]["hy_models_active"] is False
    assert out["campaigns"]["awareness"] == 1
    assert out["campaigns"]["awareness_with_content_requirements"] == 0
    assert out["campaigns"]["awareness_requirement_sources"] == {"none": 1}
    assert set(out["flags"]) == {"MATCHING_HY_ENABLED", "CAMPAIGN_CONTENT_REQUIREMENTS_ENABLED",
                                 "AI_CHAINS_ENABLED"}


def test_parser_vs_annotations_agreement(tmp_path, monkeypatch):
    from uuid import uuid4

    from app.ai.chains import campaign_content

    folder = _annotations(tmp_path, [uuid4(), uuid4()])
    drafts = iter([
        ContentDraftOutput(subcategories=[ContentValue(id="beauty_and_personal_care__makeup", confidence=0.9)],
                           editorial_formats=[ContentValue(id="review", confidence=0.8)],
                           intents=[ContentValue(id="inform", confidence=0.8)],
                           commercial_intents=[ContentValue(id="brand_sponsored", confidence=0.8)],
                           language_groups=[ContentValue(id="hindi", confidence=0.9)]),
        None])
    monkeypatch.setattr(campaign_content, "parse_campaign_content",
                        lambda brief, **kw: SimpleNamespace(output=next(drafts), failure="x"))
    out = readiness.compare_parser(folder, None, model=object())
    assert out["annotated"] == 2 and out["parser_failed"] == 1
    assert out["per_field"]["subcategories"] == {"campaigns": 1, "exact": 1.0, "mean_jaccard": 1.0,
                                                 "precision": 1.0, "recall": 1.0}
    assert out["per_field"]["subject_tags"]["exact"] == 1.0  # both empty
