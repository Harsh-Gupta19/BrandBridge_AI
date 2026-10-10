"""Creator setup rules: step order and completeness (app/services/creator_setup.py)."""

from datetime import UTC, datetime

from app.schemas.creator import ContentFormat, CreatorSetupSection, CreatorSetupStep, SectionStatus
from app.services.content_analysis import (
    ContentSample,
    analyse_content,
    content_format,
    language_code,
    sample_from_item,
)
from app.services.creator_setup import (
    CompletenessFacts,
    advance,
    compute_completeness,
    next_step,
)

Step = CreatorSetupStep


def test_next_step_skips_first_sync_without_accounts():
    assert next_step(Step.CONNECT_ACCOUNTS, has_accounts=True) == Step.FIRST_SYNC
    assert next_step(Step.CONNECT_ACCOUNTS, has_accounts=False) == Step.BASICS
    assert next_step(Step.VALUES, has_accounts=True) == Step.REVIEW
    assert next_step(Step.REVIEW, has_accounts=True) is None


def test_advance_never_moves_a_creator_backwards():
    # Saving an earlier screen again keeps the creator's place.
    assert advance(Step.VALUES, Step.BASICS, has_accounts=True) == Step.VALUES
    assert advance(Step.BASICS, Step.BASICS, has_accounts=True) == Step.CONTENT
    # The last screen stays the last screen.
    assert advance(Step.REVIEW, Step.REVIEW, has_accounts=True) == Step.REVIEW


def test_empty_profile_scores_zero():
    result = compute_completeness(CompletenessFacts())
    assert result.score == 0
    assert set(result.sections.values()) == {SectionStatus.NOT_STARTED}
    assert not result.can_publish


def test_sections_count_fully_when_done_and_half_in_progress():
    facts = CompletenessFacts(
        has_accounts=True,  # connect: done (0.2)
        display_name="Priya",
        headline="Recipes",
        city="Pune",
        languages=("en",),  # basics done, content missing: profile in progress (0.15)
        has_priced_rate=True,  # rates in progress (0.15)
    )
    result = compute_completeness(facts)
    assert result.sections[CreatorSetupSection.CONNECT] == SectionStatus.DONE
    assert result.sections[CreatorSetupSection.PROFILE] == SectionStatus.IN_PROGRESS
    assert result.sections[CreatorSetupSection.RATES] == SectionStatus.IN_PROGRESS
    assert result.score == 0.5
    assert not result.can_publish


def test_complete_profile_can_publish():
    facts = CompletenessFacts(
        completed_steps=frozenset({Step.VALUES}),
        has_accounts=True,
        display_name="Priya",
        headline="Recipes",
        city="Pune",
        languages=("en",),
        categories=("food",),
        custom_formats=("UGC video",),
        has_priced_rate=True,
        min_rate_inr=5000,
        max_campaigns_month=4,
        responds_within_hours=24,
        collaboration_types=("PAID",),
    )
    result = compute_completeness(facts)
    assert result.score == 1.0
    assert result.can_publish


def test_content_format_and_language_mapping():
    assert content_format("INSTAGRAM", "REEL") == ContentFormat.INSTAGRAM_REEL
    assert content_format("INSTAGRAM", "POST") == ContentFormat.INSTAGRAM_STATIC_POST
    assert content_format("YOUTUBE", "SHORT") == ContentFormat.YOUTUBE_SHORTS
    assert content_format("YOUTUBE", "VIDEO") == ContentFormat.YOUTUBE_LONG_FORM
    assert content_format("BLUESKY", "OTHER") == ContentFormat.BLUESKY_POST
    assert content_format(None, "POST") is None
    assert language_code("en-IN") == "en"
    assert language_code("pt_BR") == "pt"
    assert language_code("123") is None
    assert language_code("") is None


def test_analysis_suggests_categories_topics_and_formats():
    samples = [
        ContentSample("INSTAGRAM", "REEL", "Ragi dosa recipe #millets #protein", (), ("en",)),
        ContentSample("INSTAGRAM", "REEL", "Gym workout and a protein snack #protein", (), ("en",)),
        ContentSample("YOUTUBE", "VIDEO", "Millet khichdi for dinner #millets", (), ("hi",)),
        ContentSample("YOUTUBE", "SHORT", "Morning routine", (), ()),
    ]
    analysis = analyse_content(samples, analysed_at=datetime(2026, 10, 10, tzinfo=UTC))

    assert analysis["status"] == "READY"
    assert analysis["posts_read"] == 4
    assert "food" in analysis["suggested_categories"]
    assert {topic["label"] for topic in analysis["topics"]} >= {"millets", "protein"}
    formats = {entry["format"]: entry["seen"] for entry in analysis["detected_formats"]}
    assert formats == {"INSTAGRAM_REEL": 2, "YOUTUBE_LONG_FORM": 1, "YOUTUBE_SHORTS": 1}
    assert analysis["languages"][0] == {"code": "en", "share": 0.667}
    assert all(entry["share"] < 0.05 for entry in analysis["low_content_categories"])


def test_analysis_without_posts_is_not_available():
    analysis = analyse_content([], analysed_at=datetime(2026, 10, 10, tzinfo=UTC))
    assert analysis["status"] == "NOT_AVAILABLE"


def test_sample_reads_tags_facets_and_languages_from_metrics_json():
    sample = sample_from_item(
        "BLUESKY",
        "POST",
        "Trip notes",
        None,
        {
            "langs": ["en-GB"],
            "facets": [{"features": [{"tag": "travel"}]}],
            "tags": ["Goa"],
        },
    )
    assert sample.languages == ("en",)
    assert set(sample.hashtags) == {"travel", "Goa"}
