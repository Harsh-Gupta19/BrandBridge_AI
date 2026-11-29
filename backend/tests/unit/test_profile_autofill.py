"""Filling "What you create about" and "Topics you actually cover" from the posts."""

from app.ml.content.profile_autofill import AUTOFILL_KEY, autofill

NAMES = {"pasta": "Pasta", "street_food": "Street food", "yoga": "Yoga"}


def analysis(areas=("food",), tags=("pasta", "street_food"), **extra):
    return {"output01": {"category_shares": {a: 1 / len(areas) for a in areas},
                         "content_areas": list(areas),
                         "top_subject_tags": [{"id": t, "share": 0.5} for t in tags]},
            **extra}


def test_an_empty_profile_is_filled_from_the_models():
    cats, topics, record = autofill([], [], analysis(), NAMES)
    assert cats == ["food"] and topics == ["pasta", "street food"]
    assert record["source"] == "models" and record["categories"] == ["food"]


def test_the_creators_own_values_are_kept_first_and_never_duplicated():
    cats, topics, _ = autofill(["travel", "food__recipes"], ["Pasta", "my vlog"],
                               analysis(areas=("food", "fitness")), NAMES)
    assert cats == ["travel", "food__recipes", "fitness"]  # food is already there (narrowed)
    assert topics == ["Pasta", "my vlog", "street food"]


def test_at_most_four_categories():
    cats, _, _ = autofill(["a", "b", "c"], [], analysis(areas=("food", "fitness")), NAMES)
    assert cats == ["a", "b", "c", "food"]


def test_new_model_results_replace_only_what_the_fill_added():
    cats, topics, record = autofill([], [], analysis(), NAMES)
    later = analysis(areas=("fitness",), tags=("yoga",), autofill=record)
    cats, topics, _ = autofill(cats + ["travel"], topics + ["my vlog"], later, NAMES)
    assert cats == ["travel", "fitness"] and topics == ["my vlog", "yoga"]


def test_a_value_the_creator_deleted_is_not_put_back():
    cats, topics, record = autofill([], [], analysis(), NAMES)
    again = analysis(autofill=record)
    cats, topics, record = autofill([], ["pasta"], again, NAMES)  # deleted food, street food
    assert cats == [] and topics == ["pasta"]
    assert record["dismissed_categories"] == ["food"]
    assert record["dismissed_topics"] == ["street food"]
    # still dismissed on the next run
    cats, topics, _ = autofill(cats, topics, analysis(autofill=record), NAMES)
    assert cats == [] and topics == ["pasta"]


def test_a_category_added_on_the_graph_goes_in_first_and_beats_a_dismissal():
    record = {"categories": [], "topics": [], "dismissed_categories": ["travel"],
              "dismissed_topics": []}
    data = analysis(areas=("food",), human_edits={"added_categories": ["travel"]},
                    **{AUTOFILL_KEY: record})
    cats, _, _ = autofill([], [], data, NAMES)
    assert cats == ["travel", "food"]


def test_a_category_removed_on_the_graph_leaves_the_profile_if_the_fill_added_it():
    cats, topics, record = autofill([], [], analysis(areas=("food", "fitness")), NAMES)
    data = analysis(areas=("food", "fitness"), human_edits={"removed_categories": ["fitness"]},
                    **{AUTOFILL_KEY: record})
    cats, _, _ = autofill(cats, topics, data, NAMES)
    assert cats == ["food"]


def test_fallback_to_the_caption_analysis_and_nothing_without_either():
    legacy = {"status": "READY", "suggested_categories": ["food"], "suggested_topics": ["Millets"]}
    cats, topics, record = autofill([], [], legacy, NAMES)
    assert cats == ["food"] and topics == ["millets"] and record["source"] == "legacy"
    assert autofill(["x"], ["y"], {}, NAMES)[:2] == (["x"], ["y"])


def test_pre_filled_hashtags_of_the_posts_make_room_for_the_model_topics():
    current = ["#travelvlog", "trekking", "my own words"] + [f"tag{i}" for i in range(30)]
    hashtags = {"travelvlog", "trekking"} | {f"tag{i}" for i in range(30)}
    _, topics, _ = autofill([], current, analysis(), NAMES, post_hashtags=hashtags)
    assert topics == ["my own words", "pasta", "street food"]


def test_an_older_category_word_is_not_doubled_by_its_taxonomy_id():
    ids = {"beauty": "beauty_and_personal_care"}
    cats, _, _ = autofill(["beauty"], [], analysis(areas=("beauty_and_personal_care", "fashion")),
                          NAMES, lambda v: ids.get(v, v))
    assert cats == ["beauty", "fashion"]


def test_a_written_out_hashtag_is_replaced_even_if_no_post_has_it():
    _, topics, _ = autofill([], ["#day1", "street food"], analysis(), NAMES)
    assert topics == ["street food", "pasta"]
