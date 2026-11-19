"""Private report joins/escaping; synthetic captions only, no inference or DB."""

import copy
import json
from pathlib import Path

import pytest
from experiments.output_01.portable.brandbridge_output01.preprocessing import prepare, sha
from scripts.build_output01_prediction_review import joined_records, render_page, safe_json

ROOT = Path(__file__).resolve().parents[3]
ASSET = json.loads((ROOT / "experiments/output_01/configs/preprocessing_v1.json").read_text())


def fixture_records():
    source = {
        "post_id": "fixture",
        "creator_id": "creator",
        "caption": "Synthetic caption नमस्ते",
        "stored_hashtags": [],
    }
    prep = prepare(source["caption"], [], ASSET)
    pred = {
        "post_id": "fixture",
        "creator_id": "creator",
        "input_index": 0,
        "model_text": prep["model_text"],
        "input_hash": sha(prep["model_text"]),
    }
    return (
        [pred],
        {"fixture": source},
        {"fixture": {"platform": "INSTAGRAM", "data_provenance": "SYNTHETIC"}},
    )


def test_join_requires_exact_caption_creator_and_input_identity():
    p, s, m = fixture_records()
    joined = joined_records(p, s, m, ASSET, [["context", [], "Fixture review"]])
    assert joined[0]["caption"] == s["fixture"]["caption"]
    changed = copy.deepcopy(p)
    changed[0]["creator_id"] = "different"
    with pytest.raises(ValueError, match="creator"):
        joined_records(changed, s, m, ASSET, [["context", [], "Fixture"]])
    changed = copy.deepcopy(s)
    changed["fixture"]["caption"] = "Different content"
    with pytest.raises(ValueError, match="hash mismatch"):
        joined_records(p, changed, m, ASSET, [["context", [], "Fixture"]])


def test_duplicate_and_missing_joins_rejected():
    p, s, m = fixture_records()
    with pytest.raises(ValueError, match="duplicate"):
        joined_records(p + p, s, m, ASSET, [])
    with pytest.raises(ValueError, match="ID sets"):
        joined_records(p, {}, m, ASSET, [])


def test_embedded_caption_json_cannot_end_script_or_execute_html():
    value = {"caption": '</script><script>alert("fixture")</script> नमस्ते & text'}
    encoded = safe_json(value)
    assert "<" not in encoded and json.loads(encoded) == value
    page = render_page([value], {"fixture": True})
    assert "</script><script>alert" not in page and "\\u003c/script" in page
    assert "textContent=text" in page and "fetch(" not in page
    assert 'src="https://' not in page and "__PAYLOAD__" not in page
