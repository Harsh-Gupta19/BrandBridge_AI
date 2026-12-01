"""HPC Topic 2 P4: the campaign-match graph writes one step per node and one per explain item,
and the profiled run gives the same result as an unprofiled one."""

from __future__ import annotations

import json
import time
from uuid import uuid4

import pytest
from test_match_graph import A, B, C, FakeDeps, resume, start

from app.ai.agents import nodes
from app.observability import steps

BEFORE_APPROVAL = [fn.__name__ for fn in nodes.ORDER][:-1]  # stops before the draft node
EXPLAIN_S = 0.1


class SlowExplainDeps(FakeDeps):
    """Each explain waits like a (very fast) LLM call."""

    def explain(self, campaign_id, creator_id):
        time.sleep(EXPLAIN_S)
        return super().explain(campaign_id, creator_id)


@pytest.fixture()
def profiling(tmp_path):
    before = steps.enabled(), steps.trace_dir()
    steps.configure(enabled=True, trace_dir=tmp_path)
    yield tmp_path
    steps.configure(enabled=before[0], trace_dir=before[1])


def last_trace() -> dict:
    return json.loads(steps.trace_file().read_text().splitlines()[-1])


def test_every_node_is_a_step_in_order(profiling):
    with steps.trace("test.graph.start"):
        final, _ = start(FakeDeps(), [])
    assert final["run_state"] == "waiting_for_approval"
    record = last_trace()
    node_steps = [s["name"] for s in record["steps"]
                  if s["name"].startswith("graph.") and s["depth"] == 0
                  and s["name"] not in ("graph.build",)]
    assert node_steps == [f"graph.{n}" for n in BEFORE_APPROVAL]
    names = [s["name"] for s in record["steps"]]
    assert names[0] == "graph.build"
    # every node logged its ai_execution_logs row inside its own step
    by_id = {s["id"]: s for s in record["steps"]}
    logs = [s for s in record["steps"] if s["name"] == "graph.log_step"]
    assert len(logs) == len(BEFORE_APPROVAL)
    assert all(by_id[s["parent"]]["name"].startswith("graph.") for s in logs)


def test_explain_items_run_one_after_another(profiling):
    with steps.trace("test.graph.start"):
        start(SlowExplainDeps(), [])
    record = last_trace()
    s = {x["name"]: x for x in record["steps"]}
    node = s["graph.generate_explanation"]
    items = [s[f"graph.generate_explanation.item[{i}]"] for i in range(3)]
    assert all(item["parent"] == node["id"] for item in items)
    assert [item["attrs"]["rank"] for item in items] == [1, 2, 3]
    for item in items:
        assert item["wall_ms"] >= EXPLAIN_S * 1000 * 0.9
        assert item["cpu_ms"] < item["wall_ms"] / 5  # waiting, not computing
    # serial: each item starts after the previous one ended, and the node is their sum
    for earlier, later in zip(items, items[1:], strict=False):
        assert later["start_ms"] >= earlier["start_ms"] + earlier["wall_ms"] - 1
    assert node["wall_ms"] >= sum(item["wall_ms"] for item in items)


def test_resume_drafts_are_items_too(profiling):
    deps = FakeDeps()
    with steps.trace("test.graph.resume"):
        final = resume(deps, str(uuid4()), "approved", [A, C], [])
    assert final["run_state"] == "completed"
    names = [s["name"] for s in last_trace()["steps"]]
    assert "graph.generate_proposal_draft.item[0]" in names
    assert "graph.generate_proposal_draft.item[1]" in names
    assert "graph.generate_proposal_draft.item[2]" not in names


def test_unconfirmed_requirements_stop_after_validation(profiling):
    with steps.trace("test.graph.start"):
        start(FakeDeps(confirmed=False), [])
    names = [s["name"] for s in last_trace()["steps"] if s["depth"] == 0]
    assert names == ["graph.build", "graph.parse_campaign", "graph.validate_requirements"]


def test_profiling_does_not_change_the_graph_result(tmp_path):
    def run() -> dict:
        logged: list[str] = []
        final, _ = start(FakeDeps(), logged)
        return {"nodes": logged, "state": final["run_state"],
                "candidates": [c["creator_id"] for c in final["candidates"]],
                "explained": sorted(final["explanation_objects"]),
                "structured": final["structured_scores"]}

    steps.configure(enabled=False)
    off = run()
    steps.configure(enabled=True, trace_dir=tmp_path)
    try:
        on = run()
    finally:
        steps.configure(enabled=False)
    assert on == off and on["explained"] == sorted([A, B, C])
