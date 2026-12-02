"""Matching v3 P7: CF2−NP (R07) and the replication verdict (synthetic data)."""

from app.ml.training.matching_v3 import p7
from app.ml.training.matching_v3.content_alignment import COMPONENTS


def _row(cid, pid, ca, posts=True):
    return {"campaign_id": cid, "creator_pid": pid, "ca": ca,
            **{f"c_{k}": (0.4 if posts else None) for k in COMPONENTS}}


def test_np_ca_uses_the_minimum_with_posts():
    rows = [_row("c1", "a", 0.3), _row("c1", "b", 0.1), _row("c1", "z", 0.5, posts=False),
            _row("c2", "y", 0.5, posts=False)]
    assert p7.np_ca(rows) == {"c1": {"z": 0.1}, "c2": {}}
    assert p7.no_posts(rows[2]) and not p7.no_posts(rows[0])


def test_np_order_moves_a_no_post_creator_down_and_reproduces_cf2():
    rows = [{"creator_pid": "z", "sb": 0.80, "sc": 0.8, "gate_pass": True},
            {"creator_pid": "a", "sb": 0.70, "sc": 0.8, "gate_pass": True},
            {"creator_pid": "b", "sb": 0.60, "sc": 0.8, "gate_pass": True}]
    ca = {"z": 0.5, "a": 0.3, "b": 0.1}
    assert p7.np_order(rows, ca, {}) == ["z", "a", "b"]  # nothing replaced: CF2's order
    # z: Sb 0.80 + 0.75 * (0.1 - 0.5) = 0.50 -> last
    assert p7.np_order(rows, ca, {"z": 0.1}) == ["a", "b", "z"]


def test_verdict_needs_rules_1_and_2():
    assert p7.verdict({"rule1": True, "rule2": True, "rule3": False})
    assert not p7.verdict({"rule1": True, "rule2": False})
