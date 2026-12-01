"""The Monastery matching snapshot (Phase 9) on synthetic data: compaction, decision rows and the privacy check."""

from __future__ import annotations

from app.ml.training.matching_experiment import snapshot as sn


def test_strip_detail_drops_every_detail_block():
    doc = {"a": {"detail": {"big": 1}, "table": {"x": 1}}, "b": [{"detail": 2, "y": 3}]}
    assert sn.strip_detail(doc) == {"a": {"table": {"x": 1}}, "b": [{"y": 3}]}


def test_decision_rows_parse_the_table_and_rewrite_a_bare_at_k():
    text = ("| Id | Date | Decision |\n|---|---|---|\n"
            "| M01 | 2026-11-29 | **First.** saturate at @5 while NDCG@5 stays |\n"
            "not a row\n| M02 | 2026-11-30 | Second. |\n")
    rows = sn.decision_rows(text)
    assert [r["id"] for r in rows] == ["M01", "M02"]
    assert rows[0]["decision"] == "**First.** saturate at top-5 while NDCG@5 stays"
    assert rows[1] == {"id": "M02", "date": "2026-11-30", "decision": "Second."}


def test_privacy_problems_flags_ids_and_pair_keys():
    assert sn.privacy_problems({"a": {"mean": 0.5, "ci95": [0.4, 0.6]}, "text": "NDCG@5 top-5"}) == []
    assert sn.privacy_problems({"campaign_id": "x"})
    assert sn.privacy_problems({"note": "12345678-1234-1234-1234-123456789abc"})
    assert sn.privacy_problems({"note": "write to someone@example.com"})


def test_slices_keep_counts_and_mutual_only():
    report = {"objective": {"SALES": {"combined": {"all": {
        "campaigns": 3, "pairs": 20, "random_mutual": 0.4, "ndcg_brand": {"mean": 0.9},
        "ndcg_mutual": {"mean": 0.7, "ci95": [0.6, 0.8], "n": 3}}}}}}
    assert sn.slices(report) == {"objective": {"SALES": {"campaigns": 3, "pairs": 20, "random_mutual": 0.4,
                                                         "ndcg_mutual": {"mean": 0.7, "ci95": [0.6, 0.8], "n": 3}}}}


def test_findings_list_every_defect_and_gap_with_its_decision():
    ids = [f["id"] for f in sn.FINDINGS]
    assert ids == ["D1", "D2", "D3", "G1", "G2", "G3", "G4", "G5"]
    assert all(f["m"] and all(m.startswith("M") for m in f["m"]) for f in sn.FINDINGS)
    assert dict((f["id"], f["m"]) for f in sn.FINDINGS)["D2"] == ["M62"]
