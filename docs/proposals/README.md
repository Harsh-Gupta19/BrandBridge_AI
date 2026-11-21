# Proposals and the deal (C01 → C06, E06)

Implementation guide for Flow 07 of the v8 mockup: a creator applies or a brand invites, the two
sides negotiate, one side accepts and the deal becomes a collaboration with an agreement. The
same screens serve both roles.

| | |
|---|---|
| **Status** | Built and aligned with the v8 mockup (pages 47–54); gaps listed in §9 |
| **Branch** | `feature/discovery-scoring` |
| **Screens** | C01 Apply, C02 An invitation arrives, C03 Proposals list, C04 Negotiation thread, C05 Accept, C06 Agreement, E06 Proposals inbox (brand) |
| **Backend** | `backend/app/api/v1/endpoints/proposals.py`, `backend/app/services/proposal.py` (unchanged in this pass) |
| **Builds on** | Discovery (E01–E05, `docs/matching/`), creator opportunities (B11–B12), collaborations (C07–C08, Flow 08) |
| **Last updated** | 20 November 2026 |

---

## Contents

1. [What was built, in short](#1-what-was-built-in-short)
2. [Architecture](#2-architecture)
3. [The proposal state machine](#3-the-proposal-state-machine)
4. [Screens, routes and the calls they make](#4-screens-routes-and-the-calls-they-make)
5. [Navigation map](#5-navigation-map)
6. [Business rules](#6-business-rules)
7. [States handled](#7-states-handled)
8. [Running and testing it locally](#8-running-and-testing-it-locally)
9. [Known gaps and decisions to confirm](#9-known-gaps-and-decisions-to-confirm)
- [A. File inventory](#a-file-inventory)
- [B. Revision history](#b-revision-history)

### Words used in this guide

| Term | Meaning |
|---|---|
| **Proposal** | One row of `proposals`: a brand's invitation or a creator's application for one campaign. Who started it is `initiated_by` (`BRAND` / `CREATOR`). |
| **Version** | One row of `proposal_versions`: an offer (amount, deliverables, note). The first offer is version 1; every counter adds a version and nothing is overwritten. |
| **Last actor** | The side that wrote the current version. They wait; the other side answers. |
| **My side** | `my_side` in every API answer: `BRAND` or `CREATOR`, worked out by the server from the signed-in user. |
| **Waiting on** | `waiting_on`: `ME`, `THEM`, or `NOBODY` once the proposal is closed. Drives the tabs and the row colours. |
| **Box** | `incoming` (the other side started it) or `outgoing` (I started it). Shown as the Direction column. |
| **Collaboration** | The `collaborations` row created when a proposal is accepted. Its page (C06 agreement, C07 workspace) belongs to Flow 08. |

---

## 1. What was built, in short

- **One list for both roles** (`ProposalsPage`). A creator sees C03: tabs by who has to act, a
  filter box, a direction filter and the two explainer cards. A brand sees E06: "Needs me / All /
  Closed", a campaign filter kept in the URL, a sort, an Export button and a side panel with the
  next decision, the budget and the acceptance rate.
- **One page for one proposal** (`ProposalDetailPage`). It shows one of two layouts, chosen from
  the proposal's state (§3.3): the *first offer* layout (C02 and its mirror for the sender) and
  the *thread* layout (C04), plus the accept dialog (C05) and the decline / withdraw dialogs.
- **The apply composer** (`ApplyPage`, C01): deliverables from the brief, prices from the
  creator's own rate card, an editable suggested message and four checks before sending.
- **Accepting leads to the agreement.** The accept button accepts the proposal, asks the API to
  draft agreement v1, and opens the collaboration page, which shows the agreement (C06) until
  both sides approve it.
- **No LLM on these screens.** The suggested message in C01 is a deterministic template
  (AGENTS.md rule 14). The agreement draft uses the template, or the configured LLM when there
  is one (that code belongs to the collaboration service).

---

## 2. Architecture

Same layer rule as the rest of the app: **routes → one service method → repositories**.

```text
Browser (React)                               FastAPI                              Postgres
────────────────                              ───────                              ────────
pages/dashboard/creator-portal/ApplyPage  ─┐  endpoints/recommendations.py         proposals
pages/dashboard/proposals/ProposalsPage    │    GET /creators/me/opportunities/     proposal_versions
pages/dashboard/proposals/ProposalDetail…  ├─►      {campaign}/apply  (ApplyService) messages
services/Proposals/proposalService.ts     ─┘  endpoints/proposals.py               collaborations
                                                (ProposalService)                  agreements
                                              endpoints/collaborations.py          match_scores (read)
                                                (CollaborationService, Flow 08)
```

| Path | Role |
|---|---|
| `frontend/src/pages/dashboard/proposals/ProposalsPage.tsx` | C03 (creator) and E06 (brand) |
| `frontend/src/pages/dashboard/proposals/ProposalDetailPage.tsx` | C02, C04, C05 and the decline / withdraw dialogs |
| `frontend/src/pages/dashboard/proposals/ThreadCard.tsx` | The message thread (also used by the collaboration page) |
| `frontend/src/pages/dashboard/proposals/proposalState.ts` | Plain-language state of a proposal from my side, its badge colour, the last move |
| `frontend/src/pages/dashboard/proposals/deliverables.ts` | "1 Reel + 2 Story" from stored deliverables |
| `frontend/src/pages/dashboard/proposals/exportCsv.ts` | E06 Export: the rows on screen as a CSV, built in the browser |
| `frontend/src/pages/dashboard/proposals/statusBadge.ts` | Badge colour by raw status (used by collaboration pages) |
| `frontend/src/pages/dashboard/creator-portal/ApplyPage.tsx` | C01 |
| `frontend/src/services/Proposals/` | `proposalService.ts` (calls) and `types.ts` (mirrors `backend/app/schemas/proposal.py`) |
| `backend/app/services/proposal.py` | The state machine, permissions and the context shown beside an offer |
| `backend/app/services/apply.py` | C01 context: the ask at my card, floor, slots, calendar and exclusivity checks |

Components reused rather than rebuilt: `Breadcrumb`, `DualScore`, `MatchBadge` and the helpers
in `campaigns/discovery/format.ts`; `PlatformIcon`; shadcn `Card`, `Tabs`, `Select`, `Badge`,
`Alert`, `AlertDialog`, `Empty`; `ErrorScreen`, `PageLoader`.

---

## 3. The proposal state machine

### 3.1 Statuses and transitions

```text
                 counter (either side)          counter (either side)
   SUBMITTED ──────────────────────► COUNTER_OFFER ──────────────► COUNTER_OFFER …
       │                                  │
       ├── accept   (by the side that did NOT write the current version) ─► ACCEPTED + collaboration
       ├── reject   (by the side that did NOT write the current version) ─► REJECTED
       └── withdraw (by the side that DID write the current version)     ─► WITHDRAWN
```

- A proposal is created as `SUBMITTED` with version 1 by `POST /campaigns/{id}/invitations`
  (brand) or `POST /campaigns/{id}/proposals` (creator). Only a `PUBLISHED` campaign takes
  proposals, and one campaign–creator pair can have only one open proposal (409 otherwise).
- `SUBMITTED` and `COUNTER_OFFER` are open (`REVIEWING` counts as open too but nothing sets it).
  `ACCEPTED`, `REJECTED` and `WITHDRAWN` are final. `DRAFT` exists in the enum but is never
  written (§9).
- A counter adds a version, sets the status to `COUNTER_OFFER` and makes the countering side
  the last actor. A side may counter its own offer ("Revise"); that is a new version too.
- Accepting creates exactly one collaboration (`ACTIVE`) with the agreed amount and the
  campaign's dates. A second accept is refused with 409 "This proposal is already accepted."
- Messages never change the terms and are allowed in every state.

### 3.2 Who can do what

"Last actor" = the side that wrote the current version. The server sends these as
`permissions` on `GET /proposals/{id}`; the page shows only the buttons that are allowed.

| State | Side | Accept | Decline (reject) | Counter / revise | Withdraw | Message |
|---|---|---|---|---|---|---|
| Open, the other side made the last offer (`waiting_on = ME`) | brand or creator | yes | yes | yes ("Counter") | no | yes |
| Open, I made the last offer (`waiting_on = THEM`) | brand or creator | no (409 "The other side has to answer this offer.") | no (409 "You made this offer; withdraw it instead.") | yes ("Revise") | yes | yes |
| `ACCEPTED`, `REJECTED`, `WITHDRAWN` | both | no | no | no | no | yes |

The rule is symmetric: nothing depends on being the brand or the creator, only on who wrote the
current version. A user who is not a party to the proposal gets 403.

### 3.3 Which state shows which mockup screen

`/dashboard/proposals/{id}` is one page. What it shows:

| Proposal state | Viewer | Layout | Mockup |
|---|---|---|---|
| Open, only version 1, waiting on me | creator invited by a brand | First offer: "*Brand* invited you", offer vs my card, their message, the brief, why they picked me; Decline · Accept ₹X · Counter at ₹card | **C02** |
| Open, only version 1, waiting on me | brand that received an application | Same layout: "*Creator* applied", "Why you picked them", Decline · Accept · Counter | C02, brand side of an application |
| Open, only version 1, waiting on them | brand that invited | Same layout: "You invited *Creator*", "Your offer", "Your message"; Withdraw the invitation · Change my offer | C02 "Brand side: You invited Priya, with Withdraw" |
| Open, only version 1, waiting on them | creator who applied | Same layout: "You applied to *Brand*"; Withdraw my application · Change my offer | mirror of the row above |
| Open, two or more versions, waiting on them | either | Thread: offer history, messages, current terms; Revise · Ask a question · Withdraw my offer; "You can't accept your own offer" | **C04** |
| Open, two or more versions, waiting on me | either | Thread; Accept ₹X · Counter · Ask a question · Decline | C04 "Their move", and the page behind **C05** |
| Accept pressed (any open state waiting on me) | either | Accept dialog over the page | **C05** |
| `ACCEPTED` | either | Thread, read-only, "Accepted" card with **Open the collaboration** | C04 "accepted (links to the collaboration)" |
| `REJECTED`, `WITHDRAWN` | either | Thread, read-only, "This proposal is closed" | C04 "withdrawn (read-only)" |

**C06 Agreement** is not on this page. It is the collaboration page
(`/dashboard/collaborations/{collaborationId}`, `CollaborationDetailPage`, Flow 08), which shows
the agreement until both sides have approved it. This flow links to it from the accept dialog
and from the "Accepted" card.

---

## 4. Screens, routes and the calls they make

All routes are under `/dashboard`. API paths are relative to `/api/v1`.

| Screen | Route | Page file | Calls |
|---|---|---|---|
| **C01** Apply to a campaign | `/creator-portal/opportunities/{campaignId}/apply` (CREATOR role) | `creator-portal/ApplyPage.tsx` | `GET /creators/me/opportunities/{campaignId}/apply` on open; `POST /campaigns/{campaignId}/proposals` on **Send proposal** |
| **C02** An invitation arrives | `/proposals/{id}` | `proposals/ProposalDetailPage.tsx` | `GET /proposals/{id}`; `POST /proposals/{id}/accept`, `/reject`, `/withdraw`, `/counter` |
| **C03** Proposals list | `/proposals` (creator role active) | `proposals/ProposalsPage.tsx` | `GET /proposals?box=all`; `GET /creators/me` (for the locked state) |
| **C04** Negotiation thread | `/proposals/{id}` | `proposals/ProposalDetailPage.tsx` + `ThreadCard.tsx` | `GET /proposals/{id}`; `POST /proposals/{id}/counter`, `/messages`, `/withdraw`, `/reject` |
| **C05** Accept | `/proposals/{id}` → dialog (also `/proposals/{id}?move=accept`) | `proposals/ProposalDetailPage.tsx` (`AcceptBody`) | `POST /proposals/{id}/accept`, then `POST /collaborations/{collaborationId}/agreement/draft` |
| **C06** Agreement | `/collaborations/{collaborationId}` | `collaborations/CollaborationDetailPage.tsx` (Flow 08) | `GET /collaborations/{id}`, `POST …/agreement/draft`, `POST …/agreement/approve` |
| **E06** Proposals inbox (brand) | `/proposals` · `/proposals?campaign={campaignId}` (brand role active) | `proposals/ProposalsPage.tsx` | `GET /proposals?box=all`; `GET /campaigns?brand=me` (campaign filter and budgets) |

Notes on the routes:

- The mockup's `/proposals/{id}/thread` and `/proposals?role=BRAND` are the same pages here:
  `/proposals/{id}` picks the layout from the state, and `/proposals` picks the role from the
  role switcher in the header (the API always answers for the signed-in user).
- `?campaign=` on the list is the brand's campaign filter; it is written to the URL so a
  filtered list can be linked (the proposal page's breadcrumb uses it).
- `?move=accept|counter|decline` on a proposal opens that move straight away, if the server
  allows it, and is then removed from the URL. E06's "Accept / Counter / Decline" use it.

### What each screen shows

**C01 Apply.** Breadcrumb *Opportunities › campaign › Apply*; "Your proposal to *Brand*" with a
Draft badge; **What you'll deliver** (one line per deliverable of the brief with quantity, unit
price from the creator's card, line total, remove, "Add deliverable", "You're asking ₹X", and a
line about the brand's cap); **Your message** (suggested text, "Reset to the suggestion",
1,500-character counter); **What sending does** (three numbered steps); Cancel · Send proposal.
Right column: **Before you send** (floor, dates, monthly slots, exclusivity) and **The campaign**.

**C02 First offer.** Breadcrumb *Proposals › Invitation* (or *Application*, *Your invitation*,
*Your application*); title with an Invitation / Application badge; **Their offer** (each
deliverable at the creator's card price with the platform logo, "They're offering ₹X" with the
difference to the card, "Your card for this bundle" with the brand's cap, and a hint when the
cap leaves room); **Their message** (with the "AI-assisted draft" label when the invitation was
drafted by the workflow); **The brief, in short** with "Read full brief"; the action bar. Right
column: the other party, **Why they picked you** (stored match, both sides, evidence rows, rank;
a plain note when no score is stored) and **Declining is cheap**.

**C04 Thread.** Breadcrumb *Proposals › campaign* (brand: *Proposals › campaign › creator*, the
campaign crumb opens the list filtered to that campaign); title "*Other party* · *campaign*"
with the state badge; **Offer history** (one card per version: who, when, amount, what changed,
the note; the latest has the strong border); **Messages** with the reply box. Right column:
**Current terms**, **What you can do** (only the allowed moves) and three numbers: opening gap
to the card, rounds, my average reply time. The counter composer opens below the history and
scrolls into view.

**C05 Accept dialog.** "Accept ₹X from *name*?"; campaign and version; **You're agreeing to**
(deliverables, amount · model · currency, window, exclusivity, claims, payment terms); the
amber "Accepting can't be undone by one side" note (budget share for a brand, exclusivity when
the brief has it); **What this click does · all or nothing** (four lines); *Back to the thread*
· *Accept and create collaboration*.

**C03 / E06 list.** See §1 and §7.

---

## 5. Navigation map

### Into these screens

| From | Control | To |
|---|---|---|
| Header menu (both roles) | Proposals | `/proposals` |
| Command palette | Proposals | `/proposals` |
| B12 Campaign detail, B15 Knowledge, Wall posts | Apply | C01 |
| B12 Campaign detail (already applied) | Open the proposal | `/proposals/{id}` |
| B10 Creator home, D05 Brand home | proposal rows / "Proposals" | `/proposals/{id}` / `/proposals` |
| A06 Notifications | a proposal notification | `/proposals/{id}` |
| E05 Invite, approval page | "Proposals" link after sending | `/proposals` |
| C07 Collaboration workspace | "the proposal" link | `/proposals/{id}` |

### Inside and out

| Screen | Control | Goes to |
|---|---|---|
| C01 | Breadcrumb *Opportunities* | `/creator-portal/opportunities` (B11) |
| C01 | Breadcrumb *campaign*, **View campaign**, **Cancel** | `/creator-portal/opportunities/{campaignId}` (B12) |
| C01 | "Open it" (already an open proposal) | `/proposals/{id}` |
| C01 | **Send proposal** (success) | `/proposals` (C03; the new row reads "Waiting on them") |
| C03 | **Find opportunities** (header and empty state) | `/creator-portal/opportunities` (B11) |
| C03 | campaign title, **Reply**, **Open** | `/proposals/{id}` (C02 or C04 by state) |
| C03 | **Finish your profile** (locked state) | `/setup/creator` |
| E06 | a row | `/proposals/{id}` (C04, or the first-offer layout) |
| E06 | Campaign select | `/proposals?campaign={id}` (same page, filtered) |
| E06 | Breadcrumb *Proposals* (when a campaign is chosen) | `/proposals` |
| E06 | Decide card: creator | `/proposals/{id}` |
| E06 | Decide card: **Accept** / **Counter** / **Decline** | `/proposals/{id}?move=accept` / `counter` / `decline` |
| E06 | **Export** | downloads `proposals.csv` (no navigation) |
| E06 | **Find creators** (empty state) | `/campaigns` |
| C02 / C04 | Breadcrumb *Proposals* | `/proposals` |
| C04 (brand) | Breadcrumb *campaign* | `/proposals?campaign={campaignId}` |
| C02 / C04 | **Open campaign**, **Read full brief** | creator: `/creator-portal/opportunities/{campaignId}` · brand: `/campaigns/{campaignId}` |
| C02 (brand) | **Open their profile** | `/creators/{creatorId}?campaign_id={campaignId}` (E04) |
| C02 / C04 | **Accept ₹X** | C05 dialog |
| C05 | **Back to the thread** | closes the dialog |
| C05 | **Accept and create collaboration** | `/collaborations/{collaborationId}` (C06 agreement) |
| C02 / C04 | **Counter**, **Counter at ₹X**, **Revise**, **Change my offer** | opens the counter composer on the page |
| C04 | **Ask a question** | focuses the reply box |
| C02 / C04 | **Decline**, **Withdraw** | confirm dialog; stays on the page, now read-only |
| C04 (accepted) | **Open the collaboration** | `/collaborations/{collaborationId}` |

---

## 6. Business rules

1. **The server decides.** Every button on the proposal page comes from `permissions`; a move
   that is not allowed is refused with 409 and a sentence saying why, which the page shows.
2. **Whoever made the last offer waits.** They can revise or withdraw it; only the other side
   can accept or decline it (§3.2).
3. **Nothing is overwritten.** Every offer is a version. A counter that leaves the note empty
   is stored with an empty note (the page sends `message: ""`), so an earlier side's words are
   never repeated under the new version.
4. **One open proposal per campaign and creator.** C01 shows "You already have an open proposal
   for this campaign" with a link and disables Send; the API answers 409.
5. **A creator cannot send below their own floor.** The floor check follows the amount being
   asked as the prices change; below the floor, Send is disabled with the reason. Above the
   brand's cap is only a warning: it can still be sent.
6. **Accepting is one confirmed step by a person** (AGENTS.md rule 17). The dialog lists what
   is agreed first. After the accept succeeds the page asks for agreement v1 to be drafted and
   opens the collaboration. If drafting fails, the collaboration still exists and its page
   offers "Draft the agreement" again. Approving the agreement is always a separate click by
   each side.
7. **A brand cannot accept more than the campaign budget.** In the accept dialog the button is
   disabled when the amount alone is above `budget_max`. On E06 the Decide card disables Accept
   when the amount plus what is already committed on that campaign would pass the budget. Both
   are checks in the browser; the API does not enforce a budget (§9).
8. **A creator's list is theirs, a brand's list is theirs.** The list keeps only rows whose
   `my_side` is the active role, so a user with both roles sees each side under its own role.
9. **The private floor and the decline reason stay private.** The floor is only in the C01
   answer for the creator. No decline reason is collected or stored.
10. **Money and match are never invented.** Card prices show "not on the card" when the creator
    has no rate for a format; the "Why they picked you" card says so when no score is stored;
    the budget card asks for a campaign to be chosen before showing shares of a budget.

---

## 7. States handled

| Screen | State | What the user sees |
|---|---|---|
| all | loading / request failed | `PageLoader` / `ErrorScreen` with retry |
| C01 | campaign closed or not open to this creator | the API answers 404 "This campaign is not open for applications." → `ErrorScreen` |
| C01 | over the cap | amber line "Above their ₹X cap per creator. You can still send it; expect a counter." |
| C01 | under the floor | red check "Below your ₹X floor", Send disabled, reason beside the button |
| C01 | no slots left this month | amber check "No slots left this month" (still sendable) |
| C01 | calendar clash / exclusivity asked | amber checks with the dates / the days and scope |
| C01 | no floor, no dates, no monthly limit | neutral "not set" checks |
| C01 | already an open proposal | notice with "Open it"; Send disabled |
| C01 | no stored match | step 3 reads "Sent without a match score" |
| C03 | no proposals | Empty "No proposals yet" → Find opportunities |
| C03 | no proposals and profile below the publish threshold (60 %), or no profile | Empty "Proposals open at a 60% profile" → Finish your profile |
| C03 / E06 | nothing in the chosen tab | "Nothing here right now." ("Nothing needs you" in the Needs me tab) |
| E06 | nothing needs the brand | Decide card reads "Nothing needs you" |
| E06 | no campaign chosen | budget card shows amounts only and "Pick a campaign to see this against its budget." |
| E06 | accepting would pass the budget | Accept disabled in the Decide card, with the reason |
| E06 | no invitation answered yet | acceptance card says so instead of a rate |
| C02 | no card price for a format | "not on the card"; totals show "—" |
| C02 | cap leaves room above the offer | hint that a counter at the full card rate is reasonable; the Counter button is pre-filled with the card total |
| C02 | already countered | the page becomes the thread (C04) |
| C02 | the other side withdrew / declined | read-only thread, "This proposal is closed" |
| C04 | my move / their move / closed | §3.3 |
| C04 | accepted | "Accepted" card with **Open the collaboration** |
| C05 | double click | the button is disabled while the request runs; a second accept gets 409 from the API |
| C05 | proposal changed while deciding | on 409 the page reloads the proposal and shows "This proposal changed while you were deciding…" with the server's reason; the confirm button is disabled if the move is no longer allowed |
| C05 | budget exceeded | red note, confirm disabled |
| C05 | creator side | same dialog; the amber note says what the creator commits to and, when the brief has it, the exclusivity days |
| any proposal | opening another proposal from this page (notification, search) | the page starts again for the new id (it used to keep showing the previous proposal) |

---

## 8. Running and testing it locally

```bash
# API on :8001, frontend on :5173 (see the root README for the database)
cd frontend && npm run dev
cd backend && PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/Scripts/python -m pytest -q -p no:cacheprovider tests/unit/test_proposals.py tests/unit/test_apply.py
cd frontend && npx tsc -p tsconfig.app.json --noEmit
cd frontend && npx eslint src/pages/dashboard/proposals src/pages/dashboard/creator-portal/ApplyPage.tsx --max-warnings 0
```

A walk through the whole deal with two accounts (any creator and the brand that owns a
published campaign):

1. Creator: Opportunities → a campaign → **Apply** (C01) → **Send proposal** → the list (C03)
   shows the row as "Waiting on them".
2. Brand: Proposals (E06) → the row is tinted, the Decide card names the creator → open it:
   "*Creator* applied" with Accept / Counter / Decline.
3. Brand: **Counter** with a new amount → the page becomes the thread (C04), "You countered —
   waiting"; Accept is absent, with the lock note.
4. Creator: Proposals → **Reply** → thread with **Accept ₹X**; send a message; **Counter**.
5. Brand: E06 → Decide card → **Accept** → the dialog (C05) → **Accept and create
   collaboration** → the collaboration page opens on the agreement (C06).
6. Both: **Approve** on the agreement (Flow 08). The proposal page now reads "Accepted" and
   links to the collaboration.

To see C02, invite the creator from E05 (or `POST /campaigns/{id}/invitations` with
`creator_id`, `amount`, `deliverables`, `message`) and open the proposal as the creator.

---

## 9. Known gaps and decisions to confirm

| # | Gap | Why | Suggested decision |
|---|---|---|---|
| 1 | **Save draft** (C01) is not built; the "Draft" badge only says the proposal is not sent yet. | The API creates proposals as `SUBMITTED`; nothing writes `DRAFT`. | Add a `draft` flag to `POST /campaigns/{id}/proposals` and a "send" transition, or drop Save draft from the design. |
| 2 | **AI-assisted draft / Redraft** (C01) is "Suggested start / Reset to the suggestion". | The message is a deterministic template (rule 14); there is nothing to regenerate. | Keep, unless an LLM draft is wanted here. |
| 3 | **Expiry** ("expires in 5 days", "Expired" state) is not shown anywhere. | `proposals` has no `expires_at` and nothing expires a proposal. | Needs a column and a rule before the UI can show it. |
| 4 | **Decline reason** (C02 "optional reason, never shown to the brand") is not collected. | `POST /proposals/{id}/reject` takes no body and no table stores it. | Add when the feedback loop needs it. |
| 5 | **Budget is checked only in the browser** (C05 "budget exceeded", E06 "Accept disabled"). The dialog compares the amount with the whole budget; E06 also counts what is committed. | `ProposalService.accept` has no budget rule, and the proposal context does not carry the committed total. | Enforce in the service (409) and send `committed` in the context. |
| 6 | **Accept and the agreement draft are two calls**, not the mockup's one transaction. | Drafting lives in `CollaborationService` and may call the LLM; it should not hold the accept transaction. | Acceptable: the collaboration page can draft again. |
| 7 | **Creator-side accept warning** does not mention monthly slots or which other campaigns exclusivity would block. | The proposal context has no slot or competing-campaign data (C01's context does). | Add to `ProposalContextOut` if wanted. |
| 8 | **E06 rows** show the campaign under the creator's name (not followers · city), and "They applied" (not "She/He applied"). | `ProposalSummaryOut` carries only names; gender is private unless the creator shows it. | Keep. |
| 9 | **E06 Decide card** shows the first and latest amounts, not each version's date, and a sentence built from amount, budget share and match (not "her full card rate"). | The list answer has no versions or card total. | Keep; the thread has the full history. |
| 10 | **E06 Acceptance rate** is one bar (answered invitations accepted), not "At card rate / Below card". | Needs the creator's card total per proposal in the list answer. | Add `card_total` to the summary if the split matters. |
| 11 | **Counter composer** changes the amount and the note only, not the deliverables; it is a card on the page, not a dialog. | The API accepts deliverables on a counter; no UI for it yet. | Add a deliverables editor (reuse C01's table) if needed. |
| 12 | **Attachments** in the thread (paperclip in the mockup) are not built. | `messages` has no attachment column. | Out of scope. |
| 13 | **C04 subtitle** reads "last move 3 hours ago" where the mockup counts days left to respond. | Same as gap 3. | — |
| 14 | **Menu badge** ("Proposals 2") is owned by the shell, not this flow. | — | — |
| 15 | **Source chips, change requests, PDF** on C06 belong to the collaboration page (Flow 08). | — | See that flow's document. |

---

## A. File inventory

**Frontend (this flow)**

| File | What |
|---|---|
| `frontend/src/pages/dashboard/proposals/ProposalsPage.tsx` · `.module.scss` | C03 and E06 |
| `frontend/src/pages/dashboard/proposals/ProposalDetailPage.tsx` · `.module.scss` | C02, C04, C05 |
| `frontend/src/pages/dashboard/proposals/ThreadCard.tsx` · `.module.scss` | Message thread (shared with collaborations) |
| `frontend/src/pages/dashboard/proposals/proposalState.ts` | State, badge colour, last move |
| `frontend/src/pages/dashboard/proposals/statusBadge.ts` | Badge colour by raw status |
| `frontend/src/pages/dashboard/proposals/deliverables.ts` | Deliverable labels |
| `frontend/src/pages/dashboard/proposals/exportCsv.ts` | E06 Export (new) |
| `frontend/src/pages/dashboard/creator-portal/ApplyPage.tsx` · `.module.scss` | C01 |
| `frontend/src/services/Proposals/proposalService.ts` · `types.ts` | API calls and types |
| `frontend/src/app/paths.ts` | `proposals`, `proposalsFor(campaignId)`, `proposalDetail(id)`, `proposalMove(id, move)`, `opportunityApply(campaignId)` |
| `frontend/src/i18n/en.ts` | `proposals.*` and `apply.*` |

**Backend (read by this flow, not changed in this pass)**

| File | What |
|---|---|
| `backend/app/api/v1/endpoints/proposals.py` | Proposal routes |
| `backend/app/services/proposal.py` | State machine, permissions, context |
| `backend/app/repositories/proposal_repo.py` | SQL for proposals, versions, messages |
| `backend/app/schemas/proposal.py` | Pydantic schemas |
| `backend/app/services/apply.py` and `endpoints/recommendations.py` | C01 context |
| `backend/app/services/collaboration.py`, `endpoints/collaborations.py` | Agreement draft / approve (Flow 08) |
| `backend/tests/unit/test_proposals.py`, `test_apply.py` | Tests |

---

## B. Revision history

| Date | Change |
|---|---|
| 20 November 2026 | First version of this guide. Aligned C01–C05 and E06 with the v8 mockup: brand inbox (tabs, campaign filter in the URL, sort, Export, whole-row links, Decide card with Accept / Counter / Decline, budget and acceptance cards, table no longer cut off); first-offer layout for the sender ("You invited…", Withdraw); accept dialog rebuilt to C05 and now drafts the agreement and opens the collaboration; proposal page reloads when the id changes; empty counter notes no longer repeat the previous message; locked and empty states on the list; C01 returns to the list after sending. |
