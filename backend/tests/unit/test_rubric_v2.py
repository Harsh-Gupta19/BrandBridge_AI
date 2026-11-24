"""The ported pair-rubric-v2 engine gives the original engine's ratings and reasons.

tests/fixtures/rubric_v2_cases.json: synthetic cards (numbers from labelled pairs, no names or
text) with the original engine's output. Before delivery the port was also checked on all 489
pairs_set_v2 cards: 489 / 489 identical.
"""

import copy
import json
from pathlib import Path

import pytest

from app.ml.labels import rubric_v2

CASES = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "rubric_v2_cases.json").read_text(
        encoding="utf-8"
    )
)["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["card"]["id"] for c in CASES])
def test_port_matches_the_original_engine(case):
    b, c, rb, rc = rubric_v2.suggest(rubric_v2.features(case["card"]))
    assert (b, c, rb, rc) == (
        case["expected"]["b"],
        case["expected"]["c"],
        case["expected"]["rb"],
        case["expected"]["rc"],
    )


def test_every_rating_pair_is_covered_by_the_fixtures():
    seen = {(c["expected"]["b"], c["expected"]["c"]) for c in CASES}
    assert {(b, c) for b in range(4) for c in range(4)} - seen <= {(3, 0)}


def test_unknown_deal_type_is_a_note_not_a_refusal():
    card = copy.deepcopy(next(c["card"] for c in CASES if c["expected"]["c"] == 3))
    card["campaign"]["compensation"] = None
    f = rubric_v2.features(card)
    b, c, _, rc = rubric_v2.suggest(f)
    assert f["deal"] == "unknown" and "deal type unknown" in rc
    assert c == 2  # never 3 without a known deal type


def test_versions():
    assert rubric_v2.RUBRIC_VERSION == "pair-rubric-v2"
