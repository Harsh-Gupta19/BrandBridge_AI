"""The 0018 campaign terms on D08: collaboration_model, deliverables with counts, strict_budget.

Schema validation, the confirm round trip, and that a client which only knows `content_types`
still works. Uses the campaign API fixtures (in-memory SQLite).
"""

import pytest
from pydantic import ValidationError

from app.schemas.campaign import DeliverableCount, RequirementsCheck, RequirementsOut
from app.services.campaign import settle_deliverables
from tests.unit import test_campaign_api as base

client = base.client
session_factory = base.session_factory

REEL3 = {"content_type": "INSTAGRAM_REEL", "count": 3}
STORY2 = {"content_type": "INSTAGRAM_STORY", "count": 2}


# ---- schema ------------------------------------------------------------------------------


def test_defaults_are_what_an_older_client_gets():
    fields = RequirementsCheck()
    assert fields.collaboration_model is None
    assert fields.deliverables == [] and fields.strict_budget is False
    assert RequirementsOut().model_dump()["deliverables"] == []


def test_the_four_deal_models_are_accepted_and_others_refused():
    for model in ("PAID", "AFFILIATE", "BARTER", "GIFTING"):
        assert RequirementsCheck(collaboration_model=model).collaboration_model == model
    for bad in ("BARTER_PLUS_FEE", "paid", "FREE", ""):
        with pytest.raises(ValidationError):
            RequirementsCheck(collaboration_model=bad)


@pytest.mark.parametrize("count", [0, 21, -1, 1.5, "many"])
def test_a_count_outside_1_to_20_is_refused(count):
    with pytest.raises(ValidationError):
        DeliverableCount(content_type="INSTAGRAM_REEL", count=count)


def test_deliverable_lines_are_validated():
    ok = RequirementsCheck(deliverables=[REEL3, {"content_type": "YOUTUBE_VIDEO", "count": 20}])
    assert [(d.content_type.value, d.count) for d in ok.deliverables] == [
        ("INSTAGRAM_REEL", 3), ("YOUTUBE_VIDEO", 20)]
    with pytest.raises(ValidationError, match="listed twice"):
        RequirementsCheck(deliverables=[REEL3, {"content_type": "INSTAGRAM_REEL", "count": 1}])
    with pytest.raises(ValidationError):
        RequirementsCheck(deliverables=[{"content_type": "REEL", "count": 1}])  # not a Deliverable
    with pytest.raises(ValidationError):
        RequirementsCheck(deliverables=[{**REEL3, "note": "x"}])  # unknown key
    with pytest.raises(ValidationError):  # at most 20 lines
        RequirementsCheck(deliverables=[REEL3] * 21)
    with pytest.raises(ValidationError):
        RequirementsCheck(strict_budget="perhaps")


def test_content_types_follow_the_deliverables():
    reels, stories = ["INSTAGRAM_REEL"], ["INSTAGRAM_REEL", "INSTAGRAM_STORY"]
    # An older client: no deliverables, content types as sent.
    assert settle_deliverables(reels, [], []) == (reels, [])
    assert settle_deliverables(reels, [], [REEL3]) == (reels, [])
    # Deliverables sent: their distinct types, in order, whatever content_types said.
    assert settle_deliverables([], [REEL3, STORY2], []) == (stories, [REEL3, STORY2])
    assert settle_deliverables(["YOUTUBE_VIDEO"], [REEL3, STORY2], [REEL3]) == (
        stories, [REEL3, STORY2])
    # The page echoed the stored deliverables and the person edited content types: those win.
    assert settle_deliverables(["INSTAGRAM_STORY", "YOUTUBE_SHORT"], [REEL3, STORY2],
                               [REEL3, STORY2]) == (
        ["INSTAGRAM_STORY", "YOUTUBE_SHORT"],
        [STORY2, {"content_type": "YOUTUBE_SHORT", "count": 1}])
    # Echoed and unchanged: nothing moves.
    assert settle_deliverables(stories, [REEL3, STORY2], [REEL3, STORY2]) == (
        stories, [REEL3, STORY2])


# ---- D08 round trip ------------------------------------------------------------------------


def _parsed(client):
    headers = base.sign_up(client, "aarav@aurumfoods.in")
    product_id = base.complete_brand(client, headers)["products"][0]["id"]
    parsed = client.post(
        "/api/v1/campaigns",
        json={"step": "DESCRIBE", "describe": base.describe(product_id), "read_brief": True},
        headers=headers,
    )
    assert parsed.status_code == 201, parsed.text
    return headers, parsed.json()


def _confirm(client, headers, campaign, **requirements):
    check = base.check_from(campaign)
    check["requirements"].update(requirements)
    return client.put(
        f"/api/v1/campaigns/{campaign['id']}",
        json={"step": "CHECK_BRIEF", "check": check}, headers=headers,
    )


def test_the_terms_are_confirmed_stored_and_returned(client, session_factory):
    from uuid import UUID

    from app.models.campaign_requirement import CampaignRequirement

    headers, parsed = _parsed(client)
    read = parsed["requirements"]
    assert (read["collaboration_model"], read["deliverables"], read["strict_budget"]) == (
        None, [], False)

    ready = _confirm(client, headers, parsed, collaboration_model="BARTER",
                     deliverables=[REEL3, STORY2], strict_budget=True)
    assert ready.status_code == 200, ready.text
    body = ready.json()
    terms = body["requirements"]
    assert body["status"] == "READY" and terms["confirmed_at"]
    assert terms["collaboration_model"] == "BARTER" and terms["strict_budget"] is True
    assert terms["deliverables"] == [REEL3, STORY2]
    # content_types (and the campaign's formats) are the deliverables' distinct types.
    assert terms["content_types"] == ["INSTAGRAM_REEL", "INSTAGRAM_STORY"]
    assert body["content_formats"] == ["INSTAGRAM_REEL", "INSTAGRAM_STORY"]

    with session_factory() as db:
        row = db.get(CampaignRequirement, UUID(body["id"]))
        assert row.collaboration_model == "BARTER" and row.strict_budget is True
        assert row.deliverables == [REEL3, STORY2]
        assert row.content_types == ["INSTAGRAM_REEL", "INSTAGRAM_STORY"]
        assert row.confirmed_at is not None and row.confirmed_by_user_id is not None

    again = client.get(f"/api/v1/campaigns/{body['id']}", headers=headers).json()
    assert again["requirements"] == terms


def test_an_older_client_that_sends_only_content_types_still_works(client):
    headers, parsed = _parsed(client)
    check = base.check_from(parsed)
    for name in ("collaboration_model", "deliverables", "strict_budget"):
        check["requirements"].pop(name)  # a client that has never heard of them
    check["requirements"]["content_types"] = ["INSTAGRAM_REEL", "YOUTUBE_SHORT"]
    ready = client.put(
        f"/api/v1/campaigns/{parsed['id']}", json={"step": "CHECK_BRIEF", "check": check},
        headers=headers,
    )
    assert ready.status_code == 200, ready.text
    terms = ready.json()["requirements"]
    assert terms["content_types"] == ["INSTAGRAM_REEL", "YOUTUBE_SHORT"]
    assert (terms["collaboration_model"], terms["deliverables"], terms["strict_budget"]) == (
        None, [], False)


def test_the_current_page_echo_keeps_the_terms_and_follows_edited_content_types(client):
    """D08 today sends back the requirements it was shown and only edits content_types."""
    headers, parsed = _parsed(client)
    first = _confirm(client, headers, parsed, collaboration_model="PAID",
                     deliverables=[REEL3, STORY2]).json()
    echoed = _confirm(client, headers, first,
                      content_types=["INSTAGRAM_STORY", "YOUTUBE_SHORT"]).json()["requirements"]
    assert echoed["collaboration_model"] == "PAID"
    assert echoed["content_types"] == ["INSTAGRAM_STORY", "YOUTUBE_SHORT"]
    assert echoed["deliverables"] == [STORY2, {"content_type": "YOUTUBE_SHORT", "count": 1}]


def test_bad_terms_are_refused_with_422(client):
    headers, parsed = _parsed(client)
    for change, words in (
        ({"collaboration_model": "BARTER_PLUS_FEE"}, "BARTER_PLUS_FEE"),
        ({"deliverables": [REEL3, {"content_type": "INSTAGRAM_REEL", "count": 2}]},
         "listed twice"),
        ({"deliverables": [{"content_type": "INSTAGRAM_REEL", "count": 0}]}, "greater than or"),
        ({"deliverables": [{"content_type": "INSTAGRAM_REEL", "count": 21}]}, "less than or"),
        ({"deliverables": [{"content_type": "TIKTOK_VIDEO", "count": 1}]}, "TIKTOK_VIDEO"),
    ):
        refused = _confirm(client, headers, parsed, **change)
        assert refused.status_code == 422 and words in refused.text, refused.text
    unchanged = client.get(f"/api/v1/campaigns/{parsed['id']}", headers=headers).json()
    assert unchanged["status"] == "PARSED" and unchanged["requirements"]["deliverables"] == []


def test_reading_the_brief_again_clears_the_counts_but_keeps_the_deal(client):
    headers, parsed = _parsed(client)
    ready = _confirm(client, headers, parsed, collaboration_model="AFFILIATE",
                     deliverables=[REEL3], strict_budget=True).json()
    reread = client.put(
        f"/api/v1/campaigns/{ready['id']}",
        json={"step": "DESCRIBE", "describe": base.describe(ready["product_id"]),
              "read_brief": True},
        headers=headers,
    ).json()
    terms = reread["requirements"]
    assert terms["confirmed_at"] is None and terms["deliverables"] == []
    assert terms["collaboration_model"] == "AFFILIATE" and terms["strict_budget"] is True


# ---- older content types, on read ---------------------------------------------------------


@pytest.mark.parametrize(("stored", "current"), [
    ("REEL", "INSTAGRAM_REEL"), ("STORY", "INSTAGRAM_STORY"), ("POST", "INSTAGRAM_POST"),
    ("CAROUSEL", "INSTAGRAM_CAROUSEL"), ("SHORT", "YOUTUBE_SHORT"), ("VIDEO", "YOUTUBE_VIDEO"),
])
def test_an_older_content_type_reads_as_the_current_one(stored, current):
    from app.core.content_types import current_content_type
    from app.schemas.campaign import CampaignOut

    assert current_content_type(stored) == current_content_type(stored.lower()) == current
    out = RequirementsOut(content_types=[stored, current],
                          deliverables=[{"content_type": stored, "count": 2}])
    assert [t.value for t in out.content_types] == [current]  # no repeat
    assert out.deliverables[0].content_type.value == current and out.deliverables[0].count == 2
    formats = CampaignOut.__pydantic_decorators__.field_validators[
        "older_formats_read_as_current"].func([stored])
    assert formats == [current]


def test_current_values_are_unchanged_and_an_unknown_one_is_refused_by_name():
    from app.core import content_types as ct
    from app.ml.labels import rubric_v2
    from app.schemas.campaign import Deliverable

    assert list(ct.DELIVERABLES) == [d.value for d in Deliverable]
    assert ct.LEGACY_CONTENT_TYPES is rubric_v2.CT  # one mapping, the rubric engine's
    assert all(ct.current_content_type(d) == d for d in ct.DELIVERABLES)
    assert all(ct.current_content_type(word) in ct.DELIVERABLES for word in rubric_v2.CT)
    assert ct.current_content_types(None) == []
    for unknown in ("TIKTOK_VIDEO", "INTEGRATION", "", "REELS"):
        with pytest.raises(ValueError, match="not a content type we know"):
            ct.current_content_type(unknown)
    with pytest.raises(ValidationError, match="TIKTOK_VIDEO"):
        RequirementsOut(content_types=["REEL", "TIKTOK_VIDEO"])
    # Writes stay strict: D08 sends current values only.
    with pytest.raises(ValidationError):
        RequirementsCheck(content_types=["REEL"])


def test_the_loader_context_gives_current_content_types():
    from app.models.campaign_requirement import CampaignRequirement
    from app.repositories.match_repo import CampaignContext

    requirements = CampaignRequirement(content_types=["REEL", "INSTAGRAM_REEL", "VIDEO"],
                                       deliverables=[{"content_type": "STORY", "count": 2}])
    context = CampaignContext(campaign=None, requirements=requirements, brand=None, product=None)
    assert context.content_types == ["INSTAGRAM_REEL", "YOUTUBE_VIDEO"]
    assert context.deliverables == [{"content_type": "INSTAGRAM_STORY", "count": 2}]
    empty = CampaignContext(campaign=None, requirements=None, brand=None, product=None)
    assert empty.content_types == [] and empty.deliverables == []


def test_consideration_reads_as_awareness_and_other_objectives_are_unchanged():
    from types import SimpleNamespace

    from app.core.content_types import current_objective
    from app.repositories.match_repo import CampaignContext
    from app.schemas.campaign import CampaignObjective, CampaignOut

    assert current_objective("CONSIDERATION") == "AWARENESS"
    assert current_objective(None) is None
    assert all(current_objective(o.value) == o.value for o in CampaignObjective)
    assert current_objective("VIRALITY") == "VIRALITY"  # left for the enum to refuse
    read = CampaignOut.__pydantic_decorators__.field_validators[
        "older_objective_reads_as_current"].func
    assert read("CONSIDERATION") == "AWARENESS" and read("SALES") == "SALES"
    context = CampaignContext(campaign=SimpleNamespace(objective="CONSIDERATION"),
                              requirements=None, brand=None, product=None)
    assert context.objective == "AWARENESS"


def test_the_brief_reader_suggests_deliverable_counts_for_the_brand_to_confirm(client):
    from app.services.brief_reader import read_deliverable_counts

    assert read_deliverable_counts("3 Reels and 2 stories, plus one YouTube short") == [
        {"content_type": "INSTAGRAM_REEL", "count": 3},
        {"content_type": "INSTAGRAM_STORY", "count": 2},
        {"content_type": "YOUTUBE_SHORT", "count": 1}]
    assert read_deliverable_counts("25 reels and stories") == []  # 1-20 only
    assert read_deliverable_counts(None) == []
    headers, parsed = _parsed(client)  # BRIEF: "3 Reels and 2 stories"
    assert [(s["content_type"], s["count"]) for s in parsed["deliverable_suggestions"]] == [
        ("INSTAGRAM_REEL", 3), ("INSTAGRAM_STORY", 2)]
    assert parsed["requirements"]["deliverables"] == []  # suggestions, not requirements
    assert parsed["collaboration_model_suggestion"] is None  # BRIEF names no deal or code
    reading = parsed["intent_reading"]
    assert reading["wanted"][0]["share"] >= reading["wanted"][-1]["share"]
    assert {w["id"] for w in reading["wanted"]} == {"inform", "entertain", "share_experience"}
    assert abs(sum(w["share"] for w in reading["wanted"]) - 1) < 1e-3  # LAUNCH, no intent words
    assert {w["name"] for w in reading["wanted"]} >= {"Inform"}
