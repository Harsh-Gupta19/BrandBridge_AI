# LangGraph campaign-match flow

Status: built (Build Manual F12), behind `AI_WORKFLOW_ENABLED` / `VITE_AI_WORKFLOW_ENABLED`.

It runs behind **E05 Invite the shortlist**, with no screen of its own (the v8 mock has none).
The brand's shortlist (E01 ticks, E02 / E04 Shortlist) and its Invite are the human decision:

1. E05 opens and starts a run on the shortlist (`creator_ids`). The graph reads the confirmed
   brief and the stored matches of those creators, explains them, and **stops at the
   human-approval interrupt** (`waiting_for_approval`).
2. The brand's Invite is the approval: E05 resumes the run with the same creators. The
   `generate_proposal_draft` node writes each AI draft (LangChain `proposal_draft_v1`, numbers
   checked) and saves it through PR 1's `InvitationService` as a `DRAFT` invitation
   (`ai_assisted` when the AI wrote it), exactly what E05's Save as draft writes.
3. E05 reloads and shows the drafts in its message editor with the usual "AI-assisted draft"
   badge. Nothing is submitted or sent: Send stays the brand's click.

With `VITE_AI_WORKFLOW_ENABLED` off, E05 asks the chain once per creator instead (PR 1); if a run
fails or stops early (`needs_confirmation`), E05 falls back to that. Without `creator_ids` the
route still runs on the campaign's top N stored matches.

```text
START
  -> parse_campaign
  -> validate_requirements ---- not confirmed on D08 ----> END (needs_confirmation)
  -> search_creators              (E05's shortlist, or the top N stored match_scores)
  -> load_cached_metrics          (match_evidence, stored snapshots; no social API call)
  -> calculate_ml_match           (Sb, read from the stored row)
  -> calculate_semantic_similarity (read from the stored components)
  -> combine_reciprocal           (Sc, Sr, rank: read, never recomputed)
  -> generate_explanation         (PR 1 "Why this match?" for the top N)
  -> retrieve_brand_guidelines    (RAG, only when on and the brand has documents)
  -> human_approval  ---- rejected ----> END (rejected)
  -> [interrupt_before] generate_proposal_draft (AI draft, saved as E05's DRAFT invitation)
  -> END (completed)
```

Code: `backend/app/ai/agents/` (`state.py`, `nodes.py`, `graph.py`) and
`backend/app/services/campaign_match_workflow.py`; routes in
`backend/app/api/v1/endpoints/ai_workflow.py`; the drafts are saved with
`backend/app/services/invitation.py`; screen `frontend/src/pages/dashboard/matching/InvitePage.tsx`
(`workflowService.ts`).

## Where a run lives (no new table)

| What | Where (Data Dictionary v1.2) |
| --- | --- |
| Each step of a run | `ai_execution_logs` (#31): `workflow_type = MATCH_GRAPH`, `state_version = campaign_match_graph_v1`, `subject_id` = campaign, `details` = run id, node, state, candidate / picked / proposal ids. No text |
| Candidates, scores, evidence | `match_scores`, `match_evidence` (#21, #22), read only |
| Explanations | Generated on demand (F9 cache, PR 1); each is its own `EXPLAIN` log row |
| Approved drafts | `proposals` (#24): `DRAFT`, `initiated_by = BRAND`, `match_score_id`, `ai_assisted`, `message`, `deliverables`, `commercial_offer`; `proposal_versions` (#25) version 1, `created_by_role = BRAND` |

The checkpointer is LangGraph's in-memory saver and lives inside one request. Approve / reject
rebuild the state from the rows above, write it with `update_state` and continue past the
interrupt, so a backend restart or another backend loses nothing. A run's state comes from the
states its rows carry (rows of one request share `created_at`).

## Routes (brand only; 404 when a flag is off or the run is someone else's)

| Route | What |
| --- | --- |
| `POST /api/v1/ai/campaign-match` `{campaign_id, creator_ids}` | Start (E05: `creator_ids` = the shortlist); returns `run_id`, `state` and the candidates with explanations |
| `GET /api/v1/ai/campaign-match/{run_id}` | Where the run stands |
| `POST /api/v1/ai/campaign-match/{run_id}/approve` `{creator_ids}` | Draft proposals for the picked creators (only creators the run offered); 409 if the run is not waiting |
| `POST /api/v1/ai/campaign-match/{run_id}/reject` | End without proposals |

States: `running`, `needs_confirmation`, `waiting_for_approval`, `approved`, `rejected`,
`completed`, `failed`.

## Settings

`AI_WORKFLOW_ENABLED` (also needs `AI_CHAINS_ENABLED`, `MATCHING_V2_ENABLED`), `AI_WORKFLOW_TOP_N`
(default 5), frontend `VITE_AI_WORKFLOW_ENABLED`. The model calls inside the flow use the PR 1
chains, so the Gemini → Groq fallback and the templates apply.

## Matching regeneration

`proposals.match_score_id` has no ON DELETE rule. `MatchRepository.replace_scores` clears the link
of any proposal that points at a match row it replaces, so regenerating a campaign keeps its drafts
(the effect of ON DELETE SET NULL, without a migration).

## Tests

- `tests/unit/test_match_graph.py`: node order, the needs_confirmation stop, the interrupt, resume
  (approve, reject, a pick that was not offered).
- `tests/unit/test_match_graph_api.py`: flags, brand-only, validation, 404 / 409.
- `tests/integration/test_match_graph_pg.py` (`TEST_DATABASE_URL`): log rows, DRAFT proposals with
  version 1, second approve refused, another brand 404, regeneration keeps drafts.
- `frontend/tests/invitePage.test.tsx`: E05 with the flow on (start, approve, reload the saved AI
  drafts, no chain call) and the fallback to the chain when a run fails.

## How to see it work (E05)

1. Backend `AI_WORKFLOW_ENABLED=true` (with `AI_CHAINS_ENABLED`, `MATCHING_V2_ENABLED`), frontend
   `VITE_AI_WORKFLOW_ENABLED=true`.
2. As a brand, tick two creators on E01 and press Invite. E05 shows "Drafting…", then both
   messages as "AI-assisted draft" (the same screen as without the flow).
3. In `ai_execution_logs`, `workflow_type = 'MATCH_GRAPH'`, newest first: one row per node with
   `details.run_id`, `node`, `state`. The first request ends at `human_approval` with
   `state = waiting_for_approval` (the interrupt); the second (the approval) has `human_approval`
   with `selected` and `generate_proposal_draft` with `state = completed` and `proposals`.
   The drafts themselves are `PROPOSAL_DRAFT` rows, and `proposals` has one `DRAFT`, `BRAND`,
   `ai_assisted` row per creator until the brand presses Send.
