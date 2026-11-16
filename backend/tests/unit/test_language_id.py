"""Language identification for creator posts: scripts, Hinglish, provider tags, profiles.

pytest tests/unit/test_language_id.py   (no fastText: a fake model where one is needed)
"""

from __future__ import annotations

import pytest

from app.services.language_id import (
    HINGLISH,
    UNKNOWN,
    PostLanguageFacts,
    detect,
    hinglish_share,
    language_profile,
    normalise_tag,
    post_facts,
    script_language,
)


class FakeModel:
    def __init__(self, answers: dict[str, tuple[str, float]]) -> None:
        self.answers = answers
        self.calls: list[str] = []

    def predict(self, text: str) -> tuple[str, float]:
        self.calls.append(text)
        return self.answers.get(text, ("en", 0.9))


# ---- scripts -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("आज का नाश्ता: मिलेट डोसा #healthy", "hi"),
        ("আপনাদের কেমন লাগলো? কমেন্টে জানান", "bn"),
        ("ਸਤ ਸ੍ਰੀ ਅਕਾਲ ਜੀ", "pa"),
        ("કેમ છો મિત્રો", "gu"),
        ("இன்றைய சமையல் குறிப்பு", "ta"),
        ("ఈ రోజు వంటకం", "te"),
        ("ಬೆಂಗಳೂರು ಟೆಕ್ ವಿಮರ್ಶೆ", "kn"),
        ("ഇന്നത്തെ പാചകം", "ml"),
        ("یہ بہت اچھا ہے", "ur"),
    ],
)
def test_indic_scripts_decide_the_language(text: str, language: str) -> None:
    found = detect(text)
    assert (found.language, found.method) == (language, "script")
    assert found.confidence == 0.95


def test_mixed_scripts_pick_the_script_with_most_characters() -> None:
    # English sentence with one Bengali line (the seeded Instagram pattern).
    assert script_language("High-protein prawn ghee roast 💪 অবশ্যই ট্রাই করে দেখবেন!") == "bn"
    assert script_language("Pure English caption here") is None
    assert script_language("one stray char: क") is None  # a single character is not evidence


def test_devanagari_is_split_into_hindi_or_marathi_by_the_model_when_present() -> None:
    marathi = "आजचा नाश्ता खूप छान झाला"
    model = FakeModel({marathi: ("mr", 0.8)})
    assert detect(marathi).language == "hi"  # script rules alone: Devanagari -> hi
    found = detect(marathi, model)
    assert (found.language, found.method, found.confidence) == ("mr", "fasttext", 0.8)
    # A silly model answer outside Devanagari languages is ignored.
    assert detect(marathi, FakeModel({marathi: ("en", 0.9)})).language == "hi"


# ---- Latin script: Hinglish vs English --------------------------------------------------------


def test_romanised_hindi_is_hinglish() -> None:
    for text in (
        "Bahut tasty tha yaar, aap bhi try karo!",
        "Kya baat hai bhai, mast video",
        "Paisa vasool hai ye wala phone, bilkul lelo",
    ):
        found = detect(text)
        assert (found.language, found.method) == (HINGLISH, "hinglish"), text


def test_english_stays_english_even_with_one_hindi_word() -> None:
    found = detect("A day in my life as a creator in Kolkata: shoots, edits and a lot of chai.")
    assert (found.language, found.method) == ("en", "latin-default")
    assert hinglish_share("the best review ever")[0] == 0  # 'the' is not Hindi evidence


def test_latin_text_asks_the_model_and_trusts_a_confident_answer() -> None:
    model = FakeModel({"Hola amigos, nueva receta hoy": ("es", 0.97), "Hmm ok": ("fi", 0.3)})
    found = detect("Hola amigos, nueva receta hoy", model)
    assert (found.language, found.method) == ("es", "fasttext")
    assert detect("Hmm ok", model).language == "en"  # low confidence: default
    assert model.calls == ["Hola amigos, nueva receta hoy", "Hmm ok"]


def test_empty_or_symbol_only_text_is_undetermined() -> None:
    assert detect("").language == UNKNOWN
    assert detect(None).language == UNKNOWN
    assert detect("🔥🔥🔥 👉 #").language == UNKNOWN


# ---- provider tags ------------------------------------------------------------------------------


def test_provider_tags_are_normalised() -> None:
    assert normalise_tag("en-IN") == "en"
    assert normalise_tag("bn-IN") == "bn"
    assert normalise_tag("HI") == "hi"
    assert normalise_tag("hi-Latn") == HINGLISH
    assert normalise_tag("zxx") is None
    assert normalise_tag("") is None and normalise_tag(None) is None


def test_post_facts_reads_a_content_item_like_object() -> None:
    class Item:
        caption = "नमस्ते"
        metrics_json = {"default_audio_language": "hi", "caption_language": None}

    facts = post_facts(Item())
    assert facts == PostLanguageFacts(caption="नमस्ते", audio_language="hi", caption_language=None)

    class Bare:
        caption = None
        metrics_json = None

    assert post_facts(Bare()) == PostLanguageFacts(caption=None)


# ---- the creator profile ---------------------------------------------------------------------


def test_language_profile_keeps_spoken_and_written_apart_and_picks_a_dominant() -> None:
    posts = [
        PostLanguageFacts("Best budget phone 2026 review", audio_language="hi"),
        PostLanguageFacts("Ye wala phone bahut acha hai yaar", audio_language="hi"),
        PostLanguageFacts("आज का रिव्यू", audio_language="hi"),
        PostLanguageFacts("Unboxing!", audio_language="en-IN"),
        PostLanguageFacts("🎵", audio_language="zxx"),
    ]
    profile = language_profile(posts)
    assert profile["spoken_languages"] == {"hi": 0.75, "en": 0.25}
    assert profile["caption_languages"] == {"en": 0.5, "hi": 0.25, HINGLISH: 0.25}
    assert profile["dominant_language"] == "hi"
    assert profile["language_posts"] == 5
    assert profile["language_id_version"] == "lid-v2"


def test_language_profile_uses_a_caption_tag_over_detection_and_falls_back_to_written() -> None:
    posts = [
        PostLanguageFacts("When your friend says 'just 5 minutes' 😂 অবশ্যই", caption_language="bn"),
        PostLanguageFacts("Recreated this trend", caption_language="bn"),
        PostLanguageFacts("Plain English post"),
    ]
    profile = language_profile(posts)
    assert profile["spoken_languages"] == {}
    assert profile["caption_languages"] == {"bn": 0.667, "en": 0.333}
    assert profile["dominant_language"] == "bn"


def test_language_profile_of_no_posts_is_empty() -> None:
    profile = language_profile([])
    assert profile["dominant_language"] is None
    assert profile["spoken_languages"] == {} and profile["caption_languages"] == {}


def test_language_profile_takes_spoken_counts_over_all_posts_when_given() -> None:
    # The newest posts carry no audio tag (older ones do): the aggregate wins for "spoken",
    # the newest posts still decide "written".
    posts = [PostLanguageFacts("Plain English post"), PostLanguageFacts("Another one")]
    profile = language_profile(posts, audio_tag_counts={"gu": 40, "en-US": 18, "zxx": 5})
    assert profile["spoken_languages"] == {"gu": 0.69, "en": 0.31}
    assert profile["caption_languages"] == {"en": 1.0}
    assert profile["dominant_language"] == "gu"
    assert profile["language_posts"] == 2
