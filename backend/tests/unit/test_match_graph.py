"""The campaign-match graph (Build Manual F12) with fake dependencies: the manual's node order,
the stop for unconfirmed requirements, the approval interrupt, resume from a rebuilt state
(approve, reject, a pick that was not offered), and that only the draft step writes."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

from app.ai.agents import graph, nodes

CAMPAIGN = str(uuid4())
A, B, C = str(uuid4()), str(uuid4()), str(uuid4())
FULL_ORDER = [fn.__name__ for fn in nodes.ORDER]


class FakeDeps:
    top_n = 3

    def __init__(self, confirmed=True):
        self.confirmed, self.drafts, self.explained = confirmed, [], []

    def campaign_brief(self, campaign_id):
        return "Launch a millet snack.", self.confirmed

    def ranking(self, campaign_id, top_n):
        rows = [SimpleNamespace(creator_id=cid, creator_name=f"Creator {i}", rank=i,
                                status="eligible" if i < 3 else "review")
                for i, cid in enumerate([A, B, C], start=1)]
        return rows, 7

    def shortlist(self, campaign_id, creator_ids):
        rows, _ = self.ranking(campaign_id, self.top_n)
        return [r for r in rows if r.creator_id in creator_ids]

    def match_detail(self, campaign_id, creator_id):
        rank = [A, B, C].index(creator_id)
        return SimpleNamespace(
            evidence=[SimpleNamespace(id=uuid4())], match_score_id=uuid4(),
            components={"versions": {"feature": "f1", "model": "scoring-v2"},
                        "brand": [{"name": "content_fit", "value": 0.5}], "creator": []},
            brand_side_score=0.9 - rank / 10, creator_side_score=0.7, reciprocal_score=0.8)

    def explain(self, campaign_id, creator_id):
        self.explained.append(creator_id)
        return {"summary": "A 80 % match.", "source": "ai"}

    def guideline_chunk_ids(self, campaign_id):
        return []

    def draft_proposal(self, campaign_id, creator_id):
        self.drafts.append(creator_id)
        return str(uuid4())


def start(deps, steps):
    state = {"request_id": str(uuid4()), "actor_user_id": str(uuid4()), "active_role": "BRAND",
             "campaign_id": CAMPAIGN, "approval_status": "pending", "errors": []}
    return graph.start(deps, state, lambda node, s, c: steps.append(node)), state["request_id"]


def resume(deps, run_id, decision, picked, steps):
    state = {"request_id": run_id, "actor_user_id": str(uuid4()), "active_role": "BRAND",
             "campaign_id": CAMPAIGN, "confirmed_requirements": True,
             "candidates": [{"creator_id": c} for c in (A, B, C)],
             "approval_status": decision, "selected_creator_ids": picked, "errors": []}
    return graph.resume(deps, state, lambda node, s, c: steps.append(node))


def test_runs_the_manual_nodes_in_order_and_stops_for_approval():
    deps, steps = FakeDeps(), []
    final, _ = start(deps, steps)
    assert steps == FULL_ORDER[:-1]  # every node up to human_approval; the draft waits
    assert final["run_state"] == "waiting_for_approval"
    assert [c["creator_id"] for c in final["candidates"]] == [A, B, C]
    assert final["eligible_creator_ids"] == [A, B] and final["excluded"] == 7
    assert final["structured_scores"][A] == 0.9 and final["reciprocal_scores"][B] == 0.8
    assert final["semantic_scores"][A] == 0.5 and final["feature_version"] == "f1"
    assert set(final["explanation_objects"]) == {A, B, C} and len(final["snapshot_ids"]) == 3
    assert deps.drafts == []  # nothing is written before the brand approves


def test_unconfirmed_requirements_end_before_search():
    deps, steps = FakeDeps(confirmed=False), []
    final, _ = start(deps, steps)
    assert steps == ["parse_campaign", "validate_requirements"]
    assert final["run_state"] == "needs_confirmation"
    assert "requirements_not_confirmed" in final["errors"] and deps.explained == []


def test_approve_resumes_from_a_rebuilt_state_and_drafts_only_the_picked():
    deps, steps = FakeDeps(), []
    final = resume(deps, str(uuid4()), "approved", [B, A], steps)
    assert steps == ["human_approval", "generate_proposal_draft"]
    assert final["run_state"] == "completed" and deps.drafts == [B, A]
    assert len(final["proposal_draft_id"]) == 2


def test_reject_ends_without_drafts():
    deps, steps = FakeDeps(), []
    final = resume(deps, str(uuid4()), "rejected", [], steps)
    assert steps == ["human_approval"] and final["run_state"] == "rejected"
    assert deps.drafts == []


def test_a_creator_that_was_not_offered_cannot_be_drafted():
    deps, steps = FakeDeps(), []
    final = resume(deps, str(uuid4()), "approved", [str(uuid4())], steps)
    assert final["run_state"] == "rejected" and deps.drafts == []
    assert "no_valid_selection" in final["errors"]


def test_e05_shortlist_is_the_candidate_set():
    deps, steps = FakeDeps(), []
    state = {"request_id": str(uuid4()), "actor_user_id": str(uuid4()), "active_role": "BRAND",
             "campaign_id": CAMPAIGN, "approval_status": "pending", "errors": [],
             "shortlist": [C, A]}
    final = graph.start(deps, state, lambda node, s, c: steps.append(node))
    assert final["run_state"] == "waiting_for_approval" and final["excluded"] == 0
    assert sorted(c["creator_id"] for c in final["candidates"]) == sorted([A, C])
    assert deps.drafts == []  # still paused at the interrupt


def test_a_skipped_draft_is_not_reported():
    deps, steps = FakeDeps(), []
    deps.draft_proposal = lambda campaign_id, creator_id: None if creator_id == A else "p-b"
    final = resume(deps, str(uuid4()), "approved", [A, B], steps)
    assert final["run_state"] == "completed" and final["proposal_draft_id"] == ["p-b"]
