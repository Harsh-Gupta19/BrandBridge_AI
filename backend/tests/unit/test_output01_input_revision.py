"""Source edits invalidate reviews even if frozen model preprocessing removes them."""

import pytest

from app.core.output01_inputs import prepare_input, source_input_hash


def test_urls_and_reach_hashtags_change_revision_but_not_model_text():
    before = prepare_input("A lovely day https://old.example", {"hashtags": ["#viral"]})
    after = prepare_input("A lovely day https://new.example", {"hashtags": ["#trending"]})
    assert before["model_text_hash"] == after["model_text_hash"]
    assert before["input_hash"] != after["input_hash"]
    assert source_input_hash("A lovely day", {}) == source_input_hash(
        "A lovely day", {"other_metadata": 123}
    )


def test_invalid_hashtags_still_have_distinct_source_revisions():
    with pytest.raises(ValueError):
        prepare_input("Caption", {"hashtags": "bad"})
    assert source_input_hash("Caption", {"hashtags": "bad"}) != source_input_hash(
        "Caption", {"hashtags": "different_bad"}
    )
