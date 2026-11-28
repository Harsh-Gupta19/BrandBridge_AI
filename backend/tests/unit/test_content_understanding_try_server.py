""" "Try a caption" server (D197): synthetic captions and a stand-in pipeline only (no bundles)."""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.ml.training.content_understanding.bundles import server as SV
from app.ml.training.content_understanding.experiments.phase10 import example_trace as ET


def _out() -> dict:
    """A loader output (Pipeline.predict) for a synthetic caption."""
    single = {"temperature": 1.0, "raw_confidence": 0.9, "after_rules_confidence": 0.9,
              "calibrated_confidence": 0.9, "tau": 0.7, "abstain": False, "rule_fired": None,
              "rule_label": None}  # fmt: skip
    dims1 = ("category", "subcategory", "intent", "commercial_intent", "language")
    dims2 = ("subject_tags", "editorial_format")
    final = {d: {"label": "x", "confidence": 0.9, "abstain": False, "decided_by": "MODEL",
                 "component": "A"} for d in dims1}  # fmt: skip
    final.update({d: {"labels": ["t"], "decided_by": "MODEL", "component": "C1",
                      "scores": {"t": 0.95}} for d in dims2})  # fmt: skip
    models = {
        d: {"component": "A", "top3_raw": [["x", 0.9], ["y", 0.05], ["z", 0.05]]} for d in final
    }
    for d in dims2:
        models[d]["vs_threshold"] = [{"label": "t", "score": 0.95, "threshold": 0.5, "kept": True}]
    prepare = {"removed_lines": [], "links": [], "affiliate_flag": False,
               "hashtags": {"content": [], "content_segmented": [], "generic": [], "disclosure": [],
                            "inline": [], "trailing": []},
               "handles_masked": 0, "body": "a synthetic caption", "tags_section": [],
               "links_section": [], "budget": {"max_tokens": 256, "tokens_used": 8, "body_tokens": 4,
                                               "truncated": False},
               "cut": None, "model_input": "query: a synthetic caption",
               "language_input": "a synthetic caption", "hashtag_prior_tags_used": 0,
               "gate_unclear": False}  # fmt: skip
    decide = {d: dict(single) for d in dims1}
    decide.update({d: {"rule": "shrunk", "cap": None} for d in dims2})
    return {"prepare": prepare, "models": models, "decide": decide, "final": final,
            "bundles": {"output01": "id1"}}  # fmt: skip


class FakePipeline:
    bundles = {"output01": {"bundle_id": "id1"}, "commercial_intent": {"bundle_id": "id2"},
               "language": {"bundle_id": "id3"}}  # fmt: skip

    def __init__(self, fail: bool = False):
        self.fail, self.calls = fail, []

    def predict(self, caption, *, platform, stored_hashtags=None):
        self.calls.append((platform, stored_hashtags))
        if self.fail:
            raise RuntimeError(f"boom while reading {caption}")
        return _out()


def test_health_and_predict_return_the_example_trace_format():
    pipe = FakePipeline()
    c = TestClient(SV.create_app(pipe))
    h = c.get("/health").json()
    assert (
        h["ok"]
        and h["max_caption"] == 5000
        and set(h["bundles"]) == {"output01", "commercial_intent", "language"}
    )
    r = c.post(
        "/predict",
        json={"caption": "a synthetic caption", "platform": "instagram", "hashtags": ["food"]},
    )
    assert r.status_code == 200
    t = r.json()
    assert t["path"] == ET.PATH and [s["node"] for s in t["steps"]] == ET.PATH
    assert t["platform"] == "instagram" and t["notes"] == SV.NOTES
    assert pipe.calls == [("INSTAGRAM", ["food"])]


def test_invalid_requests_are_refused_without_echoing_the_caption():
    c = TestClient(SV.create_app(FakePipeline()))
    long = c.post("/predict", json={"caption": "z" * 5001, "platform": "youtube"})
    assert long.status_code == 422 and "zzzz" not in long.text
    assert long.json() == {"detail": "invalid request", "fields": ["caption"]}
    assert c.post("/predict", json={"caption": "hi", "platform": "tiktok"}).json()["fields"] == [
        "platform"
    ]
    assert c.post("/predict", json={"caption": "", "platform": "youtube"}).status_code == 422


def test_a_failure_answers_500_and_never_prints_the_caption(capsys):
    c = TestClient(SV.create_app(FakePipeline(fail=True)), raise_server_exceptions=False)
    r = c.post("/predict", json={"caption": "secret synthetic words", "platform": "youtube"})
    assert r.status_code == 500 and r.json() == {"detail": "prediction failed"}
    printed = capsys.readouterr()
    assert "secret synthetic words" not in printed.out + printed.err
    assert "RuntimeError" in printed.err


def test_binds_to_localhost_only_and_refuses_to_start_on_a_hash_mismatch(monkeypatch, tmp_path):
    from app.ml.training.content_understanding.bundles import check as CK
    from app.ml.training.content_understanding.bundles.predict import BundleError

    assert SV.HOST == "127.0.0.1"
    for n in ("output01", "commercial_intent", "language"):
        (tmp_path / n).mkdir()

    def bad_load(*_a, **_k):
        raise BundleError("output01: a/category/linear.npz changed")

    monkeypatch.setattr(CK, "load", bad_load)
    with pytest.raises(SystemExit, match="refusing to start"):
        SV.main(["--bundles", str(tmp_path), "--encoder", str(tmp_path)])


def test_the_viewer_example_is_the_follow_one_caption_caption():
    ts = (
        Path(__file__).resolve().parents[3] / "frontend/src/features/monastery/data/tryCaption.ts"
    ).read_text()
    m = re.search(r'id: "ghatkopar",\s*platform: "youtube",\s*caption:\s*("(?:[^"\\]|\\.)*")', ts)
    assert m and json.loads(m.group(1)) == ET.CAPTION
