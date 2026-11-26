"""scripts/evaluate_ai_chains.py scoring helpers (no model, no database) and the sample file."""

import json
from pathlib import Path

from scripts.evaluate_ai_chains import latency_summary, percentile, same, score_brief

SAMPLE = Path(__file__).resolve().parents[1] / "fixtures" / "ai" / "briefs_sample.json"


def test_percentiles_are_nearest_rank():
    values = [100.0, 200.0, 300.0, 400.0, 1000.0]
    assert (percentile(values, 50), percentile(values, 95)) == (300.0, 1000.0)
    assert percentile([], 50) is None
    assert latency_summary([10.0, 30.0]) == {"n": 2, "p50_ms": 10.0, "p95_ms": 30.0}


def test_fields_compare_by_meaning():
    assert same(["INSTAGRAM", "YOUTUBE"], ["youtube", "instagram"])
    assert same(150000, 150000.0) and not same(150000, 15000)
    assert same("2026-12-05", "2026-12-05") and not same(["IN"], "IN")


def test_brief_scores_count_right_wrong_missed_and_extra():
    expected = {"objective": "LAUNCH", "budget_max": 150000, "min_followers": 10000}
    got = {"objective": "LAUNCH", "budget_max": 120000, "languages": ["en"]}
    assert score_brief(expected, got) == {"expected": 3, "right": 1, "wrong": 1, "missed": 1,
                                          "extra": 1}


def test_sample_briefs_are_well_formed():
    cases = json.loads(SAMPLE.read_text(encoding="utf-8"))
    assert len(cases) >= 4 and len({c["id"] for c in cases}) == len(cases)
    assert all(c["brief"] and c["expected"] for c in cases)
