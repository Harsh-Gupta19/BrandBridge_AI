"""scripts/ops/compare_all_creators.py: the all-creators old-vs-v1.1 roll-up. The roll-up is pure
(records in, numbers out); the run uses a fake per-creator comparison, and the creator selection
runs against the in-memory database with a fake v1.1 runtime. Nothing is ever written."""

import json
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from app.models.content_intelligence import ContentItemPrediction
from scripts.ops import compare_all_creators as C
from tests.support.content_db import creator
from tests.unit.test_content_shadow import FakeRuntime, _register


def report(posts, cat, lang, comm, *, old=None, new=None):
    return {"creator_id": "x", "posts_compared": posts,
            "agreement": {"category": cat, "language": lang, "commercial_intent": comm},
            "old": old, "new": new,
            "disagreements": {"category": [{"item_id": "p1", "url": "https://x/p1", "old": "a", "new": "b"}],
                              "language": [], "commercial_intent": []}}


def summary(category, language="en", sponsored=0.1, support=True, areas=None):
    return {"category_shares": {category: 0.7, "other": 0.3}, "language_shares": {language: 1.0},
            "sponsored_share": sponsored, "sufficient_support": support,
            "content_areas": areas or [category]}


def rec(creator_id, posts, cat, lang, comm, old_cat="food", new_cat="food", **kw):
    return C.record(creator_id, report(posts, cat, lang, comm, old=summary(old_cat, **kw),
                                       new=summary(new_cat, **kw)))


def test_a_record_keeps_ids_and_labels_but_no_caption_text():
    r = rec("c1", 20, 0.9, 1.0, 0.8, old_cat="food", new_cat="fitness")
    assert r["top_category"] == {"old": "food", "new": "fitness"}
    assert r["disagreements"]["category"] == [{"item_id": "p1", "url": "https://x/p1", "old": "a", "new": "b"}]
    assert "caption" not in json.dumps(r)


def test_top_label_ties_are_broken_the_same_way_every_time():
    assert C._top({"b": 0.5, "a": 0.5}) == "a" and C._top({}) is None and C._top(None) is None


def test_the_rollup_weights_agreement_by_posts_and_counts_creator_changes():
    records = [rec("a", 100, 0.90, 1.0, 1.0),
               rec("b", 100, 0.50, 0.9, 0.9, old_cat="food", new_cat="fitness"),
               rec("c", 0, None, None, None),                      # nothing in common yet
               rec("d", 50, 0.97, 1.0, 1.0, sponsored=0.4)]
    roll = C.rollup(records)
    assert roll["creators_in_report"] == 4 and roll["creators_with_posts_in_both"] == 3
    assert roll["posts_compared"] == 250
    assert roll["post_level_agreement"]["category"] == round((90 + 50 + 48.5) / 250, 4)
    assert roll["creators_by_agreement"]["category"] == {"95-100%": 1, "80-95%": 1, "50-80%": 1,
                                                         "below 50%": 0}
    changed = roll["creator_level"]["top_category_changed"]
    assert changed["creators"] == 1 and changed["of"] == 3  # no-common-post creators are left out
    assert roll["top_category_moves"] == [{"from": "food", "to": "fitness", "creators": 1}]
    assert roll["lowest_agreement_creators"][0]["creator_id"] == "b"  # worst field first


def test_creators_without_posts_in_both_sets_do_not_count_as_changed():
    nothing_old = C.record("n", report(0, None, None, None, old=summary("food", support=False, areas=[]),
                                       new=summary("food", support=True)))
    level = C.rollup([nothing_old])["creator_level"]
    assert level["content_areas_changed"] == {"creators": 0, "of": 0}
    assert level["support_flag_flipped"] == {"creators": 0, "of": 0}


def test_sponsored_shift_and_support_flips_are_counted():
    moved = C.record("m", report(20, 1.0, 1.0, 1.0, old=summary("food", sponsored=0.1),
                                 new=summary("food", sponsored=0.4, support=False)))
    still = rec("s", 20, 1.0, 1.0, 1.0)
    roll = C.rollup([moved, still])
    level = roll["creator_level"]
    assert level["sponsored_share_moved_by_10pt_or_more"]["creators"] == 1
    assert level["support_flag_flipped"] == {"creators": 1, "of": 2}


def test_an_empty_report_does_not_divide_by_zero_and_renders():
    roll = C.rollup([])
    assert roll["posts_compared"] == 0 and roll["post_level_agreement"]["category"] is None
    assert "Content models: old (active) vs v1.1" in C.markdown(roll)


def test_the_markdown_names_the_numbers_a_person_looks_for():
    roll = C.rollup([rec("a", 100, 0.9, 1.0, 1.0, old_cat="food", new_cat="fitness")])
    text = C.markdown(roll)
    assert "Top category differs: 1 of 1" in text and "| food | fitness | 1 |" in text


# ---- the run, against the in-memory database ---------------------------------------------------

@pytest.fixture
def db(content_db):
    return content_db


def factory(db):
    @contextmanager
    def session():
        yield db
    return session


def fake_compare(db, creator_id):
    return report(30, 0.9, 1.0, 1.0, old=summary("food"), new=summary("food"))


def test_only_creators_with_v1_1_rows_are_listed_and_exclusions_apply(db, tmp_path):
    from app.models.user import User

    _register(db, tmp_path)
    scored, _ = creator(db, ["Weekend pasta recipe"])
    held_out, _ = creator(db, ["a test post"])
    skipped, _ = creator(db, ["excluded by email"])
    unscored_scored, _ = creator(db, ["one more"])
    held_out.ml_split, held_out.ml_split_assigned_at = "test", datetime.now(UTC)
    db.commit()
    from app.services import content_shadow as CS
    CS.ShadowCatchUp(db, FakeRuntime()).run()
    assert db.scalar(select(func.count()).select_from(ContentItemPrediction)) > 0
    everyone = {scored.id, held_out.id, skipped.id, unscored_scored.id}
    assert set(C.creator_ids(db, excluded_splits=[])) == everyone
    email = db.get(User, skipped.user_id).email
    assert set(C.creator_ids(db, excluded_emails=[email.upper()])) == everyone - {skipped.id, held_out.id}


def test_without_registered_candidates_the_run_refuses(db):
    with pytest.raises(SystemExit, match="not registered"):
        C.creator_ids(db)


def test_the_run_writes_a_report_never_the_database_and_resumes(db, tmp_path):
    _register(db, tmp_path)
    creator(db, ["Weekend pasta recipe"])
    creator(db, ["a second creator"])
    from app.services import content_shadow as CS
    CS.ShadowCatchUp(db, FakeRuntime()).run()
    rows_before = db.scalar(select(func.count()).select_from(ContentItemPrediction))
    out = tmp_path / "report"
    first = C.run(factory(db), out, excluded_splits=[], limit=1, compare=fake_compare)
    assert first["creators"] == 2 and first["compared_now"] == 1
    again = C.run(factory(db), out, excluded_splits=[], compare=fake_compare)
    assert again["compared_now"] == 1  # only the one not done yet
    assert len((out / "creators.jsonl").read_text().splitlines()) == 2
    final = json.loads((out / "rollup.json").read_text())
    assert final["creators_with_posts_in_both"] == 2 and final["posts_compared"] == 60
    assert (out / "SUMMARY.md").read_text().startswith("# Content models")
    assert C.run(factory(db), out, excluded_splits=[], compare=fake_compare)["compared_now"] == 0
    assert db.scalar(select(func.count()).select_from(ContentItemPrediction)) == rows_before
