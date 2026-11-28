"""Intra-rater agreement of the error-coding recheck (D184): synthetic rows only."""

import numpy as np
import pandas as pd
import pytest

from app.ml.training.content_understanding.experiments.phase6 import recheck as RC


def test_codes_in_written_order():
    assert RC.codes_of("G1; M1") == ["G1", "M1"]
    assert RC.codes_of("g2,t1") == ["G2", "T1"]
    assert RC.codes_of(float("nan")) == []


def test_kappa_known_values():
    a = np.array(["x", "x", "y", "y"])
    assert RC.kappa(a, a) == pytest.approx(1.0)
    assert RC.kappa(a, np.array(["y", "y", "x", "x"])) == pytest.approx(-1.0)
    assert np.isnan(RC.kappa(np.array(["x", "x"]), np.array(["x", "x"])))


def test_match_agreement_and_disagreements():
    first = pd.DataFrame({"sheet_id": ["E1", "E2", "E3", "E4"], "head": ["intent"] * 4,
                          "codes": ["G1", "G2", "M1;G1", "T1"]})  # fmt: skip
    recheck = pd.DataFrame({"recheck_id": ["R1", "R2", "R3", "R4"], "head": ["intent"] * 4,
                            "codes": ["G1", "G1", "M1", "T1"]})  # fmt: skip
    key = pd.DataFrame(
        {"recheck_id": ["R1", "R2", "R3", "R4"], "sheet_id": ["E1", "E2", "E3", "E4"]}
    )
    m = RC.match(first, recheck, key)
    res = RC.agreement(m)
    assert res["items"] == 4
    assert res["primary_code"]["agreement"] == pytest.approx(0.75)
    assert res["g1_vs_not_g1"]["agreement"] == pytest.approx(0.5)
    assert {d["recheck_id"] for d in RC.disagreements(m)} == {"R2", "R3"}
    assert "text" not in RC.disagreements(m)[0]


def test_match_refuses_mismatched_heads():
    first = pd.DataFrame({"sheet_id": ["E1"], "head": ["intent"], "codes": ["G1"]})
    recheck = pd.DataFrame({"recheck_id": ["R1"], "head": ["language"], "codes": ["G1"]})
    key = pd.DataFrame({"recheck_id": ["R1"], "sheet_id": ["E1"]})
    with pytest.raises(SystemExit):
        RC.match(first, recheck, key)
