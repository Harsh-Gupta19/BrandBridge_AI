"""Matching v2 N09: the second judge's paste-in file and answer validation."""

import pytest

from app.ml.training.matching_v2 import second_judge as sj

ITEMS = [("i001", {"campaign": "CAMP one", "creator": "CRE one"}),
         ("i002", {"campaign": "CAMP two", "creator": "CRE two"})]


def test_export_has_rubric_cards_and_no_private_examples():
    text = sj.export_text(ITEMS)
    assert "Would this brand want this creator" in text and "Would this creator accept" in text
    assert "=== i001\nCAMPAIGN\nCAMP one\n\nCREATOR\nCRE one\n" in text
    assert "Example" not in text and "JUDGE_EXAMPLES" not in text
    assert "part 1 of 2" in sj.export_text(ITEMS[:1], (1, 2))


def _ok(key="i001"):
    return {"key": key, "brand": 2, "creator": 1, "unsure": False, "reason": "fine"}


def test_parse_answer_ignores_code_fences():
    assert sj.parse_answer('```json\n[{"key": "i001"}]\n```') == [{"key": "i001"}]
    with pytest.raises(ValueError):
        sj.parse_answer("no list here")


def test_answer_problems():
    keys = {"i001", "i002"}
    assert sj.answer_problems([_ok(), _ok("i002")], keys, set()) == []
    assert sj.answer_problems([], keys, set())
    bad = [{**_ok(), "brand": 4}, {**_ok("i009")}, {**_ok("i002"), "extra": 1}, _ok("i002")]
    problems = " | ".join(sj.answer_problems(bad, keys, set()))
    for needle in ("brand must be", "not a key", "keys must be exactly", "twice"):
        assert needle in problems
    assert "already imported" in " ".join(sj.answer_problems([_ok()], keys, {"i001"}))
    assert sj.answer_problems([{**_ok(), "unsure": "no"}], keys, set())
    assert sj.answer_problems([{**_ok(), "brand": True}], keys, set())


def test_page_export_is_detected_and_converted():
    export = {"sheet_id": "judge_check_v1", "sheet_hash": "h", "items": {
        "i002": {"marks": {"brand_rating": 1, "creator_rating": 0, "unsure": ["unsure"], "note": "n"}},
        "i001": {"marks": {"brand_rating": 3, "creator_rating": 2}}}}
    assert sj.detect(export) == "page_export" and sj.detect([]) == "answer_list" and sj.detect(3) == "unknown"
    items = sj.from_page_export(export)
    assert items[0] == {"key": "i001", "brand": 3, "creator": 2, "unsure": False, "reason": ""}
    assert items[1]["unsure"] is True and items[1]["reason"] == "n"
    keys = {"i001", "i002", "i003"}
    assert sj.answer_problems(items, keys, set(), require_reason=False) == []
    assert sj.answer_problems(items, keys, set())  # a pasted answer needs a reason
    assert sj.coverage_problems(items, keys) == ["1 keys missing (first: ['i003'])"]
