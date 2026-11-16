"""The grounding rules for explanations (pure): numbers, the check, the fallback."""

from app.ai.llm.grounding import (
    EvidencePacket,
    Fact,
    fallback_text,
    numbers_in,
    render_prompt,
    unsupported_numbers,
)


def packet(audience="BRAND"):
    return EvidencePacket(
        audience=audience,
        campaign_title="Diwali gifting box",
        creator_name="Priya",
        facts=[
            Fact("content similarity", 0.91, "", "cosine"),
            Fact("category overlap", 0.5),
            Fact("followers", 84200, "followers"),
            Fact("engagement rate", 0.0573, "fraction"),
            Fact("campaign cap", 18000.0, "₹ per creator"),
            Fact("reciprocal score", 0.78),
        ],
        warnings=["BUDGET: Asks ₹19,000; campaign pays up to ₹18,000 (6% over, review)"],
        reasons=["Your categories match what this campaign is looking for."],
    )


def test_numbers_in_handles_commas_percents_and_decimals() -> None:
    assert numbers_in("84,200 followers, 5.7% engagement, similarity 0.91") == [
        84200.0,
        5.7,
        0.91,
    ]


def test_supported_numbers_pass_in_every_common_form() -> None:
    text = (
        "Priya has 84,200 followers (about 84k) and 5.7% engagement; similarity 0.91 and the "
        "cap is ₹18,000. Two reasons stand out."
    )
    assert unsupported_numbers(text, packet()) == []


def test_invented_numbers_fail() -> None:
    assert unsupported_numbers("She reaches 2,000,000 people with 93% engagement.", packet()) == [
        2000000.0,
        93.0,
    ]
    # a number quoted from a warning is backed
    assert unsupported_numbers("Priya asks 19,000, above the cap.", packet()) == []


def test_prompt_marks_facts_and_fallback_uses_only_packet_numbers() -> None:
    system, user = render_prompt(packet())
    assert "Never invent a number" in system and "FACTS" in user and "84200" in user
    for audience in ("BRAND", "CREATOR"):
        text = fallback_text(packet(audience))
        assert unsupported_numbers(text, packet(audience)) == []
        assert "Diwali gifting box" in text
    creator_text = fallback_text(packet("CREATOR"))
    assert "feed" in creator_text and "₹18,000" in creator_text
    brand_text = fallback_text(packet())
    assert "84,200 followers" in brand_text and "To check:" in brand_text
