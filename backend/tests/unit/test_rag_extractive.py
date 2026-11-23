"""Extractive fallback (app/ai/rag/extractive.py): scored across all chunks, FAQ answers
preferred for a matching question, title words ignored, always cited."""

from app.ai.rag.extractive import extract

OVERVIEW = ("Wellness consultation — Overview: Patanjali Ayurved designed Wellness consultation "
            "for customers who want a trusted local team and clear pricing. Highlights include "
            "clear pricing before you book and experienced team.")
GUIDE = ("Wellness consultation — Disclosure and tags: • Label every paid or gifted post: "
         "Instagram 'Paid partnership' label and/or #ad (ASCI guidelines).\n"
         "• Tag @patanjaliayurved and use #PatanjaliAyurved plus the campaign hashtag.\n"
         "Frequently asked questions\nHow do I book?\nBy phone, WhatsApp or the website.\n"
         "Is there a guarantee?\nSee the service guarantee in the specifications.")
OTHER = ("Herbal oils — Caution: Frequently asked questions\nIs it a medicine?\n"
         "No. It is a wellness product and does not treat or cure any disease.")
TITLES = ["Wellness consultation", "Wellness consultation", "Herbal oils"]


def test_wellness_booking_question_quotes_the_faq_answer():
    result = extract("What is the way to book (Wellness consultation)?",
                     [("c1", OVERVIEW), ("c2", GUIDE), ("c3", OTHER)], titles=TITLES)
    assert result.answer == "By phone, WhatsApp or the website."
    assert result.citations == ["c2"] and result.fallback == "extractive"


def test_sentences_are_scored_across_all_chunks_not_just_the_top_one():
    result = extract("Which handle should I tag?", [("c1", OVERVIEW), ("c2", GUIDE)],
                     titles=TITLES[:2])
    assert result.answer.startswith("Tag @patanjaliayurved") and result.citations == ["c2"]


def test_intent_words_count_and_word_variants_match():
    sheet = ("Face serum — How to use: Cleanse and pat dry. Take a small amount. "
             "Use daily for the best results.\nKeep it away from sunlight.")
    result = extract("How do I use the face serum?", [("c1", sheet)], titles=["Face serum"])
    assert result.answer == "Use daily for the best results."
    booking = extract("Can I make a booking?", [("c1", GUIDE)], titles=["Wellness consultation"])
    assert booking.answer == "By phone, WhatsApp or the website."  # "booking" ~ "book"


def test_title_words_alone_do_not_pick_a_sentence():
    # Without the title words the question has no overlap: quote the top chunk's opening.
    result = extract("Wellness consultation?", [("c1", OVERVIEW), ("c2", GUIDE)],
                     titles=TITLES[:2])
    assert result.citations == ["c1"]
    assert result.answer.startswith("Patanjali Ayurved designed Wellness consultation")


def test_at_most_three_sentences_and_always_cited():
    text = ("Bar — Overview: Millet bars are crunchy. Millet bars keep well. Millet bars travel "
            "well. Millet bars suit kids. Millet bars are vegan.")
    result = extract("Tell me about millet bars", [("c9", text)], titles=["Bar"])
    assert result.citations == ["c9"]
    assert len([s for s in result.answer.split(". ") if s]) == 3
    assert extract("anything", []) is None
