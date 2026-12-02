"""HY loader reads (SQLite): per-post values of the active models, best_post from stored vectors,
and PairScoringService.campaign_alignment over the whole pool."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pytest

from app.core import content_policy
from app.models.campaign_requirement import CampaignRequirement
from app.models.content_intelligence import ContentItemEmbedding, ContentItemPrediction
from app.repositories.content_alignment_repo import ContentAlignmentRepository
from app.services import campaign_content_requirements as ccr
from app.services import content_alignment as ca
from app.services.pair_scoring import PairScoringService
from tests.support.content_db import creator, register


@pytest.fixture
def db(content_db):
    return content_db


def _models(db):
    return register(db, "OUTPUT01", "COMMERCIAL_INTENT", OUTPUT01=ca.HY_MODELS["OUTPUT01"],
                    COMMERCIAL_INTENT=ca.HY_MODELS["COMMERCIAL_INTENT"])


def _predict(db, models, item, profile, *, sub, status="COMPLETED", commercial="organic"):
    o1 = ContentItemPrediction(
        id=uuid4(), content_item_id=item.id, creator_id=profile.id,
        model_version_id=models["OUTPUT01"].id, output_type="OUTPUT01", status=status,
        input_hash="h", label="unclear" if status == "GATED" else sub.split("__")[0],
        sublabel=None if status == "GATED" else sub,
        result={} if status == "GATED" else {
            "subcategory_score": 0.9, "editorial_formats": [{"id": "review", "score": 0.7}],
            "intent": {"id": "inform", "score": 0.8}, "subject_tags": []})
    db.add(o1)
    db.flush()
    db.add(ContentItemPrediction(
        id=uuid4(), content_item_id=item.id, creator_id=profile.id,
        model_version_id=models["COMMERCIAL_INTENT"].id, output_type="COMMERCIAL_INTENT",
        status="COMPLETED", input_hash="h", label=commercial, label_score=0.9, result={},
        dependency_prediction_id=o1.id))


def _vector(db, model, item, profile, head):
    db.add(ContentItemEmbedding(id=uuid4(), content_item_id=item.id, creator_id=profile.id,
                                model_version_id=model.id, embedding_role="query", input_hash="h",
                                embedding=[*head, *([0.0] * (384 - len(head)))]))


def test_post_values_and_best_post(db):
    models = _models(db)
    profile, items = creator(db, ["a", "b", "c", "d"])
    for item in items[:3]:
        _predict(db, models, item, profile, sub="beauty_and_personal_care__makeup")
    _predict(db, models, items[3], profile, sub="x", status="GATED")
    heads = [(1.0, 0.0), (0.0, 1.0), (1.0, 1.0), (1.0, 0.0)]
    for item, head in zip(items, heads, strict=True):
        _vector(db, models["OUTPUT01"], item, profile, head)
    db.commit()
    repo = ContentAlignmentRepository(db)
    posts = repo.post_values([profile.id], models["OUTPUT01"].id, models["COMMERCIAL_INTENT"].id)
    assert len(posts[profile.id]) == 4
    ev = ca.creator_evidence(posts[profile.id])
    assert len(ev["subcategory"]) == 3 and len(ev["commercial_intent"]) == 4  # gated: commercial only
    requirement = [1.0, 0.0, *([0.0] * 382)]
    best = repo.best_post_raw([profile.id], requirement, models["OUTPUT01"].id)
    # the gated post's vector is left out: cosines 1, 0 and 1/sqrt(2) -> mean of all three
    assert best[profile.id] == pytest.approx((1.0 + 0.0 + 1 / np.sqrt(2)) / 3)
    assert repo.best_post_raw([profile.id], None, models["OUTPUT01"].id) == {profile.id: None}


class _Repo:
    def __init__(self, requirements):
        self._requirements = requirements
        self.pools = []

    def requirements(self, _campaign_id):
        return self._requirements

    def post_values(self, pool, *_ids):
        self.pools.append(list(pool))
        return {p: [ca.PostValues(completed=True, subcategory=("s1", 1.0))] for p in pool[:-1]}

    def best_post_raw(self, pool, vector, _o1):
        return {p: None for p in pool}


def _service(models, requirements, scorable):
    s = PairScoringService.__new__(PairScoringService)
    s._config = SimpleNamespace(scoring=SimpleNamespace(hybrid=None), eligibility=None,
                                files={"eligibility": SimpleNamespace(sha256="x")})
    s._content = SimpleNamespace(active_models=lambda: models)
    s._alignment_repo = _Repo(requirements)
    s._alignments = {}
    calls = []
    s._eligibility = SimpleNamespace(creator_facts=lambda campaigns: calls.append("all") or [])
    return s, calls, scorable


def test_campaign_alignment_uses_the_whole_pool_and_the_pinned_models(monkeypatch):
    from app.services import pair_scoring as ps

    pool = {uuid4() for _ in range(3)}
    run = SimpleNamespace(scorable=pool)
    monkeypatch.setattr(ps.rules, "evaluate_all", lambda *a, **k: run)
    good = {t: SimpleNamespace(id=uuid4(), model_version=v) for t, v in ca.HY_MODELS.items()}
    req = _requirements(subcategories=["s1"])
    ccr.store(req, ca.requirement_fields(req), {}, source=ccr.SOURCE_ANNOTATION, brief_sha256=None)
    ccr.refresh_vector(req, FakeEncoder())
    campaign = SimpleNamespace(campaign_id=uuid4())
    s, calls, _ = _service(good, req, pool)
    aligned, reason = s.campaign_alignment(campaign)  # no run given: the full run is evaluated
    assert reason is None and calls == ["all"] and set(aligned) == pool
    # one post: e(n) = 0.1, sub = 0.1 x 1 + 0.9 x 0.5; the creator without posts gets that minimum
    assert sorted(a.value for a in aligned.values()) == pytest.approx([0.55, 0.55, 0.55])
    assert sum(a.no_posts for a in aligned.values()) == 1
    assert s.campaign_alignment(campaign) is s._alignments[campaign.campaign_id]  # cached
    old = {t: SimpleNamespace(id=uuid4(), model_version="old") for t in ca.HY_MODELS}
    s2, _, _ = _service(old, req, pool)
    assert s2.campaign_alignment(campaign)[0] is None
    for row, why in ((_requirements(), "no content requirements yet"),
                     (None, "no campaign requirements")):
        s3, _, _ = _service(good, row, pool)
        assert s3.campaign_alignment(campaign) == (None, why)
    pending = _requirements()
    ccr.CampaignContentRequirements._mark_pending(pending, "sha", "timed out")
    assert _service(good, pending, pool)[0].campaign_alignment(campaign) == (
        None, "content requirements are still being read")
    req.intents = ["teach"]  # the text changed, the vector did not
    assert _service(good, req, pool)[0].campaign_alignment(campaign) == (
        None, "requirement vector is missing or not current")


class FakeEncoder:
    revision = content_policy.ENCODER_REVISION

    def query(self, text):
        return np.full(384, 0.05, dtype=np.float32)


def _requirements(**kw):
    base = dict(campaign_id=uuid4(), platforms=["INSTAGRAM"], content_types=["INSTAGRAM_REEL"],
                preferred_categories=[], extraction_confidence={},
                **{f: [] for f in ccr.FIELDS})
    return CampaignRequirement(**{**base, **kw})
