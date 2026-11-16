"""The LangGraph match workflow with fake tools: runs to the interrupt, resumes on approval,
ends on rejection, fails on an unconfirmed brief. Needs langgraph (ML container, or any host
where LangChain imports); skipped otherwise."""

from __future__ import annotations

import pytest

# langgraph's graph builder pulls in a compiled dependency that some hosts block; the test
# then runs in the ML container instead of being skipped silently as "no langgraph".
try:
    from langgraph.graph import StateGraph  # noqa: F401
except ImportError as exc:  # pragma: no cover - environment dependent
    pytest.skip(f"langgraph not loadable here: {exc}", allow_module_level=True)

from app.ai.agents.match_graph import (  # noqa: E402
    Tools,
    build_graph,
    resume_with_decision,
    run_until_approval,
    template_proposal,
)


def tools(*, confirmed=True, status="PUBLISHED") -> Tools:
    return Tools(
        load_campaign=lambda cid: {
            "id": cid,
            "title": "Diwali box",
            "status": status,
            "confirmed": confirmed,
            "brand_id": "b1",
            "content_types": ["INSTAGRAM_REEL"],
            "max_rate_inr": 18000,
        },  # fmt: skip
        discover=lambda cid, k: {
            "items": [
                {"creator_id": "p1", "display_name": "Priya", "rank": 1, "reciprocal": 0.78},
                {"creator_id": "m1", "display_name": "Meera", "rank": 2, "reciprocal": 0.71},
            ][:k],
            "pipeline": {"feature_version": "feat-v1", "model_version": "rules-v1"},
        },
        explain=lambda cid, creator: f"{creator} fits because of content similarity.",
        retrieve_guidelines=lambda brand, q: [
            {"filename": "g.pdf", "page": 2, "text": "Always use #ad."}
        ],
        draft_proposal=template_proposal,
        top_k=5,
    )


def test_runs_to_the_interrupt_then_drafts_only_the_approved() -> None:
    graph = build_graph(tools())
    state = run_until_approval(graph, {"campaign_id": "c1", "errors": []}, "run-1")
    assert state["status"] == "AWAITING_APPROVAL"
    assert [i["creator_id"] for i in state["shortlist"]] == ["p1", "m1"]
    assert state["explanations"]["p1"].startswith("p1 fits")
    assert state["guidelines"][0]["page"] == 2 and state.get("drafts") in (None, {})
    assert state["feature_version"] == "feat-v1"

    done = resume_with_decision(graph, "run-1", {"approved": True, "selected_creator_ids": ["p1"]})
    assert done["status"] == "DRAFTED" and set(done["drafts"]) == {"p1"}
    draft = done["drafts"]["p1"]
    assert "Priya" in draft and "Diwali box" in draft and "₹18,000" in draft and "#ad" in draft


def test_rejection_ends_without_drafts() -> None:
    graph = build_graph(tools())
    run_until_approval(graph, {"campaign_id": "c1", "errors": []}, "run-2")
    done = resume_with_decision(graph, "run-2", {"approved": False})
    assert done["status"] == "REJECTED" and done["drafts"] == {}


def test_unconfirmed_brief_fails_before_discovery() -> None:
    graph = build_graph(tools(confirmed=False))
    state = run_until_approval(graph, {"campaign_id": "c1", "errors": []}, "run-3")
    assert state["status"] == "FAILED" and "confirmed" in state["errors"][0]
    assert "shortlist" not in state


def test_template_proposal_without_guidelines_or_cap() -> None:
    text = template_proposal({"title": "Launch"}, {"display_name": "Rohan"}, [])
    assert text.startswith("Hi Rohan") and "Launch" in text and "₹" not in text
