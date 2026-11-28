"""LLMBudget (scripts/_llm_budget.py): total cap, run 3's per-day cap and throttle wait."""

from __future__ import annotations

import json

import pytest

from scripts import _llm_budget
from scripts._llm_budget import BudgetExceeded, LLMBudget


def test_per_day_cap_counts_requests_per_quota_day(tmp_path, monkeypatch):
    monkeypatch.setattr(_llm_budget, "quota_day", lambda: "2026-11-27")
    budget = LLMBudget(tmp_path / "calls.json", limit=520, per_day=3)
    assert budget.fits(3) and not budget.fits(4)
    for _ in range(2):
        budget.count_request()
    assert (budget.used_today(), budget.left_today()) == (2, 1)
    with pytest.raises(BudgetExceeded):
        budget.before_call()  # a call may take 2 requests: 2 + 2 > 3
    monkeypatch.setattr(_llm_budget, "quota_day", lambda: "2026-11-28")
    budget.before_call()  # a new quota day
    stored = json.loads((tmp_path / "calls.json").read_text(encoding="utf-8"))
    assert stored["days"] == {"2026-11-27": 2} and stored["used"] == 2


def test_total_cap_still_applies_and_old_files_load(tmp_path):
    path = tmp_path / "calls.json"
    path.write_text(json.dumps({"used": 258, "limit": 260}), encoding="utf-8")
    budget = LLMBudget(path, limit=520, per_day=200)
    assert budget.used == 258 and budget.fits(200) and not budget.fits(263)
