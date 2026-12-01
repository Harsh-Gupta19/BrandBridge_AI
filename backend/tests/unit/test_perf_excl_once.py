"""Topic 8 E8: with PERF_EXCL_ONCE the E03 recovery suggestions score every relaxable rule's
creators in one score_campaign call instead of one per rule, with the same suggestions. Off by
default.
"""

from __future__ import annotations

from uuid import uuid4

from app.core.config import Settings, settings
from app.services import eligibility_v4 as rules
from app.services.discovery import DiscoveryService
from app.services.pair_scoring import PairScoringService, relax
from tests.unit import test_discovery
from tests.unit.test_discovery import owner, world

db = test_discovery.db  # the same in-memory database fixture


def suggestions_and_calls(db, monkeypatch, campaign_id, *, once: bool):
    monkeypatch.setattr(settings, "perf_excl_once", once)
    calls = []
    real = PairScoringService.score_campaign

    def counting(self, *a, **k):
        calls.append(k.get("relax_rule"))
        return real(self, *a, **k)
    monkeypatch.setattr(PairScoringService, "score_campaign", counting)
    out = DiscoveryService(db).recovery_suggestions(campaign_id)
    monkeypatch.setattr(PairScoringService, "score_campaign", real)
    return out, calls


def test_one_scoring_call_gives_the_same_suggestions(db, monkeypatch):
    campaign, *_ = world(db, rates=(7000, 7000, 20000))  # one only-BUDGET, one only-GEOGRAPHY
    DiscoveryService(db).generate_for_campaign(campaign.id, owner(db, campaign))

    per_rule, per_rule_calls = suggestions_and_calls(db, monkeypatch, campaign.id, once=False)
    once, once_calls = suggestions_and_calls(db, monkeypatch, campaign.id, once=True)

    assert {s.rule for s in per_rule} == {"BUDGET", "GEOGRAPHY"}
    assert once == per_rule
    assert sorted(per_rule_calls) == ["BUDGET", "GEOGRAPHY"]
    assert once_calls == [{"BUDGET", "GEOGRAPHY"}]


def test_nothing_to_relax_scores_nothing(db, monkeypatch):
    monkeypatch.setattr(settings, "perf_excl_once", True)
    service = DiscoveryService(db)

    def never(*_a, **_k):
        raise AssertionError("score_campaign called with nothing to relax")
    monkeypatch.setattr(PairScoringService, "score_campaign", never)

    assert service._shadow_rankings(uuid4(), {}) == {}


def outcome(code: str, result: rules.Outcome) -> rules.RuleOutcome:
    return rules.RuleOutcome(code=code, outcome=result, reason="")


def pair(*fails: str) -> rules.PairResult:
    outcomes = tuple(outcome(c, rules.Outcome.FAIL) for c in fails) + (
        outcome("LANGUAGE", rules.Outcome.PASS),)
    status = rules.PairStatus.EXCLUDED if fails else rules.PairStatus.ELIGIBLE
    return rules.PairResult(uuid4(), uuid4(), outcomes, status)


def test_relaxing_several_rules_is_relaxing_each_pairs_own_rule():
    budget, geo, both, fine = pair("BUDGET"), pair("GEOGRAPHY"), pair("BUDGET", "GEOGRAPHY"), pair()
    run = rules.EligibilityRun(uuid4(), "v4", "sha",
                               {p.creator_id: p for p in (budget, geo, both, fine)})

    many = relax(run, {"BUDGET", "GEOGRAPHY"})

    assert many.pairs[budget.creator_id] == relax(run, "BUDGET").pairs[budget.creator_id]
    assert many.pairs[geo.creator_id] == relax(run, "GEOGRAPHY").pairs[geo.creator_id]
    assert many.pairs[budget.creator_id].status == rules.PairStatus.REVIEW
    assert many.pairs[both.creator_id] is both  # two FAILs: still excluded
    assert many.pairs[fine.creator_id] is fine
    assert relax(run, {"PLATFORM"}).pairs == run.pairs


def test_the_setting_is_off_by_default():
    assert Settings.model_fields["perf_excl_once"].default is False
