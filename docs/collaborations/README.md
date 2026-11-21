# Delivery and results (C07, C08, E07, E08)

Implementation guide for flow 08 of the v8 post-login screens: the live collaboration, the
delivered-and-measured view, the collaborations board and the campaign results.

| | |
|---|---|
| **Status** | Frontend and backend built · reviewed against the v8 mockup on 20 November 2026 |
| **Branch** | `feature/discovery-scoring` |
| **Screens** | C07, C08, E07, E08 (pages 56–59 of *BrandBridge_PostLogin_Screens_v8.pdf*) |
| **Used by** | Both roles. C07 and C08 are the same page for the brand and the creator; E07 is the same route for both; E08 is brand only |
| **Builds on** | Proposals and the agreement (flow 07: C01–C06, E06), discovery scores (flow 06) |
| **Last updated** | 20 November 2026 |

> **This is a living document.** It describes what the code does today. Anything on the mockup
> that is not built is listed in [§9 Known gaps](#9-known-gaps-and-decisions-to-confirm).

---

## Contents

1. [What was built, in short](#1-what-was-built-in-short)
2. [Architecture](#2-architecture)
3. [Screens, routes and the calls they make](#3-screens-routes-and-the-calls-they-make)
4. [Navigation map](#4-navigation-map)
5. [The collaboration lifecycle and who can do what](#5-the-collaboration-lifecycle-and-who-can-do-what)
6. [Business rules](#6-business-rules)
7. [States handled](#7-states-handled)
8. [Running and testing it locally](#8-running-and-testing-it-locally)
9. [Known gaps and decisions to confirm](#9-known-gaps-and-decisions-to-confirm)
- [A. File inventory](#a-file-inventory)
- [B. Revision history](#b-revision-history)

### Words used in this guide

| Term | Meaning |
|---|---|
| **Collaboration** | A `collaborations` row. It exists only because a proposal was accepted. One brand, one creator, one campaign, one agreed fee. |
| **Agreement** | The latest `agreements` row of a collaboration. `DRAFT` until both sides approve, then `APPROVED`. Screen C06 (flow 07) shows it; it lives in the same page file as C07. |
| **Workspace** | C07: what the collaboration page shows once both sides have approved the agreement and the work is not finished. |
| **Delivered view** | C08: what the same page shows once the status is `COMPLETED`. |
| **Window** | The dates a collaboration's posts are counted in: its start date to seven days after its end date. |
| **Median before** | The creator's median views per post from their latest account snapshot. It is the "expected" or "forecast" number everywhere in this flow. |
| **Outcome** | The numbers and my own rating for a completed collaboration (`OutcomeOut`). |
| **Board column** | One of the four stages on E07. It is worked out in the browser from the status and the agreement (see §5). |

---

## 1. What was built, in short

- **C07 Active workspace.** Deliverables with their stage, the one move open to me now, the
  thread (it continues from the proposal), the terms at a glance, the "affects your other work"
  note for an exclusive deal, and "if something goes wrong" (change a deadline, raise an issue,
  cancel). The brand sees the same page with Approve and Request changes.
- **C08 Delivered and measured.** Posts and views in the window against the creator's own median,
  cost per 1,000 views, a private rating each side gives the other, expected against actual, and
  the payment with "Record the payment" for the brand.
- **E07 Collaborations board.** Four columns (Agreement pending, In production, Your review,
  Live), the dates that matter and the spend against the campaign budget. The campaign is chosen
  with `?campaign_id=` in the URL. A creator sees the same board for the brands they work with.
- **E08 Campaign results.** Totals, a creator-by-creator table with rank, match, fee, forecast,
  actual, cost and my rating, the "did rank predict performance" check, spend against plan and
  the creators still to rate. "Run it again" starts a new campaign with the same brief.
- **Nothing is invented.** Where the platform or the data model has no number (link clicks, Story
  taps, per-deliverable dates) the screen says so or leaves the element out; see §9.

---

## 2. Architecture

```
Browser (React)                                   API (FastAPI)                      Database
---------------                                   -------------                      --------
CollaborationsPage  ── GET /collaborations ─────► CollaborationService.board ──────► collaborations
                    ── GET /campaigns?brand=me ─► (campaign list, brand only)        agreements
CollaborationDetailPage                                                              proposals
  ├─ AgreementView (C06)                                                             messages
  ├─ Workspace (C07) ── GET/PATCH /collaborations/{id} ─► .get / .update             collaboration_outcomes
  │                  ── POST …/messages ────────────────► .add_message               creator_content_items
  └─ DeliveredView (C08) ── POST …/rating ──────────────► .rate                      social_metric_snapshots
CampaignResultsPage ── GET /campaigns/{id}/results ─────► .results                   match_scores
```

- **Layers** follow the repository rules. Routes in
  `backend/app/api/v1/endpoints/collaborations.py` call one method of
  `backend/app/services/collaboration.py`; the service owns the rules and the commit;
  `collaboration_repo.py`, `proposal_repo.py` and `social_repo.py` hold the SQL. Schemas are in
  `backend/app/schemas/proposal.py`.
- **One page, three views.** `/dashboard/collaborations/{id}` shows the agreement (C06) until
  both sides have approved it, then the workspace (C07), then the delivered view (C08) once the
  status is `COMPLETED`. "View agreement" switches back to the agreement without changing the URL.
- **The frontend calls** go through `proposalService` in
  `frontend/src/services/Proposals/proposalService.ts` with `useApi`. Types mirror the Pydantic
  schemas in `frontend/src/services/Proposals/types.ts`.
- **Deterministic.** No LLM call is made by these four screens. Every number is read from the
  database or computed from it (ratio, cost per 1,000 views, percentages).

---

## 3. Screens, routes and the calls they make

| Screen | Route | Page file | Calls |
|---|---|---|---|
| **C07** Active workspace | `/dashboard/collaborations/{id}` | `pages/dashboard/collaborations/CollaborationDetailPage.tsx` (`Workspace`) | `GET /collaborations/{id}` on load · `PATCH /collaborations/{id}` `{status}` to move a stage or cancel, `{paid: true}` to record the payment · `POST /collaborations/{id}/messages` to send in the thread |
| **C08** Delivered and measured | same route, status `COMPLETED` | `pages/dashboard/collaborations/DeliveredView.tsx` | data from the same `GET` (`outcome`) · `POST /collaborations/{id}/rating` `{rating, note, again}` · `PATCH … {paid: true}` (brand) · `GET /campaigns/{campaign_id}/results` (brand only, for the campaign's average cost) |
| **E07** Collaborations board | `/dashboard/collaborations` and `/dashboard/collaborations?campaign_id={id}` | `pages/dashboard/collaborations/CollaborationsPage.tsx` | `GET /collaborations` · `GET /campaigns?brand=me` (brand only: titles, end date, budget) · `PATCH /collaborations/{id}` `{status: "COMPLETED"}` for Approve on a card · `POST /collaborations/{id}/messages` for "Remind to sign" |
| **E08** Campaign results | `/dashboard/campaigns/{id}/results` | `pages/dashboard/campaigns/results/CampaignResultsPage.tsx` | `GET /campaigns/{id}/results` · `GET /campaigns/{id}` when "Run it again" is pressed |

The agreement view (C06) on the same page uses `POST /collaborations/{id}/agreement/draft` and
`POST /collaborations/{id}/agreement/approve`; it belongs to flow 07.

### What the API returns

- `GET /collaborations` → `{columns: {ACTIVE, IN_PRODUCTION, IN_REVIEW, COMPLETED, CANCELLED}, total}`.
  Each card (`CollaborationSummaryOut`) has the campaign, both parties, `status`, `my_side`,
  `agreed_amount`, the dates, `paid_at`, `agreement_status`, and since 20 November 2026 also
  `agreement_version`, `brand_approved_at`, `creator_approved_at`, `deliverables`, and for
  completed ones `views`, `views_per_post`, `median_views`.
  A user who has both a brand and a creator profile gets both sets; the page keeps the ones for
  the active role.
- `GET /collaborations/{id}` → the card plus `proposal_id`, `context` (fee terms, exclusivity,
  constraints, the stored match), `outcome` (completed only), `messages`, `agreement` and
  `permissions` (`next_status`, `can_cancel`, `can_mark_paid`, `can_draft_agreement`,
  `can_approve_agreement`, `can_message`).
- `GET /campaigns/{id}/results` → totals (`committed`, `paid_total`, `completed`, `total`,
  `views`, `cost_per_1k`, `budget_max`, `ends_on`) and one row per collaboration that is not
  cancelled (`rank`, `match`, `amount`, `posts`, `views`, `views_per_post`, `median_views`,
  `cost_per_1k`, `my_rating`). Only the brand that owns the campaign may call it (403 otherwise).

---

## 4. Navigation map

### Into these screens

| From | Element | To |
|---|---|---|
| Top menu (both roles) | Collaborations | E07 board, all campaigns |
| Command palette | Collaborations | E07 board |
| Creator home | a collaboration row | C07 / C08 |
| Notifications | a collaboration notification | C07 / C08 |
| Proposal detail (C05 / E06), once accepted | "Open the collaboration" | C06 → C07 |

### E07 Collaborations board

| Element | To |
|---|---|
| Breadcrumb "Collaborations" (only when a campaign is chosen) | the board for all campaigns |
| Campaign select (brand) | the same board with `?campaign_id=` set or removed |
| Export | downloads `collaborations.csv` (no navigation) |
| Results (brand, campaign chosen) | E08 `/dashboard/campaigns/{id}/results` |
| Open campaign (brand, campaign chosen) | campaign detail `/dashboard/campaigns/{id}` |
| A card's name, date and fee | C06 / C07 / C08 `/dashboard/collaborations/{id}` |
| "Review the agreement" / "Draft the agreement" on a card | the same collaboration (it opens on the agreement) |
| "Remind to sign" on a card | stays; posts a reminder in that collaboration's thread |
| Approve on a card (brand, Your review) | stays; marks the collaboration completed and reloads the board |
| Changes on a card (brand, Your review) | the collaboration, where "Request changes" starts the message |
| "To pay · name" in Spend | that collaboration (C08) |
| Empty board: Open proposals | `/dashboard/proposals` |
| Empty board: Open campaigns (brand) / Find opportunities (creator) | `/dashboard/campaigns` / `/dashboard/creator-portal/opportunities` |

### C07 Active workspace

| Element | To |
|---|---|
| Breadcrumb "Collaborations" | E07 board |
| The accepted proposal | proposal detail `/dashboard/proposals/{proposal_id}` |
| View agreement, "Agreement →" in Terms | the agreement view on the same URL; "Back to the workspace" returns |
| Start production / Send the draft for review (creator) | stays; the status moves one stage |
| Approve and mark live (brand) | stays; the page becomes C08 |
| Request changes (brand), Change a deadline, Raise an issue | stays; the thread's message box is filled with the opening words and focused |
| Cancel the collaboration | a confirm dialog, then stays with the status Cancelled |
| Record the payment (brand) | stays; the payment line shows the date |

### C08 Delivered and measured

| Element | To |
|---|---|
| Breadcrumb "Collaborations" | E07 board |
| Breadcrumb campaign title | E07 board for that campaign |
| Campaign results (brand) | E08 |
| Find your next campaign (creator) | B11 Opportunities |
| View agreement | the agreement view on the same URL |
| Submit rating / Change my rating | stays |
| Record the payment (brand) | stays; the badge turns to Paid |
| Raise an issue (creator, while unpaid) | stays; starts a "Payment:" message in the thread |

### E08 Campaign results

| Element | To |
|---|---|
| Breadcrumb "Campaigns" | D06 `/dashboard/campaigns` |
| Breadcrumb campaign title | campaign detail `/dashboard/campaigns/{id}` |
| Export report | downloads `results-{id}.csv` |
| Collaborations board | E07 for this campaign |
| Run it again | D07 `/dashboard/campaigns/new` with the brief filled in |
| A table row | that collaboration (C07 or C08) |
| A creator under "Rate your creators", and the button | that creator's completed collaboration (C08), where the rating form is |

---

## 5. The collaboration lifecycle and who can do what

```
proposal ACCEPTED
      │  (a collaboration is created: ACTIVE, no agreement)
      ▼
   ACTIVE ──creator──► IN_PRODUCTION ──creator──► IN_REVIEW ──brand──► COMPLETED
      │                      │                        │
      └──────────────────────┴────────either──────────┴──► CANCELLED
```

| Status | Board column (E07) | What the page shows |
|---|---|---|
| `ACTIVE`, agreement missing or not approved by both | Agreement pending | C06 agreement |
| `ACTIVE`, agreement approved by both | In production | C07 |
| `IN_PRODUCTION` (agreement approved) | In production | C07 |
| `IN_PRODUCTION` or `ACTIVE` with the agreement re-drafted and not yet approved | Agreement pending | C06 |
| `IN_REVIEW` | Your review (brand) / Brand review (creator) | C07 |
| `COMPLETED` | Live | C08 |
| `CANCELLED` | not on the board (counted in a line under it) | C07, read only |

| Action | Brand | Creator | Rule in the service |
|---|---|---|---|
| Draft or re-draft the agreement | yes | yes | not once completed or cancelled |
| Approve the agreement | own side | own side | both approvals make it `APPROVED` |
| `ACTIVE` → `IN_PRODUCTION` | no | yes | `TRANSITIONS` |
| `IN_PRODUCTION` → `IN_REVIEW` | no | yes | `TRANSITIONS` |
| `IN_REVIEW` → `COMPLETED` | yes | no | `TRANSITIONS` |
| Cancel | yes | yes | any status that is not completed or cancelled |
| Record the payment (`paid_at`) | yes | no (403) | any time; the system pays nothing itself |
| Send a message | yes | yes | always, also after completion |
| Rate | own rating | own rating | only when `COMPLETED`; rating again replaces it |
| Read campaign results | owning brand | no (403) | |

A move the server refuses comes back as 409 with a plain sentence, shown in a red alert on the
page. Someone who is not a party gets 403 and sees the error screen.

---

## 6. Business rules

- **A collaboration needs an accepted proposal.** There is no "new collaboration" button.
- **Both approvals are required** before the workspace opens. The page enforces this by showing
  the agreement until both are recorded. (The API itself does not block a status move before
  approval; see §9.)
- **Stages are for the whole collaboration.** The data model has one status per collaboration,
  not per deliverable. C07 therefore shows the same Draft / Approved / Live marks on every
  deliverable, and the progress bar counts stages (0 of 3, 1 of 3, 3 of 3).
- **The thread continues from the proposal.** The collaboration shows the proposal's messages
  first and its own after, oldest first. New messages are stored on the collaboration.
- **Structured requests are messages.** "Change a deadline", "Raise an issue", "Request changes"
  and "Request a change" (agreement) fill the message box with opening words. Nothing changes
  until the other side agrees and acts.
- **Posts are counted in the window**: from the start date to seven days after the end date
  (`creator_content_items` of the creator, any platform). Views are summed over posts that share
  a view count; "per post" divides by those posts only.
- **Expected = the creator's median before.** The ratio "actual ÷ expected" is views per post
  over that median. At or above 1 it is shown in green.
- **Cost per 1,000 views** = fee ÷ views × 1000, per collaboration and for the campaign (only the
  collaborations that have views are counted in the campaign figure).
- **Ratings are private.** Each side sees its own rating, note and "work again" answer, and only
  whether the other side has rated.
- **Provisional numbers.** Until the window has closed (C08) or seven days after the campaign's
  end date (E08), the screens say the numbers can still move.
- **Spend** on E07 and E08 is the sum of agreed fees of collaborations that are not cancelled,
  against the campaign's `budget_max`. "Room for about N more" divides the unspent budget by the
  average agreed fee.
- **Run it again** reads the campaign's stored brief and hands it to D07 the same way D06's
  "Import brief" does (session storage, read once). The new campaign is a normal draft; nothing
  is copied on the server.
- **Human approval.** Approving a draft (which completes the collaboration), cancelling,
  recording a payment and rating are always a person's click. No automatic approval exists.

---

## 7. States handled

| Screen | State | What is shown |
|---|---|---|
| All | loading / failed load / not a party | `PageLoader` / `ErrorScreen` with retry / `ErrorScreen` (403) |
| All | an action the server refuses | red alert with the server's sentence |
| C07 | waiting on the other side | a line saying who moves next, in place of the button |
| C07 | draft awaiting approval (`IN_REVIEW`) | "Draft sent" on each deliverable; brand gets Request changes and Approve and mark live |
| C07 | changes requested | a "Changes requested:" message in the thread (no separate status) |
| C07 | overdue | the due line turns red: "Overdue since {date}" |
| C07 | exclusive deal (creator) | the amber "Affects your other work" note with the end date |
| C07 | cancelled | status badge Cancelled, no moves, thread still open |
| C07 | no deliverables on the proposal | "The proposal named no deliverables." |
| C07 | a deliverable type with no label | the stored type as it is |
| C08 | numbers still coming in | "Provisional · final numbers after {date}", skeletons in place of the missing numbers, an explaining alert |
| C08 | window closed, no posts read | "No posts were read in this window yet…" |
| C08 | posts but the platform shares no views | "the platform doesn't share views" |
| C08 | beat the median | the green "beat their own median by N×" alert |
| C08 | rating already submitted | thank-you line and "Change my rating" |
| C08 | the other side has rated | one line saying so, never the rating |
| C08 | payment pending / paid | badge Pending with the terms, or Paid with the date |
| C08 | brand side | the rating asks about the creator; cost per 1k is compared with the campaign average |
| E07 | empty column | dashed "Nothing at this stage." |
| E07 | no collaborations at all | empty state with links to proposals and to campaigns / opportunities |
| E07 | overdue | red "overdue since {date}" on the card and a red date in the table |
| E07 | cancelled collaborations | left off the board, counted in one line |
| E07 | no campaign chosen | spend shows the amounts and asks to pick a campaign for the budget |
| E08 | nothing measured yet | "Not measured yet…" in the rank check, dashes in the totals |
| E08 | provisional | a Provisional badge and the date the numbers settle |
| E08 | not completed rows | the stage in the "You rated" column in place of stars |
| E08 | nothing to rate / all rated | a line saying so; the button is hidden |

---

## 8. Running and testing it locally

1. Start the stack as in the root `README.md` (API on `:8001`, frontend on `:5173`).
2. Sign in as a brand with a published campaign and as a creator (seed accounts use the
   password `Test@12345`).
3. To get a collaboration through every state with the API (`Authorization: Bearer …` and
   `X-Active-Role`):

   | Step | Call | As |
   |---|---|---|
   | Pitch | `POST /campaigns/{campaign_id}/proposals` `{amount, deliverables}` | creator |
   | Accept | `POST /proposals/{id}/accept` (returns `collaboration_id`) | brand |
   | Draft the agreement | `POST /collaborations/{id}/agreement/draft` | either |
   | Approve it | `POST /collaborations/{id}/agreement/approve` | both, one call each |
   | Start, then send the draft | `PATCH /collaborations/{id}` `{"status":"IN_PRODUCTION"}`, then `{"status":"IN_REVIEW"}` | creator |
   | Approve the work | `PATCH /collaborations/{id}` `{"status":"COMPLETED"}` | brand |
   | Rate | `POST /collaborations/{id}/rating` `{"rating":5,"again":"YES"}` | each side |
   | Record the payment | `PATCH /collaborations/{id}` `{"paid":true}` | brand |

   Use real deliverable types (`INSTAGRAM_REEL`, `INSTAGRAM_STORY`, `YOUTUBE_VIDEO`, …) so they
   are labelled. The same pair may hold several collaborations in one campaign as long as only
   one proposal is open at a time.
4. Open `/dashboard/collaborations`, a collaboration, and
   `/dashboard/campaigns/{id}/results` as each role.

### Automated checks

```bash
cd backend
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/Scripts/python -m pytest -q -p no:cacheprovider tests/unit/test_proposals.py
.venv/Scripts/python -m ruff check app/services/collaboration.py app/schemas/proposal.py

cd ../frontend
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/pages/dashboard/collaborations src/pages/dashboard/campaigns/results --max-warnings 0
```

`tests/unit/test_proposals.py::test_invite_counter_accept_then_collaboration_agreement_and_kanban`
walks the whole lifecycle: who may move which stage, the agreement approvals, the board card
fields, the thread continuing from the proposal, private ratings and the campaign results.
There are no frontend unit tests for these four pages yet.

---

## 9. Known gaps and decisions to confirm

| # | Mockup | What the code does | Why |
|---|---|---|---|
| 1 | C07: each deliverable has its own Draft / Approved / Live dates, "Upload draft" and "View post" | One status for the whole collaboration; the draft is shared in the thread; no upload and no post link | The data model has no per-deliverable rows, no file storage and no stored post URL for a deliverable. Needs a `collaboration_deliverables` table (migration) |
| 2 | C07: "1 of 3 deliverables live" | "N of 3 stages done" | Same as 1 |
| 3 | C07: an "issue open" banner | An issue is a message in the thread | No issue record exists |
| 4 | C07 brand: "changes requested" as a state | A "Changes requested:" message; the status stays In review | No transition back from `IN_REVIEW`. A decision: add `IN_REVIEW → IN_PRODUCTION` for the brand |
| 5 | C07: the 48-hour review rule; E07: "Respond by … silence counts as approval", auto-approval logged | Not built | No review deadline is stored and nothing runs on a timer. Also an automatic approval would complete a collaboration without a person, which rule 17 of `AGENTS.md` asks us to avoid |
| 6 | C07 Terms: "Usage" line | Fee, Claims, Exclusive, Payment | Usage rights are not a stored field |
| 7 | C08: Reel views, Story taps, Link clicks as separate cards | Posts in the window, Views, Views per post, Cost per 1k | Posts are not tied to a deliverable, and the platforms do not share taps or link clicks |
| 8 | C08: "marked complete on 2 November. Payment due 16 November", payment overdue alert | "Marked complete. Payment is due within N days."; no overdue alert. The creator has "Raise an issue" while unpaid | No completion date is stored (`completed_at`), so a due date cannot be computed. Needs a column (migration) |
| 9 | C08: rating editable for 48 hours | Editable any time | The time of the rating is stored (`outcome_metrics.{side}_rated_at`) but not enforced or returned. A decision |
| 10 | C08 route `/collaborations/{id}/outcome` | Same URL as C07; the view follows the status | Simpler; a completed collaboration has no workspace to go back to |
| 11 | E07 cards: "1/3" deliverables done, a draft preview, link clicks | "0/N" until completion, no preview, views and views per post on Live cards | Same as 1 and 7 |
| 12 | E07: "Remind her" | "Remind to sign" posts a fixed reminder in the thread | There is no notification or email service; the thread is what the other side sees |
| 13 | E07 Spend: payment schedule with due dates | Unpaid completed collaborations listed as "To pay" without a date | Same as 8 |
| 14 | E08: Total reach, Link clicks, "28 % better than your usual", "Delivered on time 12/12" | Total views against the forecast, Link clicks shown as not shared, cost per 1k without the comparison, completed out of total | Reach and clicks are not shared by the platforms; a brand's "usual" cost and on-time delivery are not stored |
| 15 | E08: "creator removed a post (marked, excluded from totals)" | Not built | A removed post is not tracked; a post missing at the next sync simply is not counted |
| 16 | E08: "Planned for ~16 creators", "reviewing the cap" advice | Spent, Unspent, Paid so far, Still to pay | Advice text would need invented reasoning; the planned creator count is not on the results response |
| 17 | E08: "5 results saved, including 1 declined invitation" | A fixed sentence | The count of saved outcomes is not on the results response |
| 18 | The API lets a creator start production before the agreement is approved | The page does not offer it (it shows the agreement first) | Decide whether `update` should refuse it with 409 |
| 19 | E08 from D06 and from the campaign page | E08 opens from the board ("Results") and from C08 ("Campaign results"). D06's "Results" on a closed campaign opens the discovery step, and the campaign page has no link to the board or the results | Those two files are frozen. Suggested fix: in `features/campaigns/campaignDisplay.ts` point the closed-campaign action at `paths.dashboard.campaignResults(id)`, and add "Collaborations" and "Results" links to `CampaignDetailPage.tsx` |
| 20 | Counts read "1 creator(s)", "40 day(s) left" | As written | The i18n helper has no plural form; the same style is used across the app |

---

## A. File inventory

### Frontend (`frontend/src`)

| File | What it holds |
|---|---|
| `pages/dashboard/collaborations/CollaborationsPage.tsx` · `.module.scss` | E07 board, dates table, spend, card actions, CSV export |
| `pages/dashboard/collaborations/CollaborationDetailPage.tsx` · `.module.scss` | The page for one collaboration: loads it, picks the view; `AgreementView` (C06) and `Workspace` (C07) |
| `pages/dashboard/collaborations/DeliveredView.tsx` · `.module.scss` | C08 |
| `pages/dashboard/campaigns/results/CampaignResultsPage.tsx` · `.module.scss` | E08 |
| `pages/dashboard/proposals/ThreadCard.tsx` | The thread card, shared with proposals (optional `title`, `description`, `placeholder`) |
| `pages/dashboard/proposals/deliverables.ts` · `statusBadge.ts` | Deliverable labels and status badge colours, shared with proposals |
| `pages/dashboard/campaigns/discovery/Breadcrumb.tsx` · `format.ts` | Breadcrumb, `initials`, `compactNumber`, `percent` (shared) |
| `services/Proposals/proposalService.ts` · `types.ts` | `board`, `collaboration`, `updateCollaboration`, `collaborationMessage`, `draftAgreement`, `approveAgreement`, `campaignResults`, `rateCollaboration` and their types |
| `app/paths.ts` | `collaborations`, `collaborationsFor(campaignId)`, `collaborationDetail(id)`, `campaignResults(id)` |
| `app/navigation.tsx` | routes `collaborations`, `collaborations/:id`, `campaigns/:id/results` |
| `i18n/en.ts` | blocks `collaborations.*` (board, thread, workspace, delivered, agreement) and `results.*` |
| `utils/downloadCsv.ts` | CSV export used by E07 and E08 |

### Backend (`backend`)

| File | What it holds |
|---|---|
| `app/api/v1/endpoints/collaborations.py` | The eight routes and the error mapping (403 / 409 / 404) |
| `app/services/collaboration.py` | Board, detail, transitions, messages, agreement draft and approval, rating, outcome, campaign results |
| `app/schemas/proposal.py` | `CollaborationSummaryOut`, `CollaborationDetailOut`, `OutcomeOut`, `CampaignResultsOut`, `RatingIn`, … |
| `app/repositories/collaboration_repo.py` · `proposal_repo.py` · `social_repo.py` | SQL for collaborations, agreements, outcomes, messages, posts and snapshots |
| `tests/unit/test_proposals.py` | The lifecycle test described in §8 |

---

## B. Revision history

| Date | Change |
|---|---|
| 20 November 2026 | First version of this guide, written after the review against the v8 mockup. Changes made in that review: the collaboration page reloads when the id in the URL changes (it used to keep showing the previous collaboration); the thread moved under the deliverables on C07, is titled "Thread" and now includes the proposal's messages; "Request changes" for the brand; "Record the payment" moved into the Terms card on C07 and added to C08 (a completed collaboration could not be marked paid from the UI before); C08 gained the provisional state, the campaign-average comparison, "Raise an issue" on an unpaid fee and links to the results / opportunities; the board keeps the campaign in the URL (`?campaign_id=`), gained a breadcrumb, deliverable counts, agreement signature chips, "Remind to sign", Approve / Changes on a draft, views on Live cards, overdue dates, the campaign-closes row, "To pay" lines and an empty state; E08 gained "Run it again" (carries the brief into D07), the link to the board, a readable campaign status, the provisional badge, the Link clicks card (not shared), the total against the forecast, the "Rate your creators" button and a table that fits its card; an unknown deliverable type is shown as stored instead of as a translation key. Backend: the board card carries the agreement approvals, the deliverables and (completed) the views; the collaboration thread starts with the proposal's messages. |
