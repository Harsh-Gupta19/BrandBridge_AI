"""Discovery stages 1 + 2 orchestration (the pgvector query itself needs Postgres and is
exercised by scripts/run_discovery.py; here it is a fake)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.models.enums import EligibilityStatus
from app.services.discovery import DiscoveryError, DiscoveryService
from app.services.eligibility import Decision, EligibilityError, EligibilityResult, Rule


class _Repr:
    def __init__(self, version="multilingual-e5-small/camp-r1"):
        self.representation_version = version
        self.embedding = [1.0] + [0.0] * 383
        self.text_source = "PRODUCT"


def _result(campaign_id, passing, review, failing):
    decisions = {c: [] for c in passing}
    decisions |= {
        c: [Decision(Rule.BUDGET, EligibilityStatus.REVIEW_REQUIRED, "over", 0.4)] for c in review
    }
    decisions |= {c: [Decision(Rule.LANGUAGE, EligibilityStatus.FAIL, "no", 1.0)] for c in failing}
    return EligibilityResult(
        campaign_id=campaign_id, rule_version="eligibility-v4", decisions=decisions
    )


@pytest.fixture()
def service(monkeypatch):
    """A DiscoveryService whose repositories and eligibility are fakes."""
    svc = DiscoveryService.__new__(DiscoveryService)
    svc._db = None
    campaign_id = uuid4()
    passing = [uuid4() for _ in range(3)]
    review = [uuid4()]
    failing = [uuid4(), uuid4()]
    calls = {}

    class Campaigns:
        def get(self, cid):
            return object() if cid == campaign_id else None

    class Representations:
        current = _Repr()

        def current_campaign(self, cid):
            return self.current if cid == campaign_id else None

        def nearest_creators(self, vector, *, limit, exclude_ids, ef_search):
            calls["limit"], calls["exclude"], calls["ef"] = limit, set(exclude_ids), ef_search
            # the "index" returns everyone nearest-first, excluded ones filtered as Postgres would
            ordered = [(failing[0], 0.99), (passing[0], 0.95), (review[0], 0.93), (passing[1], 0.90),
                       (failing[1], 0.89), (passing[2], 0.80)]  # fmt: skip
            rows = [
                (cid, cos, "multilingual-e5-small/src-v2")
                for cid, cos in ordered
                if cid not in calls["exclude"]
            ]
            return rows[:limit]

        def count_current(self):
            return 6

    class Eligibility:
        def run_for_campaign(self, cid, *, persist):
            calls["persist"] = persist
            return _result(cid, passing, review, failing)

    svc._campaigns = Campaigns()
    svc._representations = Representations()
    svc._eligibility = Eligibility()
    return svc, campaign_id, passing, review, failing, calls


def test_pool_removes_excluded_keeps_review_and_respects_top_n(service) -> None:
    svc, campaign_id, passing, review, failing, calls = service
    pool = svc.retrieve_candidates(campaign_id, top_n=3)
    assert calls["limit"] == 3 and calls["exclude"] == set(failing) and calls["ef"] == 200
    assert calls["persist"] is True
    assert pool.creator_ids == [passing[0], review[0], passing[1]]
    assert [c.rank for c in pool.candidates] == [1, 2, 3]
    assert pool.candidates[1].eligibility_status == EligibilityStatus.REVIEW_REQUIRED
    assert pool.candidates[0].semantic_score == 0.95
    assert (pool.excluded, pool.review, pool.searched, pool.top_n) == (2, 1, 6, 3)
    assert pool.campaign_representation_version == "multilingual-e5-small/camp-r1"
    assert pool.representation_version == "multilingual-e5-small/src-v2"
    assert pool.rule_version == "eligibility-v4"


def test_dry_run_does_not_persist_and_default_top_n_is_the_setting(service, monkeypatch) -> None:
    svc, campaign_id, *_rest, calls = service
    monkeypatch.setattr("app.services.discovery.settings.recommendation_top_n", 75)
    svc.retrieve_candidates(campaign_id, persist_exclusions=False)
    assert calls["persist"] is False and calls["limit"] == 75


def test_errors_are_plain_words(service) -> None:
    svc, campaign_id, *_ = service
    with pytest.raises(DiscoveryError, match="not found"):
        svc.retrieve_candidates(uuid4())
    svc._representations.current = None
    with pytest.raises(DiscoveryError, match="no vector yet"):
        svc.retrieve_candidates(campaign_id)
    svc._representations.current = _Repr()

    class Unconfirmed:
        def run_for_campaign(self, cid, *, persist):
            raise EligibilityError("The brief hasn't been checked yet.")

    svc._eligibility = Unconfirmed()
    with pytest.raises(DiscoveryError, match="checked yet"):
        svc.retrieve_candidates(campaign_id)
