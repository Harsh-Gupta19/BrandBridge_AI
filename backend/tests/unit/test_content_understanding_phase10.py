"""Phase 10 (D178): snapshot v7 privacy check and table parsing (no data needed)."""

import json
from pathlib import Path

import pytest

from app.ml.training.content_understanding.experiments.phase10 import snapshot as S


@pytest.mark.parametrize(
    "bad",
    [
        {"x": "0001f7d5-df2f-5f63-b9e1-9eda9ab7cdec"},
        {"x": "thanks @some.creator for this"},
        {"x": "see https://example.org/post"},
        {"x": "write to someone@example.org"},
        {"rows": [{"post_id": "p1", "label": "travel"}]},
        {"x": {"caption": "anything"}},
    ],
)
def test_privacy_check_flags_ids_handles_links_emails_and_per_post_rows(bad):
    assert S.privacy_violations(bad)


def test_privacy_check_allows_aggregates_user_and_hashes():
    ok = {
        "text": "Collab with @user next week",
        "run_id": "20261127_p4_C_C1_multitask_s13_6965d8b6",
        "sha256": "4125f8e90f1d04e20331efbf7082d47290aed69f87dd63e7a4b924e5149b1487",
        "category": {"value": 0.81, "ci95": [0.77, 0.84]},
    }
    assert S.privacy_violations(ok) == []


def test_committed_snapshot_v7_passes_the_privacy_check():
    if not S.OUT.exists():
        pytest.skip("snapshot v7 not built yet")
    assert S.privacy_violations(json.loads(S.OUT.read_text())) == []


def test_markdown_table_parser_and_link_scrub():
    text = "intro\n| Id | Date | Text |\n|---|---|---|\n| D1 | 2026 | a `b` |\n| D2 | 2026 | c |\n\nafter"
    assert S.md_table(text, "| Id | Date") == [["D1", "2026", "a `b`"], ["D2", "2026", "c"]]
    assert S.scrub("see https://x.org/a now") == "see [link] now"


def test_history_reports_the_missing_v2(tmp_path, monkeypatch):
    for v in (1, 3, 4):
        (tmp_path / f"monastery_snapshot_v{v}.json").write_text("{}")
    monkeypatch.setattr(S, "DOCS", Path(tmp_path))
    h = S.history()
    assert h["missing"] == [v for v in range(1, S.VERSION + 1) if v not in (1, 3, 4, S.VERSION)]
    assert S.VERSION in h["versions"]


def test_report_builds_from_the_snapshot_with_diagrams_and_no_private_data(tmp_path, monkeypatch):
    from app.ml.training.content_understanding.experiments.phase10 import report as RP

    if not S.OUT.exists():
        pytest.skip("snapshot v7 not built yet")
    monkeypatch.setattr(RP, "FIG", tmp_path)
    text = RP.build(json.loads(S.OUT.read_text()))
    assert text.count("```mermaid") == 3
    for h in (
        "## 1. Summary",
        "## 2. Answers to the research questions",
        "## 10. Test results",
        "## 12. Limitations",
        "## 15. Reproducibility",
    ):
        assert h in text
    assert len(list(tmp_path.glob("*.svg"))) >= 12
    assert S.privacy_violations({"report": text.replace("<br/>", " ")}) == []
