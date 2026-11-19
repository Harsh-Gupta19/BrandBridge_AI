"""Per-head selection uses matching trunks and frozen validation masks."""

import numpy as np
import pytest
from backend.tests.unit.test_output01_v12_ablations import data as source_fixture
from backend.tests.unit.test_output01_v12_ablations import make_baseline
from experiments.output_01.portable_v12.brandbridge_output01_v12 import per_head as ph


@pytest.fixture
def data():
    return source_fixture.__wrapped__()


def test_ties_parent_and_unavailable(data):
    _, val = data
    raw = {
        h: np.zeros((len(val["rows"]), len(ids)), dtype=np.float32)
        for h, ids in val["labels"].items()
    }
    av = {h: True for h in raw}
    best, _, curves = ph.choose_epochs({3: raw, 1: raw}, val, av)
    assert all(v["epoch"] == 1 for v in best.values())
    assert all(
        r["category_epoch_zero_based"] == 1
        for r in curves
        if r["head"] in ("subcategory", "subject_tags")
    )
    av["intent"] = False
    with pytest.raises(ValueError, match="unavailable"):
        ph.choose_epochs({1: raw}, val, av)


def test_fixture_bundle_resume_and_source_preservation(data, tmp_path, monkeypatch):
    package, caches, run, _ = make_baseline(data, tmp_path)
    before = {p: ph.digest(p) for root in (package, run) for p in root.rglob("*") if p.is_file()}
    # The statistical bootstrap implementation has separate tests; keep this smoke small.
    real = ph.bootstrap
    monkeypatch.setattr(ph, "bootstrap", lambda *a, **kw: real(*a, **{**kw, "resamples": 4}))
    result = ph.select(package, caches["validation"], run, tmp_path / "work", tmp_path / "output")
    assert result["training"] is False and result["test_accessed"] is False
    bundle = ph.PerHeadBundle(result["bundle"])
    assert 1 <= len(bundle.models) <= 5
    for head in bundle.config["heads"].values():
        assert head["matching_trunk_epoch"] == head["epoch_zero_based"]
    assert all(ph.digest(p) == sha for p, sha in before.items())
    monkeypatch.setattr(ph, "cached_logits", lambda *a: pytest.fail("completed run recomputed"))
    assert (
        ph.select(package, caches["validation"], run, tmp_path / "work", tmp_path / "output")
        == result
    )
    model = next((__import__("pathlib").Path(result["bundle"]) / "models").iterdir())
    model.write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        ph.PerHeadBundle(result["bundle"])


def test_children_use_selected_category_logits(data, monkeypatch):
    _, val = data
    raw = {
        e: {
            h: np.full((len(val["rows"]), len(ids)), e, dtype=np.float32)
            for h, ids in val["labels"].items()
        }
        for e in (0, 1)
    }
    calls = []
    real = ph.constrain

    def capture(raw_input, *args, **kwargs):
        calls.append(float(raw_input["category"][0, 0]))
        return real(raw_input, *args, **kwargs)

    monkeypatch.setattr(ph, "constrain", capture)

    # Force the category winner to epoch1; other head scores remain tied.
    def score(h, p, d):
        return len(calls) if h == "category" else 0.0

    monkeypatch.setattr(ph, "score_head", score)
    best, _, _ = ph.choose_epochs(raw, val, {h: True for h in val["labels"]})
    assert best["category"]["epoch"] == 1
    assert calls[2:4] == [1.0, 1.0]
