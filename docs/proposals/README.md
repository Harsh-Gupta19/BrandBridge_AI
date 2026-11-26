# Proposals

Built flow by flow from the post-login screens v8, in four pull requests:

| PR | Screens | Status |
| --- | --- | --- |
| 1 | E04 Creator profile (brand view), E05 Invite the shortlist | below |
| 2 | C01–C06 Apply, invitation, proposals list, negotiation, accept, agreement; E06 inbox | below |
| 3 | C07, C08, E07, E08 Delivery and results | below |
| 4 | F01–F05 Wall | next |

No table or migration: `proposals`, `proposal_versions`, `messages`, `collaborations` and
`agreements`, `collaboration_outcomes` exist since 0001 / 0007 / 0008 (data dictionary v1.2).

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

## Flow 07 · Proposals and the deal: C01–C06, E06 (PR 2)

The screens and services come from `review/2-backend-features` / `review/3-frontend-screens`,
adapted to main (matching v3.1's stored matches, main's routes and paths) and to PR 1.

| Screen | Route | What it does |
| --- | --- | --- |
| C01 Apply (creator) | `/dashboard/opportunities/{campaign}/apply`, from B12 "Apply" | The brief's ask priced at my card, the checks (floor, dates, slots, exclusivity), the message, Save draft / Send proposal |
| C02 An invitation arrives | `/dashboard/proposals/{id}` | The offer next to my card for the bundle, the brand's message ("AI-assisted draft" when it was), why they picked me (stored evidence rows) |
| C03 / E06 Proposals | `/dashboard/proposals` (`?campaign=` for one campaign) | One list, both directions; tabs by whose move it is; E06 adds the campaign filter, the decision panel, budget and acceptance rate |
| C04 Negotiation thread | `/dashboard/proposals/{id}` | Every offer is a version; counter, ask a question, withdraw; only the other side can accept |
| C05 Accept | dialog on C04 | One transaction: proposal ACCEPTED, collaboration created, agreement v1 drafted |
| C06 Agreement | `/dashboard/collaborations/{id}` | Clauses with their source (proposal version, brand guidelines, profiles, platform template, flagged amber); both approve; Request a change → next version |

**LangChain (only where the mock shows AI)**

- **C01 "AI-drafted message" + Redraft**: `POST /ai/proposals/draft` (creator side of
  `proposal_draft_v1`, with the creator's priced deliverables). Labelled "AI-assisted draft";
  Send / Save wait for it; the server sets `ai_assisted` only for this creator's own OK run on
  this campaign (the same check as E05), and the brand sees the "AI-assisted draft" label on C02.
- **C06 "the agreement, drafted by AI"**: the code writes the numbered template clauses from
  stored facts; the chain `agreement_draft_v1` (`app/ai/chains/agreement_draft.py`) rewrites each
  clause in plain language. Kept only if the clause count matches, every number is in the clauses
  or guidelines and both names stay; otherwise the template ("draft failed → manual template").
  Where each clause came from is decided by its number in code, never by the model. Logged in
  `ai_execution_logs` as `PROPOSAL_DRAFT` / `agreement_draft_v1` (no new data-dictionary value).
  With `AI_CHAINS_ENABLED` off the template is used and logged as `unconfigured`.
- C02 "why they picked you", C03, C04, C05, E06: no AI (stored data and plain code).

**Rules**: a DRAFT is visible only to the side that wrote it (and is continued, not duplicated);
one open proposal per campaign and creator; whoever made the current offer waits and the other
side answers; only a published campaign takes proposals; accept is all or nothing.

### API

| Route | Who |
| --- | --- |
| `GET /creators/me/opportunities/{campaign_id}/apply` | creator (C01 data) |
| `POST /campaigns/{campaign_id}/proposals` | creator (`status` SUBMITTED / DRAFT, `ai_draft_run_id`) |
| `GET /proposals?box=&status=`, `GET /proposals/{id}` | either side |
| `POST /proposals/{id}/counter`, `/accept`, `/reject`, `/withdraw`, `/messages` | either side, by the state machine |
| `GET /collaborations/{id}`, `POST /collaborations/{id}/messages`, `/agreement/draft`, `/agreement/approve` | either party |

### How to test (two browsers, brand and creator)

Backend `.env`: `MATCHING_V2_ENABLED=true`, `AI_CHAINS_ENABLED=true`, the `LLM_*` keys. Frontend:
`VITE_MATCHING_V2_ENABLED=true`, `VITE_AI_CHAINS_ENABLED=true`. A published campaign with stored
matches (Taj Hotels on the local copy; brand `aman.thakur@example.com`, creators
`kabita@example.com`, `cookingshookingin@example.com`, password from the local setup).

1. Brand: E05 invite Kabita (PR 1) → Send → lands on **E06** with the row "Waiting on them".
2. Kabita: **Proposals (C03)** shows the invitation; open it (**C02**): the offer, "Your card for
   this bundle", the brand's message with "AI-assisted draft", "Why they picked you".
3. Kabita: **Counter** → new amount and a sentence → Send the counter-offer (**C04**): v1 and v2
   in the offer history; "You can't accept your own offer".
4. Brand: E06 now says "Decide on Kabita"; open it → **Accept** → the **C05** dialog lists what
   is agreed → "Accept and create collaboration" → **C06**.
5. C06: "AI draft, checked", each clause with its source chip, clauses 5–6 amber (platform
   template). Brand → Approve agreement; Kabita → Approve agreement → "Approved by both".
   "Request a change" seeds the thread; "Re-draft as v2" makes v2 with approvals reset.
6. CookingShooking: B12 (`/dashboard/matches/{campaign}/{creator}`) → **Apply** → **C01**: the
   message arrives as "AI-assisted draft" (Redraft writes another); Save draft → reload → "Saved
   draft"; Send proposal → C03. The brand sees it in E06 as "They applied".
7. Database: `proposals` (BRAND and CREATOR rows, versions, `ai_assisted`), one
   `collaborations` row per accept, `agreements` v1 (`generated_by` AI_DRAFT or TEMPLATE),
   `ai_execution_logs` rows `PROPOSAL_DRAFT` with prompt `proposal_draft_v1` / `agreement_draft_v1`.

## Flow 08 · Delivery and results: C07, C08, E07, E08 (PR 3)

No AI on these screens (the mock shows none). Everything is copied from `review/2-backend-features`
/ `review/3-frontend-screens`: the board, status moves, payment, rating and results methods of
`CollaborationService`, `SocialRepository.accounts_for` / `content_between`, and the pages
`CollaborationsPage`, `DeliveredView`, `CampaignResultsPage` and the workspace part of
`CollaborationDetailPage` (PR 2 had only its agreement part).

| Screen | Route | What |
| --- | --- | --- |
| C07 Active workspace | `/dashboard/collaborations/{id}` once both approved the agreement | Deliverables with due dates and stages, the thread (continued from the proposal), terms at a glance, the next move for my side |
| C08 Delivered and measured | same route once COMPLETED | Posts in the window (start to a week after the end), views against the creator's median before, payment, a private rating (the other side only sees that I rated) |
| E07 Collaborations board | `/dashboard/collaborations` (`?campaign_id=` for one campaign) | One column per stage, approve from the card, dates that matter, spend |
| E08 Campaign results | `/dashboard/campaigns/{id}/results` (owning brand only) | Creator by creator: rank, match, paid, expected vs actual views per post, cost per 1k, my rating; spend vs plan |

**Moves** (one column at a time, by the side that owns it): ACTIVE → IN_PRODUCTION → IN_REVIEW
(creator), IN_REVIEW → COMPLETED (brand, "Approve and mark live"); either side can cancel an open
one. Only the brand records the payment (`paid_at`). Rating is allowed once COMPLETED and is
stored in `collaboration_outcomes` (`brand_rating` / `creator_rating`, notes in `outcome_metrics`).

**Numbers are only what the platforms shared**: views are summed from `creator_content_items`
published in the window; with none, C08 and E08 say "no posts read in the window yet" and show no
number. Rank and match come from the stored match (`match_scores`) through the proposal context.

### API

| Route | Who | What |
| --- | --- | --- |
| `GET /api/v1/collaborations` | either side | E07 board: cards by status |
| `PATCH /api/v1/collaborations/{id}` | the side that owns the move; payment brand only | `{"status": …}` or `{"paid": true}` |
| `POST /api/v1/collaborations/{id}/rating` | either side, once COMPLETED | `{"rating": 1-5, "note", "again": YES/MAYBE/NO}` |
| `GET /api/v1/campaigns/{id}/results` | the owning brand | E08 |

### How to test (brand and creator)

1. Get an approved agreement first (Flow 07 steps 1–5): brand `aman.thakur@example.com`,
   creator `kabita@example.com`, password `Test@12345`.
2. As Kabita: **Collaborations** in the menu → the card → C07 workspace: deliverables with due
   dates, "Start production", then "Send the draft for review". Write a message in the thread.
3. As the brand: **Collaborations** (E07) → the card is under "Your review" → open it →
   "Approve and mark live" → "Record the payment". C08 shows "Everything delivered", the posts in
   the window (or "no posts read in the window yet"), expected vs actual, Payment "Paid".
4. Rate it (stars, optional note, "Work with them again?") → "Thanks. You rated this 5 of 5."
5. As Kabita: C08 → rate the brand → "Taj Hotels has rated too." (never the score itself).
6. As the brand: **Campaign results** (from C08 or E07) → `/dashboard/campaigns/{id}/results`:
   Kabita's row with rank, match, ₹ paid, forecast vs actual, your stars; spend vs plan.
7. Database: `collaborations.status` = COMPLETED with `paid_at`; one `collaboration_outcomes` row
   with both ratings.
