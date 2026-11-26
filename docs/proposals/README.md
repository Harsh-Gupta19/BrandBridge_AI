# Proposals

Built flow by flow from the post-login screens v8, in four pull requests:

| PR | Screens | Status |
| --- | --- | --- |
| 1 | E04 Creator profile (brand view), E05 Invite the shortlist | this document |
| 2 | C01–C06 Apply, invitation, proposals list, negotiation, accept, agreement; E06 inbox | next |
| 3 | C07, C08, E07, E08 Delivery and results | later |
| 4 | F01–F05 Wall | later |

No table or migration: `proposals`, `proposal_versions` and `messages` exist since 0001 / 0007
(data dictionary v1.2).

## Flow 06 · E04 and E05 (PR 1)

**Shortlist.** E01 (the ranked list's checkboxes), E02 ("Add to shortlist") and E04 ("Shortlist")
share one shortlist per campaign, kept in the browser (`features/matching/useShortlist.ts`); nothing
is sent to the server until the invitations are. "Invite" on E01, E02, E04 and the shortlist card
opens E05 for the whole shortlist (`/dashboard/campaigns/{id}/invite?creators=…`). Creators left
out of the ranking cannot be shortlisted or invited.

**E05 Invite the shortlist.** One row per creator: rank and match, the campaign's deliverables,
"Their card" (the stored match's ask, priced from their rate-card bundles as E01 and E04 show it),
"You offer" (starts at their card) and a status badge (at card, below card, over your cap, sent,
already open). Below the table: the committed total against the budget, the "below their card"
nudge with "Offer their card rate", and the "over your cap" error, which blocks sending.

The message per creator starts as the AI-assisted draft (LangChain `proposal_draft_v1`,
`POST /ai/proposals/draft`, Gemini with the Groq fallback, every number checked) with Regenerate.
With AI off or a draft that is not usable, it is the plain template ("Template draft"). Send and
Save wait until the drafts are in. The brand's draft names no prices: the amount is in its own
column. An untouched draft gets a soft "Not edited yet" nudge.

**Send** writes, per creator, one `proposals` row (initiated_by BRAND, SUBMITTED, current_version
1, match_score_id, the campaign's deliverables, `ai_assisted`) and its `proposal_versions` v1.
**Save as draft** writes the same row as DRAFT (not visible to the creator); opening E05 again
resumes it ("Saved draft") and Send turns that row into SUBMITTED. Each creator is sent on its
own, so one failure keeps the others.

| Rule (mock "States to design") | Where |
| --- | --- |
| Only the campaign's own brand; anyone else 404 | `InvitationService._own_campaign` |
| Only a published campaign is sent (409); a READY one can save drafts | `InvitationService.send` |
| An offer above the brief's cap per creator is blocked (409); below the card is allowed | `send`, E05 |
| One open proposal per campaign and creator (409); shown as "Already has an open proposal" | `send`, `page` |
| `ai_assisted` only when the message started from this brand's AI draft on this campaign (the `ai_execution_logs` run, status OK); it stays true when a saved draft is resumed | `_ai_drafted` |
| An amount is needed to send, not to save | `send`, E05 |

Not built (no column in the data dictionary): the mock's "Invitation valid for 5 days" (there is
no `expires_at` on `proposals`). The message box allows 2,000 characters (the mock shows 1,000)
because the AI draft can be that long.

### API

| Route | Who | What |
| --- | --- | --- |
| `GET /api/v1/campaigns/{id}/invitations/new?creator_id=…` | the campaign's brand | E05's data: each creator's rank, match, card total, template message, open proposal or saved draft |
| `POST /api/v1/campaigns/{id}/invitations` | the campaign's brand | One invitation (`status` SUBMITTED) or a saved draft (`status` DRAFT); `ai_draft_run_id` from the AI draft |
| `POST /api/v1/ai/proposals/draft` | either side of a stored match | The AI-assisted message (LangChain PR) |

Both E05 routes read stored matches, so they follow `MATCHING_V2_ENABLED` like E01–E04 (404 when
off). The AI draft also needs `AI_CHAINS_ENABLED` / `VITE_AI_CHAINS_ENABLED`.

### Code

- Backend: `app/services/invitation.py`, `app/repositories/proposal_repo.py`,
  `app/schemas/proposal.py`, `app/api/v1/endpoints/proposals.py` (`GET /proposals` stays a
  placeholder until PR 2).
- Frontend: `pages/dashboard/matching/InvitePage.tsx`, `features/matching/useShortlist.ts`,
  `features/matching/ShortlistActions.tsx` (E02 / E04 buttons), `services/Proposals/*`,
  `aiService.proposalDraft`.
- Tests: `backend/tests/unit/test_invitations.py`, `frontend/tests/invitePage.test.tsx`,
  `frontend/tests/matching.test.tsx` (the shortlist and Invite links).

### How to test

1. Backend `.env`: `MATCHING_V2_ENABLED=true`, `AI_CHAINS_ENABLED=true` and the `LLM_*` keys.
   Frontend: `VITE_MATCHING_V2_ENABLED=true`, `VITE_AI_CHAINS_ENABLED=true`.
2. Sign in as a brand with a confirmed campaign that has stored matches. Open the campaign's ranked
   list (E01), tick two creators, press "Invite selected (2)".
3. E05: both rows at their card ("At card"), the messages arrive as "AI-assisted draft" (a few
   seconds; Send waits). Lower one offer: the "below their card" nudge; "Offer their card rate"
   restores it. Raise one above the cap (if the brief has one): Send is blocked.
4. While the campaign is READY: "Publish the campaign to send"; Save as draft → "Saved 2 drafts".
5. Publish the campaign (D09), open E05 again: the saved drafts come back; Send → "Invitations
   sent". In the database: two `proposals` rows (BRAND, SUBMITTED, v1, `ai_assisted` true, with a
   `match_score_id`) and one `proposal_versions` row each.
6. E04 and E02 of a creator: Shortlist / Add to shortlist toggles; Invite opens E05 with them.
   An invited creator shows "Already has an open proposal".
