"""The shared vocabularies (app/domain/vocab.py): sizes, maps and the rules' helpers."""

import pytest

from app.domain import vocab
from app.models.brand_profile import BRAND_VERTICALS
from app.schemas.campaign import Deliverable
from app.schemas.creator import ContentFormat
from app.services.eligibility import Rule

# ---- sizes agree with the Data Dictionary v1.2 ------------------------------------------


def test_sizes() -> None:
    assert len(vocab.CREATOR_CATEGORIES) == 20
    assert len(vocab.CREATOR_FORMATS) == 7
    assert len(vocab.CAMPAIGN_DELIVERABLES) == 6
    assert len(vocab.BRAND_VERTICALS) == 12
    assert len(vocab.SENSITIVE_CATEGORIES) == 14
    assert len(set(vocab.CREATOR_CATEGORIES)) == 20


def test_the_enums_elsewhere_match_the_vocabulary() -> None:
    assert {f.value for f in ContentFormat} == set(vocab.CREATOR_FORMATS)
    assert {d.value for d in Deliverable} == set(vocab.CAMPAIGN_DELIVERABLES)
    assert BRAND_VERTICALS is vocab.BRAND_VERTICALS
    assert {r.value for r in Rule} <= set(vocab.RULE_CODES)


def test_every_fine_tag_maps_to_a_real_category() -> None:
    assert set(vocab.FINE_TAG_TO_CATEGORY.values()) <= set(vocab.CREATOR_CATEGORIES)
    assert "entertainment" not in vocab.FINE_TAG_TO_CATEGORY


def test_every_deliverable_has_formats_and_rate_pairs() -> None:
    for d in vocab.CAMPAIGN_DELIVERABLES:
        assert vocab.FORMAT_EQUIV[d] <= set(vocab.CREATOR_FORMATS)
        assert vocab.RATE_PAIRS[d]
    # every creator format fulfils exactly one deliverable
    assert {vocab.deliverable_for_format(f) for f in vocab.CREATOR_FORMATS} == set(
        vocab.CAMPAIGN_DELIVERABLES
    )


# ---- categories ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("tech", "tech"),
        ("Tech", "tech"),
        ("technology", "tech"),
        ("health", "nutrition"),
        ("Street Food", "food"),
        ("skincare", "beauty"),
        ("sports", "fitness"),
        ("pets", "lifestyle"),
        ("entertainment", None),
        ("", None),
        (None, None),
    ],
)
def test_normalise_category(value, expected) -> None:
    assert vocab.normalise_category(value) == expected


def test_normalise_categories_dedupes_and_keeps_or_drops_unknowns() -> None:
    raw = ["Food", "technology", "tech", "sports", "mystery"]
    assert vocab.normalise_categories(raw) == ["food", "tech", "fitness"]
    assert vocab.normalise_categories(raw, keep_unknown=True) == [
        "food",
        "tech",
        "fitness",
        "mystery",
    ]


# ---- formats ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("YOUTUBE_VIDEO", "YOUTUBE_VIDEO"),
        ("YOUTUBE_LONG_FORM", "YOUTUBE_VIDEO"),
        ("youtube long-form", "YOUTUBE_VIDEO"),
        ("YOUTUBE_SHORTS", "YOUTUBE_SHORT"),
        ("INSTAGRAM_CAROUSEL", "INSTAGRAM_POST"),
        ("INSTAGRAM_STATIC_POST", "INSTAGRAM_POST"),
        ("Instagram Reels", "INSTAGRAM_REEL"),
        ("REEL", None),
    ],
)
def test_normalise_deliverable(value, expected) -> None:
    assert vocab.normalise_deliverable(value) == expected


def test_satisfies_uses_the_equivalence_map() -> None:
    assert vocab.satisfies({"YOUTUBE_LONG_FORM"}, {"YOUTUBE_VIDEO"})
    assert vocab.satisfies({"INSTAGRAM_CAROUSEL"}, {"INSTAGRAM_POST"})
    assert vocab.satisfies({"INSTAGRAM_STATIC_POST"}, {"instagram post"})
    assert not vocab.satisfies({"INSTAGRAM_REEL"}, {"YOUTUBE_VIDEO"})
    assert vocab.satisfies(set(), set())  # nothing asked
    assert not vocab.satisfies(set(), {"INSTAGRAM_REEL"})


def test_wanted_rate_pairs() -> None:
    pairs, plain = vocab.wanted_rate_pairs(["INSTAGRAM_POST", "YOUTUBE_LONG_FORM", "reels"])
    assert pairs == {("INSTAGRAM", "POST"), ("INSTAGRAM", "CAROUSEL"), ("YOUTUBE", "VIDEO")}
    assert plain == {"REEL"}
    # a plain POST is met by a CAROUSEL rate; an unknown word is kept literally
    _, plain = vocab.wanted_rate_pairs(["POST", "PODCAST"])
    assert plain == {"POST", "CAROUSEL", "PODCAST"}


# ---- verticals ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("food", "food"),
        ("food_beverages", "food"),
        ("Food & Beverages", "food"),
        ("FMCG", "food"),
        ("Beauty & personal care products", "beauty"),
        ("Consumer electronics & tech services", "tech"),
        ("Health, fitness & wellness products", "fitness"),
        ("Kids' products & learning", "kids"),
        ("Music, film & entertainment media", "entertainment"),
        ("Coaching institute (competitive exams)", "education"),
        ("Online travel (flights, hotels, holidays)", "travel"),
        ("Unknown widgets", None),
        (None, None),
    ],
)
def test_normalise_vertical(value, expected) -> None:
    assert vocab.normalise_vertical(value) == expected


# ---- sensitive tags -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Alcohol", "Alcohol"),
        ("alcohol", "Alcohol"),
        ("ALCOHOL", "Alcohol"),
        ("weight_loss_supplements", "Weight-loss pills"),
        ("sugary_drinks", "Junk food"),
        ("fast_food", "Junk food"),
        ("real-money gaming", "Real-money gaming"),
        ("Non-vegetarian food", "Non-vegetarian food"),
        ("non veg", "Non-vegetarian food"),
        ("horoscopes", None),
    ],
)
def test_normalise_sensitive(value, expected) -> None:
    assert vocab.normalise_sensitive(value) == expected


def test_normalise_sensitive_list_keeps_what_the_creator_typed() -> None:
    assert vocab.normalise_sensitive_list(["alcohol", "Alcohol", "horoscopes", " "]) == [
        "Alcohol",
        "horoscopes",
    ]


def test_sensitive_tags_from_campaign_text() -> None:
    # A beer campaign filed under the vertical "food" is still Alcohol.
    assert vocab.sensitive_tags("Summer lager launch", None, "food & beverages") == {"Alcohol"}
    assert vocab.sensitive_tags("Instant personal loan app, approval in minutes") == {"Loan apps"}
    assert vocab.sensitive_tags("Win cash daily on our fantasy cricket app") == {
        "Real-money gaming"
    }
    assert "Fairness creams" in vocab.sensitive_tags("Skin whitening cream for men")
    assert vocab.sensitive_tags("Burgers and cola combo") == {"Junk food"}


def test_sensitive_tags_stay_narrow() -> None:
    # Healthy snacks, fitness content and ordinary skincare are not sensitive.
    assert vocab.sensitive_tags("Millet chips, Diwali gifting box, honest about health") == set()
    assert vocab.sensitive_tags("12 weeks of strength training for weight loss") == set()
    assert vocab.sensitive_tags("Vitamin C brightening serum") == set()
    assert vocab.sensitive_tags("Kurta collection try-on haul") == set()
    assert vocab.sensitive_tags("Pizza delivery QSR") == {"Junk food"}
    assert vocab.sensitive_tags("", None) == set()


# ---- reach bands and statuses -------------------------------------------------------------


@pytest.mark.parametrize(
    ("reach", "band"),
    [(0, "nano"), (9_999, "nano"), (10_000, "micro"), (84_200, "micro"), (210_000, "mid"),
     (500_000, "macro"), (1_000_000, "mega"), (None, None), (-1, None)],
)  # fmt: skip
def test_reach_band(reach, band) -> None:
    assert vocab.reach_band(reach) == band


def test_pair_status_from_outcomes() -> None:
    assert vocab.pair_status(["PASS", "UNKNOWN"]) == vocab.PairStatus.ELIGIBLE
    assert vocab.pair_status(["PASS", "REVIEW_REQUIRED"]) == vocab.PairStatus.REVIEW
    assert vocab.pair_status(["REVIEW_REQUIRED", "FAIL"]) == vocab.PairStatus.EXCLUDED
    assert vocab.pair_status([]) == vocab.PairStatus.ELIGIBLE
