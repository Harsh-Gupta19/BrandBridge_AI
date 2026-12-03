"""D3: the committed deal-model-remap-v1 agreed with Supabase's bulk remap for only 368 of 820
creators. Supabase did not read posts: for each creator who held BARTER_PLUS_FEE it chose AFFILIATE
when the first 8 hex digits of md5(creator_id), as a fraction of 2**32, are at least 0.495 (inferred;
any cut-off in (0.49481, 0.49596] reproduces all 820 live values) and BARTER otherwise, kept PAID and
an existing BARTER, and never assigned GIFTING. That rule is OPT-IN (supabase_parity=True,
rules version deal-model-remap-v1-supabase-parity); the default stays the v1 evidence rule."""

import hashlib
from uuid import NAMESPACE_URL, UUID, uuid5

import pytest

from app.ml import deal_models as dm

IDS = [str(uuid5(NAMESPACE_URL, f"creator-{i}")) for i in range(300)]


def bucket(creator_id: str) -> float:
    return int(hashlib.md5(creator_id.encode()).hexdigest()[:8], 16) / 2**32


def supabase_model(creator_id: str) -> str:
    return "AFFILIATE" if bucket(creator_id) >= 0.495 else "BARTER"


def ev(posts=0, aff=0, gift=0, spons=0, reach=50_000) -> dm.CreatorEvidence:
    e = dm.CreatorEvidence()
    e.posts, e.affiliate_posts, e.gifting_posts, e.sponsored_posts, e.reach = (
        posts, aff, gift, spons, reach)
    return e


def gifting_evidence() -> dm.CreatorEvidence:
    return ev(posts=50, gift=9, reach=3_000)


# ---- the opt-in parity rule ---------------------------------------------------------------


def test_both_outcomes_occur_in_the_sample():
    assert {supabase_model(i) for i in IDS} == {"AFFILIATE", "BARTER"}


@pytest.mark.parametrize("creator_id", IDS)
def test_with_the_option_on_the_model_follows_the_hash_not_the_posts(creator_id):
    model, reason = dm.assign_creator(gifting_evidence(), creator_id=creator_id,
                                      supabase_parity=True)
    assert model == supabase_model(creator_id), reason


def test_a_creator_id_may_be_a_uuid_object():
    cid = IDS[0]
    assert dm.assign_creator(ev(), creator_id=UUID(cid), supabase_parity=True)[0] == (
        supabase_model(cid))


@pytest.mark.parametrize("before", [["BARTER_PLUS_FEE", "PAID"],
                                    ["BARTER", "BARTER_PLUS_FEE", "PAID"]])
def test_the_remapped_set_matches_what_supabase_holds(before):
    for cid in IDS[:60]:
        assigned, _ = dm.assign_creator(ev(), creator_id=cid, supabase_parity=True)
        expected = {"PAID", supabase_model(cid)} | ({"BARTER"} if "BARTER" in before else set())
        assert dm.remap_models(before, assigned) == [m for m in dm.SUPPORTED if m in expected]


def test_the_option_needs_a_creator_id():
    with pytest.raises(ValueError):
        dm.assign_creator(ev(), supabase_parity=True)


def test_the_option_has_its_own_rules_version():
    assert dm.rules_version() == "deal-model-remap-v1"
    assert dm.rules_version(supabase_parity=True) == "deal-model-remap-v1-supabase-parity"


# ---- the default is the v1 evidence rule, unchanged ---------------------------------------

V1_CASES = [  # the evidence and the answer origin/main gives (also in test_deal_models.py)
    (dict(posts=100, aff=3), "AFFILIATE"),
    (dict(posts=200, aff=3), "BARTER"),
    (dict(posts=100, aff=2, gift=2), "GIFTING"),
    (dict(posts=100, aff=5, gift=5), "AFFILIATE"),
    (dict(posts=10, reach=9_000), "GIFTING"),
    (dict(posts=10, spons=1, reach=9_000), "BARTER"),
    (dict(posts=0, reach=0), "GIFTING"),
    (dict(posts=0, reach=40_000), "BARTER"),
    (dict(posts=50, gift=9, reach=3_000), "GIFTING"),
]


@pytest.mark.parametrize(("facts", "expected"), V1_CASES)
def test_the_default_is_the_v1_evidence_rule_even_with_a_creator_id(facts, expected):
    without = dm.assign_creator(ev(**facts))
    with_id = [dm.assign_creator(ev(**facts), creator_id=cid) for cid in IDS[:25]]
    assert without[0] == expected
    assert all(result == without for result in with_id)  # the id is ignored, reason included


def test_the_default_reports_and_thresholds_are_unchanged():
    assert dm.RULES_VERSION == "deal-model-remap-v1"
    assert set(dm.thresholds_dict(dm.Thresholds())) == {
        "affiliate_posts", "affiliate_share", "gifting_posts", "nano_reach",
        "unknown_may_be_paid", "gifting_share_no_budget", "seed"}
