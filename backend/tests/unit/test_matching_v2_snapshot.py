"""Matching v2 P9 snapshot helpers and privacy check."""

from app.ml.training.matching_v2 import snapshot as sn


def test_decision_rows_and_at_k():
    text = "| N01 | 2026-12-01 | **Gate** mutual @5 rose |\n| M01 | 2026-11-01 | v1 row |\nnoise"
    rows = sn.decision_rows(text)
    assert rows == [{"id": "N01", "date": "2026-12-01", "decision": "**Gate** mutual top-5 rose"}]


def test_privacy_check_flags_ids_and_keys():
    assert sn.check({"a": {"mean": 0.5}}) == []
    assert sn.check({"campaign_id": "x"})
    assert sn.check({"note": "write to someone@example.com"})


def test_strip_paths():
    doc = {".local/x/y/w.json": "abc", "k": [".local/a/b.txt", "keep/this"]}
    assert sn.strip_paths(doc) == {"w.json": "abc", "k": ["b.txt", "keep/this"]}
