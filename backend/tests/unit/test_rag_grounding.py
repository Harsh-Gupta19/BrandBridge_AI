"""Grounding checks (app/ai/rag/grounding.py): number normalisation and violations."""

import pytest

from app.ai.rag.grounding import check, numbers


@pytest.mark.parametrize(("text", "expected"), [
    ("Listed at ₹510 (illustrative).", {"510"}),
    ("Rs. 499 or Rs 499 or INR 499", {"499"}),
    ("₹1,299 a pack", {"1299"}),
    ("₹1,29,900 for the laptop", {"129900"}),  # Indian grouping
    ("₹12,34,56,789", {"123456789"}),
    ("price 499.00", {"499"}),
    ("4.5 stars and 0.75 litres", {"4.5", "0.75"}),
    ("Save 25% today, or 12.5 %", {"25", "12.5"}),
    ("Delivery in 2-3 days", {"2", "3"}),
    ("Delivery in 2–3 days (5 to 7 for rural)", {"2", "3", "5", "7"}),
    ("A budget of 1.5 lakh", {"150000"}),
    ("2 crore views and 3 cr reach", {"20000000", "30000000"}),
    ("5k followers", {"5000"}),
    ("कीमत ₹५१० है", {"510"}),  # Devanagari digits
    ("100 ml / 500 ml, 40 g, SPF 50, 7 days", {"100", "500", "40", "50", "7"}),
    ("Use the code MILLET40", {"40"}),
    ("sizes 1,2,3", {"1", "2", "3"}),  # a list, not grouping
    ("See [c1] and c12", set()),  # citation ids aren't numbers
    ("Product dc2d8411-0828-5f8f-a3eb-a0b5aa9da3d9", set()),  # nor UUIDs
])
def test_number_normalisation(text, expected):
    assert numbers(text) == expected


CHUNKS = {
    "c1": "Aurum Millet Bar: a 40 g pack costs ₹45 and a box of 6 costs ₹1,299.",
    "c2": "Creators get 15% off with code MILLET15. Delivery in 2-3 days.",
}


def test_grounded_answer_has_no_violations():
    assert check("A box of 6 costs ₹1,299 (40 g each).", ["c1"], CHUNKS) == []
    assert check("Get 15% off; delivery takes 2–3 days.", ["c2"], CHUNKS) == []
    assert check("The box costs Rs. 1299.00.", ["c1"], CHUNKS) == []


def test_unknown_citation():
    codes = [v.code for v in check("₹45 a pack.", ["c1", "c9"], CHUNKS)]
    assert codes == ["UNKNOWN_CITATION"]


def test_answered_without_a_valid_citation():
    assert [v.code for v in check("₹45 a pack.", [], CHUNKS)] == ["NO_CITATION"]
    assert [v.code for v in check("₹45 a pack.", ["c7"], CHUNKS)] == \
        ["UNKNOWN_CITATION", "NO_CITATION"]


def test_number_not_in_the_cited_chunk():
    violations = check("A box of 6 costs ₹1,499.", ["c1"], CHUNKS)
    assert [(v.code, v.detail) for v in violations] == [("NUMBER_NOT_IN_CITED", "1499")]
    # The number is in c2 but only c1 is cited.
    assert [v.detail for v in check("Get 15% off.", ["c1"], CHUNKS)] == ["15"]


def test_a_number_from_the_question_still_needs_a_cited_chunk():
    # Question: "Is the 2-year warranty valid?" — the answer may not just repeat "2".
    violations = check("Yes, the 2 year warranty applies.", ["c1"], CHUNKS)
    assert [v.detail for v in violations] == ["2"]


def test_not_covered_and_out_of_scope_skip_the_number_check():
    assert check("The sheet doesn't mention a 2-year warranty.", [], CHUNKS,
                 status="NOT_COVERED") == []
    assert check("I can't help with that.", [], CHUNKS, status="OUT_OF_SCOPE") == []
    assert [v.code for v in check("No.", ["c5"], CHUNKS, status="NOT_COVERED")] == \
        ["UNKNOWN_CITATION"]


def test_hindi_and_hinglish_answers():
    assert check("इसकी कीमत ₹४५ है।", ["c1"], CHUNKS) == []
    assert check("Box of 6 ka price ₹1,299 hai.", ["c1"], CHUNKS) == []
    assert [v.detail for v in check("Iska price ₹50 hai.", ["c1"], CHUNKS)] == ["50"]
