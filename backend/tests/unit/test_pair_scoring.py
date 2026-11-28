"""PairScoringService on an in-memory SQLite database: facts and vectors loaded from the tables,
the pool built once, pairs ranked by Sr, excluded pairs kept unscored, nothing written, and a
query count that does not grow with the number of creators.
"""

from __future__ import annotations

from sqlalchemy import event, func, select
from sqlalchemy.orm import sessionmaker

from app.core import content_policy
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_representation import CreatorRepresentation
from app.models.eligibility_exclusion import EligibilityExclusion
from app.models.match_score import MatchScore
from app.models.search_representation import CampaignRepresentation
from app.services.pair_scoring import PairScoringService
from tests.unit import test_eligibility_service as v3
from tests.unit import test_match_repo as repo_tests

db = repo_tests.db


def _world(db, creators=4):
    campaign = v3.campaign(db)
    people = [v3.creator(db, f"c{i}", followers=20_000 + 5_000 * i) for i in range(creators)]
    repo_tests.enrich(db, campaign, people)
    for row in list(db.scalars(select(CreatorRepresentation))) + list(
            db.scalars(select(CampaignRepresentation))):
        row.encoder_revision = content_policy.ENCODER_REVISION
    db.get(CampaignRequirement, campaign.id).collaboration_model = "PAID"
    db.commit()
    return campaign, people


def test_a_campaign_is_scored_ranked_and_nothing_is_written(db):
    campaign, people = _world(db)
    pricey = v3.creator(db, "pricey", rates=[("INSTAGRAM", "REEL", 900_000)])
    db.commit()
    scored = PairScoringService(db).score_campaign(campaign.id)
    assert len(scored.results) == 5 and len(scored.ranked) == 4
    assert scored.results[-1].creator_id == pricey.id and not scored.results[-1].scored
    ranks = [r.reciprocal_score for r in scored.ranked]
    assert ranks == sorted(ranks, reverse=True) and all(0 < r <= 1 for r in ranks)
    top = scored.ranked[0]
    assert top.components.versions.run_id == scored.run_id
    assert {r.components.versions.run_id for r in scored.results} == {scored.run_id}
    # the stub vectors are identical, so the profile similarity is the maximum
    assert top.semantic_score == 1.0
    assert top.components.versions.campaign_representation_version == "1"
    content = dict(top.components.content)
    intent = content.pop("intent")
    assert content == {
        "used": False, "reason": "models not active",
        "profile_sim": {"raw": 1.0, "value": 1.0, "note": None}}
    # intent is shown (what the campaign wants) but not used while the models are not active
    assert (intent["used"], intent["creator_shares"], intent["intent_fit"], intent["value"]) == (
        False, None, None, None)
    assert intent["wanted"]
    # the pool is every discoverable creator on the platforms, excluded ones too (Phase 7):
    # the same pool in both directions
    assert len(scored.pool.followers) == 5
    assert db.scalar(select(func.count()).select_from(MatchScore)) == 0
    assert db.scalar(select(func.count()).select_from(EligibilityExclusion)) == 0


def test_stored_vectors_of_another_revision_are_treated_as_missing(db):
    campaign, people = _world(db)
    for row in db.scalars(select(CreatorRepresentation)):
        row.encoder_revision = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
    db.commit()
    scored = PairScoringService(db).score_campaign(campaign.id)
    for result in scored.ranked:
        fit = next(f for f in result.components.brand if f.name == "content_fit")
        assert (fit.value, fit.confidence) == (0.5, 0.0)
        assert "another revision is stored" in fit.note


def _queries(creators: int) -> int:
    engine = repo_tests.make_engine()
    statements: list[str] = []
    with sessionmaker(autocommit=False, autoflush=False, bind=engine)() as session:
        campaign, _ = _world(session, creators)
        campaign_id = campaign.id
        session.expire_all()
        event.listen(engine, "before_cursor_execute",
                     lambda _c, _cur, statement, *_: statements.append(statement))
        scored = PairScoringService(session).score_campaign(campaign_id)
        assert len(scored.results) == creators
    engine.dispose()
    return len(statements)


def test_scoring_issues_the_same_number_of_queries_for_3_and_30_creators():
    few, many = _queries(3), _queries(30)
    assert few == many and few <= 20, (few, many)


def test_brief_once_flag_reads_the_brief_once_and_changes_no_result(db, monkeypatch):
    """T5_BRIEF_ONCE: same results, read_intents once per campaign instead of once per pair."""
    from app.core.config import settings
    from app.services import pair_engine

    campaign, _ = _world(db, creators=5)
    calls = {"n": 0}
    real = pair_engine.read_intents

    def counted(*args, **kwargs):
        calls["n"] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(pair_engine, "read_intents", counted)
    results = {}
    for flag in (False, True):
        monkeypatch.setattr(settings, "t5_brief_once", flag)
        calls["n"] = 0
        scored = PairScoringService(db).score_campaign(campaign.id, run_id="t5-brief-once")
        results[flag] = ([r.model_dump_json() for r in scored.results], calls["n"])
    (off, off_calls), (on, on_calls) = results[False], results[True]
    assert on == off
    assert off_calls == len(off) and on_calls == 1


def test_run_facts_cache_changes_no_result_is_never_modified_and_pickles(db):
    """T5_FACTS_ONCE: the same results for every campaign; the cache built once, unchanged by
    scoring (hash of its pickle before and after), picklable (M2) and absent from requests."""
    import pickle

    from app.services import eligibility_v4 as rules

    first, _ = _world(db, creators=4)
    others = [v3.campaign(db) for _ in range(2)]
    for row in others:
        db.get(CampaignRequirement, row.id).collaboration_model = "PAID"
    db.commit()
    ids = [first.id] + [c.id for c in others]

    def dump(scored):
        return [r.model_dump_json() for r in scored.results]

    plain = [dump(PairScoringService(db).score_campaign(i, run_id="t5-facts")) for i in ids]
    service = PairScoringService(db)
    assert service.run_facts_cache is None  # requests never have one
    service.use_run_facts_cache()
    service.eligibility_run(first.id)  # builds the cache, scores nothing
    cache = service.run_facts_cache
    assert isinstance(cache, rules.CreatorFactsCache) and len(cache.creators) == len(plain[0])
    before = cache.fingerprint()  # sha256 of the values
    cached = [dump(service.score_campaign(i, run_id="t5-facts")) for i in ids]
    assert cached == plain
    assert service.run_facts_cache is cache  # built once for the run
    assert cache.fingerprint() == before  # scoring changed no value in the cache
    copy = pickle.loads(pickle.dumps(cache))  # what an M2 worker would receive
    assert copy == cache and copy.fingerprint() == before
    assert b"freezegun" not in pickle.dumps(cache)


def test_evidence_lazy_light_results_are_bit_identical_and_full_equals_eager(db, monkeypatch):
    """T5_EVIDENCE_LAZY: every pair's status, Sb, Sc, Sr and coverage as floats equal to the full
    result's; full(result) is exactly the eager PairResult."""
    from app.core.config import settings

    campaign, _ = _world(db, creators=5)
    eager = PairScoringService(db).score_campaign(campaign.id, run_id="t5-lazy")
    monkeypatch.setattr(settings, "t5_evidence_lazy", True)
    lazy = PairScoringService(db).score_campaign(campaign.id, run_id="t5-lazy", lazy=True)
    assert lazy.lazy and not eager.lazy
    assert len(lazy.results) == len(eager.results)
    for light, full in zip(lazy.results, eager.results, strict=True):
        assert (light.creator_id, light.status, light.eligibility_status, light.scored) == (
            full.creator_id, full.status, full.eligibility_status, full.scored)
        for name in ("brand_side_score", "creator_side_score", "reciprocal_score",
                     "semantic_score"):
            assert repr(getattr(light, name)) == repr(getattr(full, name)), name
        if full.scored:
            assert light.components.coverage.model_dump() == full.components.coverage.model_dump()
            assert lazy.full(light).model_dump_json() == full.model_dump_json()
    # without the flag, lazy=True changes nothing
    monkeypatch.setattr(settings, "t5_evidence_lazy", False)
    assert not PairScoringService(db).score_campaign(campaign.id, lazy=True).lazy


def test_creator_tops_skipping_items_outside_the_current_top_keeps_the_final_top():
    import random

    from app.services.match_storage import CreatorTops

    rng = random.Random(7)
    for _ in range(200):
        items = [(rng.random(), f"campaign-{i}") for i in range(rng.randint(0, 30))]
        everything, skipping = CreatorTops(key=lambda it: it), CreatorTops(key=lambda it: it)
        for item in items:
            everything.add("c", item)
            if skipping.would_enter("c", item):
                skipping.add("c", item)
        assert skipping.top("c") == everything.top("c")


def test_run_inputs_cache_changes_no_result(db):
    """T5_INPUTS_ONCE: vectors, content signals and pools from the run give the same results for
    every campaign, alone and with the facts cache; requests never have one."""
    first, _ = _world(db, creators=4)
    others = [v3.campaign(db) for _ in range(2)]
    for row in others:
        db.get(CampaignRequirement, row.id).collaboration_model = "PAID"
    db.commit()
    ids = [first.id] + [c.id for c in others]

    def dump(scored):
        return [r.model_dump_json() for r in scored.results]

    plain = [dump(PairScoringService(db).score_campaign(i, run_id="t5-inputs")) for i in ids]
    for facts_too in (False, True):
        service = PairScoringService(db)
        assert service._run_inputs is None
        service.use_run_inputs_cache()
        if facts_too:
            service.use_run_facts_cache()
        cached = [dump(service.score_campaign(i, run_id="t5-inputs")) for i in ids]
        assert cached == plain, facts_too
        assert service._run_inputs is not None and service._run_inputs.pools


def test_rules_vec_on_a_request_builds_its_own_table_and_changes_no_result(db, monkeypatch):
    """T5_RULES_VEC without a run cache (a request, e.g. the confirm): a table from the request's
    own facts, for that call only; every result equals the per-pair rules'."""
    from app.core.config import settings

    first, _ = _world(db, creators=5)
    others = [v3.campaign(db) for _ in range(2)]
    for row in others:
        db.get(CampaignRequirement, row.id).collaboration_model = "PAID"
    db.commit()
    for campaign_id in [first.id] + [c.id for c in others]:
        monkeypatch.setattr(settings, "t5_rules_vec", False)
        plain = PairScoringService(db).score_campaign(campaign_id, run_id="t5-vec")
        monkeypatch.setattr(settings, "t5_rules_vec", True)
        service = PairScoringService(db)
        vec = service.score_campaign(campaign_id, run_id="t5-vec")
        assert getattr(service, "_table", None) is None  # nothing kept on a request
        assert [r.model_dump_json() for r in vec.results] == [
            r.model_dump_json() for r in plain.results]
        assert vec.run.pairs == plain.run.pairs
