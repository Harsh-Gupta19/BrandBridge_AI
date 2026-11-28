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
                     [("c1", OVERVIEW), ("c2", GUIDE), ("c3", OTHER)], titles=TITLES,
                     min_overlap=0)
    assert result.answer == "By phone, WhatsApp or the website."
    assert result.citations == ["c2"] and result.fallback == "extractive"


def test_sentences_are_scored_across_all_chunks_not_just_the_top_one():
    result = extract("Which handle should I tag?", [("c1", OVERVIEW), ("c2", GUIDE)],
                     titles=TITLES[:2], min_overlap=0)
    assert result.answer.startswith("Tag @patanjaliayurved") and result.citations == ["c2"]


def test_intent_words_count_and_word_variants_match():
    sheet = ("Face serum — How to use: Cleanse and pat dry. Take a small amount. "
             "Use daily for the best results.\nKeep it away from sunlight.")
    result = extract("How do I use the face serum?", [("c1", sheet)], titles=["Face serum"],
                     min_overlap=0)
    assert result.answer == "Use daily for the best results."
    booking = extract("Can I make a booking?", [("c1", GUIDE)], titles=["Wellness consultation"],
                      min_overlap=0)
    assert booking.answer == "By phone, WhatsApp or the website."  # "booking" ~ "book"


def test_title_words_alone_do_not_pick_a_sentence():
    # Without the title words the question has no overlap: quote the top chunk's opening.
    result = extract("Wellness consultation?", [("c1", OVERVIEW), ("c2", GUIDE)],
                     titles=TITLES[:2], min_overlap=0)
    assert result.citations == ["c1"]
    assert result.answer.startswith("Patanjali Ayurved designed Wellness consultation")


def test_at_most_three_sentences_and_always_cited():
    text = ("Bar — Overview: Millet bars are crunchy. Millet bars keep well. Millet bars travel "
            "well. Millet bars suit kids. Millet bars are vegan.")
    result = extract("Tell me about millet bars", [("c9", text)], titles=["Bar"])
    assert result.citations == ["c9"]
    assert len([s for s in result.answer.split(". ") if s]) == 3
    assert extract("anything", []) is None


# ---- F6.1 minimum match: at least 2 shared content words, else nothing is quoted --------


def test_one_shared_word_is_not_enough_to_quote():
    # Only "book" is shared (the rest are title words or stopwords).
    assert extract("What is the way to book (Wellness consultation)?",
                   [("c1", OVERVIEW), ("c2", GUIDE), ("c3", OTHER)], titles=TITLES) is None
    assert extract("Wellness consultation?", [("c1", OVERVIEW)], titles=TITLES[:1]) is None


def test_two_shared_words_quote_and_faq_question_lines_count():
    # "book" matches the FAQ question line and "phone" its answer.
    result = extract("Can I book by phone?", [("c1", OVERVIEW), ("c2", GUIDE)],
                     titles=TITLES[:2])
    assert result.answer == "By phone, WhatsApp or the website." and result.citations == ["c2"]
    tag = extract("Which brand handle and hashtag should I tag?", [("c2", GUIDE)],
                  titles=TITLES[1:2])
    assert tag.answer.startswith("Tag @patanjaliayurved")


def test_brand_name_words_do_not_count():
    sheet = ("Guidelines — Shipping: Kaarigar Home ships products to creators in India. "
             "Returns are not needed for gifted products.")
    question = "Does Kaarigar Home ship abroad?"
    assert extract(question, [("c1", sheet)], titles=["Guidelines"]) is not None
    assert extract(question, [("c1", sheet)], titles=["Guidelines"],
                   exclude=["Kaarigar Home"]) is None  # only "ship" is left


def test_an_unrelated_request_gets_no_quote():
    rules = ("Creator rules — Never: Never share your Instagram password with anyone. "
             "Never post before the brand approves the draft.")
    assert extract("Could you book me a train ticket to Pune for tomorrow?",
                   [("c1", rules)], titles=["Creator rules"]) is None


# ---- run 3 (FIX 4): weighted overlap and list headings ---------------------------------


def test_run3_quotes_a_never_bullet_with_its_heading():
    chunk = ("Glow Serum — Rules: Never:\n• Promise guaranteed results in a week.\n"
             "• Show the product on a child.")
    quote = extract("Can I promise guaranteed results in a week?", [("c1", chunk)],
                    titles=["Glow Serum"], weighted=True, min_weight=0.5)
    assert quote is not None and quote.answer.startswith("Never: Promise guaranteed results")
    old = extract("Can I promise guaranteed results in a week?", [("c1", chunk)],
                  titles=["Glow Serum"])
    assert old is not None and not old.answer.startswith("Never:")  # run 2 is unchanged


def test_run3_common_words_across_chunks_do_not_make_a_match():
    chunks = [("c1", "G — A: Creators post one reel on Instagram."),
              ("c2", "G — B: Creators tag the brand on Instagram."),
              ("c3", "G — C: Creators shoot at home on Instagram.")]
    question = "Can creators on Instagram get discount codes?"
    assert extract(question, chunks, titles=["G"]) is not None  # run 2: 2 shared words
    assert extract(question, chunks, titles=["G"], weighted=True) is None


def test_run3_a_rare_matching_word_still_quotes():
    chunks = [("c1", "G — A: Payment is within 21 days of the content going live."),
              ("c2", "G — B: Creators tag the brand."), ("c3", "G — C: Creators shoot at home.")]
    quote = extract("How many days until payment after content goes live?", chunks,
                    titles=["G"], weighted=True)
    assert quote is not None and "21 days" in quote.answer
