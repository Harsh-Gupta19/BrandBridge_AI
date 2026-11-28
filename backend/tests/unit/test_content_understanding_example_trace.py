"""Snapshot v10 (D192, D193): "How it works" text and the "Follow one caption" trace (synthetic)."""

from app.ml.training.content_understanding.experiments.phase10 import example_trace as ET
from app.ml.training.content_understanding.experiments.phase10 import explain as EX
from app.ml.training.content_understanding.experiments.phase10 import phase_b as PB
from app.ml.training.content_understanding.experiments.phase10 import snapshot as S


def test_every_map_node_has_a_plain_explanation():
    ids = {n["id"] for n in PB.pipeline_map(EX.EXPLAIN)["nodes"]}
    assert ids == set(EX.EXPLAIN)
    for e in EX.EXPLAIN.values():
        assert 3 <= len(e["summary"]) <= 5 and e["steps"]


def test_every_explain_number_appears_in_the_final_report_or_the_decisions():
    assert EX.check(PB.DOCS / "final_report.md", PB.DOCS / "DECISIONS.md") == {}
    assert EX.forms("30%") == ["30%", "0.3", "0.30"]


def test_number_extraction_and_a_missing_number_is_reported():
    assert EX.numbers("Test 0.815, +0.040† vs 9,611 fields; 98.0% of 6 creators") == [
        "0.815",
        "0.040",
        "9,611",
        "98.0%",
    ]
    bad = EX.numbers_missing(
        {"x": {"summary": ["score 0.123"], "steps": [], "more": []}}, "nothing here"
    )
    assert bad == {"x": ["0.123"]}


def _loader_output() -> dict:
    single = {
        "temperature": 1.0,
        "raw_confidence": 0.9,
        "after_rules_confidence": 0.9,
        "calibrated_confidence": 0.9,
        "tau": 0.7,
        "abstain": False,
        "rule_fired": None,
        "rule_label": None,
    }
    final = {
        d: {
            "label": "x",
            "confidence": 0.9,
            "abstain": False,
            "decided_by": "MODEL",
            "component": "A",
        }
        for d in ("category", "subcategory", "intent", "commercial_intent", "language")
    }
    final.update(
        {
            d: {"labels": ["t"], "decided_by": "MODEL", "component": "C1", "scores": {"t": 0.95}}
            for d in ("subject_tags", "editorial_format")
        }
    )
    vs = [{"label": "t", "score": 0.95, "threshold": 0.5, "kept": True}]
    models = {
        d: {"component": "A", "top3_raw": [["x", 0.9], ["y", 0.05], ["z", 0.05]]} for d in final
    }
    for d in ("subject_tags", "editorial_format"):
        models[d]["vs_threshold"] = vs
    prepare = {
        "removed_lines": [{"rule": "subscribe_ask", "text": "Subscribe @chan!"}],
        "links": [],
        "affiliate_flag": False,
        "hashtags": {
            "content": [],
            "content_segmented": [],
            "generic": [],
            "disclosure": ["ad"],
            "inline": [],
            "trailing": ["ad"],
        },
        "handles_masked": 1,
        "body": "hi @someone see https://amzn.to/x",
        "tags_section": ["ad"],
        "links_section": [],
        "budget": {"max_tokens": 256, "tokens_used": 20, "body_tokens": 10, "truncated": False},
        "cut": None,
        "model_input": "query: hi @user (affiliate link)",
        "language_input": "hi",
        "hashtag_prior_tags_used": 0,
        "gate_unclear": False,
    }
    decide = {
        d: dict(single)
        for d in ("category", "subcategory", "intent", "commercial_intent", "language")
    }
    decide.update(
        {d: {"rule": "shrunk", "cap": None} for d in ("subject_tags", "editorial_format")}
    )
    return {"prepare": prepare, "models": models, "decide": decide, "final": final, "bundles": {"output01": "id"}}  # fmt: skip


def test_trace_follows_the_path_and_passes_the_privacy_check():
    t = ET.build_trace(_loader_output())
    assert [s["node"] for s in t["steps"]] == ET.PATH
    assert S.privacy_violations(t) == []
    prep = next(s for s in t["steps"] if s["node"] == "preprocess_v2")
    assert "[link: amzn.to/x]" in prep["body"] and "@user" in prep["body"]
    assert ET.shown("go https://amzn.to/3xYzAbC now") == "go [link: amzn.to/3xYzAbC] now"


def test_synthetic_predictions_keep_gold_dimensions_and_the_decision_fields():
    import numpy as np

    from app.ml.training.content_understanding.experiments.labels import spec
    from app.ml.training.content_understanding.experiments.phase10 import (
        synthetic_predictions as SP,
    )

    cats = list(spec("category").labels)
    dec = {"category": {"component": "A", "index": np.array([0, 1]), "confidence": np.array([0.9, 0.4]),
                        "abstain": np.array([False, True]), "decided_by": np.array(["MODEL", "MODEL"])}}  # fmt: skip
    ex = [
        {"ref": "ex01", "gold": {"category": cats[0]}},
        {"ref": "ex02", "gold": {"category": cats[0]}},
    ]
    out = SP.predicted(ex, dec)
    assert out[0]["predicted"]["category"] == {"system": "A", "label": cats[0], "confidence": 0.9,
                                               "abstain": False, "decided_by": "MODEL"}  # fmt: skip
    assert out[1]["predicted"]["category"]["abstain"] is True
    assert set(out[1]["predicted"]) == {"category"}
