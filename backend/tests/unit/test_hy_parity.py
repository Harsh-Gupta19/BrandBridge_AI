"""Parity of production HY with the Matching v3 experiment.

tests/fixtures/hy_parity_fixture_v1.json holds 500 v3 validation pairs (numbers only, no ids) with
the experiment's inputs and its scores: B0's brand side with content models off, the creator side,
the six CA components, the no-posts rule, HY + no-posts Sb and Sr, and both arms' ranks. Production
must reproduce every number with its own code and the production scoring-v2 weights.
"""

import json
import math
from collections import defaultdict
from pathlib import Path

import pytest

from app.core.matching.config import load_matching_config
from app.ml.inference import reciprocal
from app.services import content_alignment as ca

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "hy_parity_fixture_v1.json"
TOL = 1e-9


@pytest.fixture(scope="module")
def fixture():
    return json.loads(FIXTURE.read_text())


def test_fixture_weights_are_production_scoring_v2(fixture):
    scoring = load_matching_config("scoring-v2").scoring
    assert {o: dict(w) for o, w in scoring.brand_side.items()} == fixture["weights"]["brand"]
    assert dict(scoring.creator_side) == fixture["weights"]["creator"]
    assert load_matching_config("scoring-v2").gate.creator_side_gate == fixture["weights"]["gate"]
    assert ca.WEIGHTS == fixture["weights"]["ca_components"]
    assert fixture["max_reproduction_error"] == 0.0


def test_every_pair_reproduces(fixture):
    scoring = load_matching_config("scoring-v2").scoring
    gate = load_matching_config("scoring-v2").gate.creator_side_gate
    assert len(fixture["pairs"]) == 500 and sum(p["no_posts"] for p in fixture["pairs"]) == 60
    for p in fixture["pairs"]:
        e = p["expected"]
        weights = scoring.brand_weights(p["objective"])
        b0 = math.fsum(w * p["brand_features"][k] for k, w in weights.items())
        sc = math.fsum(w * p["creator_features"][k] for k, w in scoring.creator_side.items())
        assert b0 == pytest.approx(e["b0_sb"], abs=TOL)
        assert sc == pytest.approx(e["sc"], abs=TOL)
        assert (sc >= gate) == e["gate_pass"]
        value = ca.combine(p["ca_components"])
        if p["no_posts"]:
            assert value is None
            value = p["pool_min_ca_with_posts"] if p["pool_min_ca_with_posts"] is not None else 0.5
        else:
            assert value == pytest.approx(p["ca"], abs=TOL)
        assert value == pytest.approx(e["ca_np"], abs=TOL)
        sb = ca.hy_brand_side(b0, math.fsum(weights.values()), value)
        assert sb == pytest.approx(e["hynp_sb"], abs=TOL)
        assert reciprocal.reciprocal(sb, sc, scoring.combine) == pytest.approx(e["hynp_sr"], abs=TOL)


def test_relative_order_within_campaigns(fixture):
    """Sorting a campaign's fixture pairs as the harness does (gate pass, then Sr high, then HY's
    order) gives the experiment's HY + no-posts order."""
    by = defaultdict(list)
    for p in fixture["pairs"]:
        by[p["campaign"]].append(p)
    for pairs in by.values():
        ours = sorted(pairs, key=lambda p: (not p["expected"]["gate_pass"], -p["expected"]["hynp_sr"],
                                            p["expected"]["hy_rank_full_list"]))
        theirs = sorted(pairs, key=lambda p: p["expected"]["hynp_rank_full_list"])
        assert [id(p) for p in ours] == [id(p) for p in theirs]
