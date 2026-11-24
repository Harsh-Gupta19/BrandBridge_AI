"""deal-model-remap-v1 (app/ml/deal_models.py): pure rules, no database."""

from app.ml import deal_models as dm


def ev(posts=0, aff=0, gift=0, spons=0, reach=50_000):
    return dm.CreatorEvidence(posts, aff, gift, spons, reach)


def test_post_signals():
    e = dm.CreatorEvidence()
    e.add_post("Use my code PRIYA10 for 10% off", False, None)
    e.add_post("#gifted by the lovely team, PR package unboxing", False, None)
    e.add_post("Morning routine #ad", False, None)
    e.add_post("Just a walk", True, None)  # marked SPONSORED
    e.add_post("Brand day", False, "Nykaa")
    e.add_post("Shop it here amzn.to/xyz", False, None)
    assert (e.posts, e.affiliate_posts, e.gifting_posts, e.sponsored_posts) == (6, 2, 1, 3)


def test_creator_rule_order_and_thresholds():
    assert dm.assign_creator(ev(posts=100, aff=3))[0] == "AFFILIATE"
    assert dm.assign_creator(ev(posts=200, aff=3))[0] == "BARTER"  # 1.5 % < 2 %
    assert dm.assign_creator(ev(posts=100, aff=2, gift=2))[0] == "GIFTING"
    assert dm.assign_creator(ev(posts=100, aff=5, gift=5))[0] == "AFFILIATE"  # affiliate wins
    assert dm.assign_creator(ev(posts=10, reach=9_000))[0] == "GIFTING"  # nano, never sponsored
    assert dm.assign_creator(ev(posts=10, spons=1, reach=9_000))[0] == "BARTER"
    assert dm.assign_creator(ev(posts=0, reach=0))[0] == "GIFTING"  # no posts, nano
    assert dm.assign_creator(ev(posts=0, reach=40_000))[0] == "BARTER"
    t = dm.Thresholds(affiliate_posts=2)
    assert dm.assign_creator(ev(posts=50, aff=2), t)[0] == "AFFILIATE"


def test_remap_keeps_paid_and_drops_the_legacy_value():
    assert dm.remap_models(["PAID", "BARTER_PLUS_FEE"], "AFFILIATE") == ["PAID", "AFFILIATE"]
    assert dm.remap_models(["PAID", "BARTER", "BARTER_PLUS_FEE"], "BARTER") == ["PAID", "BARTER"]
    assert dm.remap_models(["BARTER_PLUS_FEE"], "GIFTING") == ["PAID", "GIFTING"]  # fee -> PAID


def test_campaign_rules():
    f = dm.CampaignFacts
    assert dm.assign_campaign(f("PAID")) == ("PAID", "source", "campaign pipeline deal type")
    assert dm.assign_campaign(f("BARTER_PLUS_FEE", promo_code=True))[:2] == ("AFFILIATE", "remap")
    assert dm.assign_campaign(f("BARTER_PLUS_FEE", commission_pct=10))[0] == "AFFILIATE"
    assert (
        dm.assign_campaign(f("BARTER_PLUS_FEE", brief="Code GROWTH15 use karna hai"))[0]
        == "AFFILIATE"
    )
    assert dm.assign_campaign(f("BARTER_PLUS_FEE", brief="We send a PR kit"))[0] == "GIFTING"
    assert dm.assign_campaign(f("BARTER_PLUS_FEE", brief="1 Reel, fee + product"))[0] == "BARTER"
    unknown = dm.assign_campaign
    assert unknown(f(brief="10% commission per sale"))[:2] == ("AFFILIATE", "inferred")
    assert unknown(f(brief="Budget: barter only, no fee."))[0] == "BARTER"
    picks = [unknown(f(brief="A launch.", campaign_id=f"c{i}"))[0] for i in range(400)]
    assert set(picks) == {"BARTER", "GIFTING"}  # no budget, no rate: seeded synthetic choice
    assert 0.25 < picks.count("GIFTING") / 400 < 0.45
    assert unknown(f(brief="A launch.", campaign_id="c7")) == unknown(
        f(brief="A launch.", campaign_id="c7")
    )
    assert unknown(f(brief="A launch.", budget_max=50_000))[0] == "PAID"
    no_paid = dm.Thresholds(unknown_may_be_paid=False)
    assert unknown(f(brief="A launch.", budget_max=50_000), no_paid)[0] == "BARTER"


def test_reports():
    s = dm.creator_sensitivity([ev(posts=100, aff=3), ev(posts=10, reach=8_000)])
    assert s["base"] == {"AFFILIATE": 1, "GIFTING": 1} and s["affiliate_posts+1"]["BARTER"] == 1
    a = dm.inference_agreement(
        [dm.CampaignFacts("BARTER", brief="barter only"), dm.CampaignFacts("PAID", budget_max=1.0)]
    )
    assert a["agreement"] == 1.0 and a["campaigns"] == 2
    idx = dm.source_index(
        {"campaigns": [{"campaign": {"id": "c1"}, "_meta": {"compensation_type": "PAID"}}]}
    )
    assert idx == {"c1": {"compensation_type": "PAID"}}
