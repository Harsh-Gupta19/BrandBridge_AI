"""D1: R4 language compared ISO codes (profile, campaign) with language-group ids (the Output03
``language_shares`` keys: english, hindi, hinglish, other_indian_languages_and_dialects), so a
creator who posts in the campaign's language scored 0% and was sent to REVIEW. The ISO -> group
mapping is derived from the taxonomy file (one source of truth); these tests cover every group
and every ISO code in the data."""

import pytest

from app.core import taxonomy
from app.core.taxonomy import language_groups_for_iso
from app.services import eligibility_v4 as v4
from app.services.eligibility_v4 import Outcome
from tests.unit.test_eligibility_v4 import campaign, creator, run

# Every language code in campaigns on the shared database on 2 Dec 2026 (campaign_requirements).
CAMPAIGN_ISO_CODES = ["en", "hi", "mr", "kn", "ta", "bn", "te", "gu", "ml", "pa", "as", "or"]
# Codes no language group lists: the share check cannot measure them and is skipped.
UNMAPPED = {"as"}
GROUPS = sorted(taxonomy.ids("language") - {"unclear"})


def r4(k, c):
    return run(v4.rule_language, "R4_LANGUAGE", k, c)


@pytest.mark.parametrize("group", GROUPS)
def test_every_language_group_is_reachable_from_each_of_its_iso_codes(group):
    for code in taxonomy.iso_codes(group):
        assert group in language_groups_for_iso(code)


def test_the_selectable_groups_cover_at_least_one_iso_code():
    for group in GROUPS:
        assert taxonomy.iso_codes(group), group


@pytest.mark.parametrize("code", CAMPAIGN_ISO_CODES)
def test_every_campaign_iso_code_maps_to_a_group_or_is_listed_as_unmapped(code):
    groups = language_groups_for_iso(code)
    assert bool(groups) is (code not in UNMAPPED)


def test_the_mapping_ignores_case_and_blanks():
    assert language_groups_for_iso(" HI ") == language_groups_for_iso("hi")
    assert language_groups_for_iso("") == frozenset() and language_groups_for_iso(None) == frozenset()


def test_hinglish_counts_for_both_hindi_and_english():
    assert {"hindi", "hinglish"} <= language_groups_for_iso("hi")
    assert {"english", "hinglish"} <= language_groups_for_iso("en")


@pytest.mark.parametrize("code", [c for c in CAMPAIGN_ISO_CODES if c not in UNMAPPED])
def test_a_creator_who_posts_in_the_required_language_is_not_dropped(code):
    group = sorted(language_groups_for_iso(code))[0]
    active = campaign(languages=[code], content_models_active=True)
    result = r4(creator(languages=[code], language_shares={group: 0.6, "english": 0.4}
                        if group != "english" else {group: 1.0}), active)
    assert result.outcome == Outcome.PASS, result.threshold_snapshot


def test_group_keyed_shares_are_counted_for_a_hindi_campaign():
    active = campaign(languages=["hi"], content_models_active=True)
    assert r4(creator(language_shares={"hindi": 0.4, "english": 0.6}), active).outcome == Outcome.PASS
    # Hinglish posts are Hindi posts too
    assert r4(creator(language_shares={"hinglish": 0.5, "english": 0.5}), active).outcome == Outcome.PASS


def test_few_posts_in_the_language_still_go_to_review_with_group_keys():
    active = campaign(languages=["hi"], content_models_active=True)
    few = r4(creator(language_shares={"english": 0.95, "hindi": 0.05}), active)
    assert few.outcome == Outcome.REVIEW and "5% of posts" in few.threshold_snapshot


def test_a_code_no_group_lists_skips_the_share_check():
    active = campaign(languages=["as"], content_models_active=True)
    kept = r4(creator(languages=["as", "en"], language_shares={"english": 1.0}), active)
    assert kept.outcome == Outcome.PASS


def test_a_creator_who_does_not_speak_the_language_still_fails():
    assert r4(creator(languages=["en"]), campaign(languages=["ta"])).outcome == Outcome.FAIL
