# Finding and inviting creators (E01 → E05)

Implementation guide for the brand side of discovery: the ranked list of creators for one
campaign, why each creator is where they are, who the rules left out, a creator up close, and
the invitation. It also covers the human-approval step of the match workflow and the
"Discover" menu landing.

| | |
|---|---|
| **Status** | Screens built and aligned with the v8 mockup; backend changes of this pass need an API restart (§9) |
| **Branch** | `feature/discovery-scoring` |
| **Screens** | E01–E05 from *BrandBridge_PostLogin_Screens_v8.pdf* (pages 41–46), plus the approval step and the Discover landing |
| **Builds on** | Brand setup and campaigns D01–D09 (`docs/brand-setup/`), the matching backend (`docs/matching/`) |
| **Hands over to** | Proposals E06 (`/dashboard/proposals`) |
| **Last updated** | 20 November 2026 |

> The eligibility rules, the representations and the scoring pipeline are documented in
> [`docs/matching/README.md`](../matching/README.md). This guide does not repeat them; it
> describes the screens that read their results.

---

## Contents

1. [What was built, in short](#1-what-was-built-in-short)
2. [Architecture](#2-architecture)
3. [Screens, routes and the calls they make](#3-screens-routes-and-the-calls-they-make)
4. [Navigation map](#4-navigation-map)
5. [Business rules](#5-business-rules)
6. [States handled](#6-states-handled)
7. [Running and testing it locally](#7-running-and-testing-it-locally)
8. [Known gaps and decisions to confirm](#8-known-gaps-and-decisions-to-confirm)
9. [Backend changes of this pass](#9-backend-changes-of-this-pass)
- [A. File inventory](#a-file-inventory)
- [B. Revision history](#b-revision-history)

### Words used in this guide

| Term | Meaning |
|---|---|
| **Ranked list** | The stored `match_scores` rows of one campaign in the brand → creator direction, best first. |
| **Match** | The reciprocal score shown as a percentage: it has to be good for both sides, so it sits near the lower of the two. |
| **For you / For them** | The brand-side and creator-side scores behind the match. |
| **Flag** | A rule that asked for review instead of excluding (`eligibility_status` other than `PASS`). The creator stays on the list with a warning. |
| **Left out** | Creators a must-have rule removed before ranking (`eligibility_exclusions`). |
| **Card total** | The creator's cheapest active rate for each deliverable the campaign asks for, added up. Unknown when one deliverable has no rate on the card. |
| **Cheapest matching rate** | The single lowest rate that matches the campaign's deliverables. This is the figure the budget rule and the score read. |
| **Cap** | `campaign_requirements.max_rate_inr`: the most the brand will pay one creator. |
| **Shortlist** | The creators ticked on the ranked list, kept in the browser until they are invited. |

---

## 1. What was built, in short

- **Five screens** for one campaign: E01 Ranked list, E02 Why this creator, E03 Creators left
  out, E04 Creator profile (brand view), E05 Invite the shortlist.
- **The approval step** of the match workflow (`campaigns/:id/approve`): the workflow ranks,
  explains and reads the guidelines, then waits for a person. It has no mockup page; it uses
  the same breadcrumb and layout as the other screens.
- **The Discover landing** (`/dashboard/recommendations`): the menu item opens the ranked list
  of the brand's most recently updated live campaign, or an empty state with links.
- **One shortlist for the whole flow.** Ticking a creator on E01, the Shortlist button on E04
  and "Add to / Remove from shortlist" on E02 all change the same list, so it survives opening
  a creator and coming back.
- **One price for the same ask.** The ranked list, the profile and the invite screen all show
  the card total for the campaign's deliverables.
- **Each invitation is an ordinary proposal.** E05 calls the same endpoint per creator that a
  single invitation uses, then opens the proposals inbox.

## 2. Architecture

```text
Route page (pages/dashboard/campaigns/discovery, pages/dashboard/creators)
  -> shared pieces in the same folder (Breadcrumb, DualScore, ExplanationCard, format, useShortlist)
  -> useApi
  -> services/Recommendations, Creators, Campaigns, Proposals
  -> FastAPI: /campaigns/{id}/recommendations, /exclusions, /invite-drafts, /invitations, /creators/{id}
```

- **No client-side scoring.** Ranks, scores, evidence and counts come from the API. The pages
  only sort, filter and page what was returned, and work out differences such as "₹X under
  your cap".
- **Shared pieces** live in `pages/dashboard/campaigns/discovery/`:
  - `Breadcrumb` – the trail above each title.
  - `DualScore`, `MatchBadge` – the two bars and the match percentage.
  - `ExplanationCard` – the checked sentence (also used by the creator side, B12).
  - `format.ts` – `compactNumber`, `percent`, `ordinal`, `shortDate`, `platformLabel`,
    `deliverableLabel`, `bundleLabel`. Stored codes (`INSTAGRAM_REEL`) never reach the screen.
  - `useShortlist(campaignId)` – the shortlist, kept in `localStorage` under
    `brandbridge.shortlist.<campaignId>`.
- **Styling** follows `frontend/AGENTS.md`: one SCSS module per page, theme tokens only, every
  string in `src/i18n/en.ts` (`discovery.*`, `invite.*`, `creatorView.*`, `approval.*`,
  `explanation.*`, `discoverLanding.*`).

## 3. Screens, routes and the calls they make

All routes are under `/dashboard`. URLs come from `src/app/paths.ts`.

| Screen | Route (`paths.dashboard.…`) | Page file | API calls |
|---|---|---|---|
| Discover landing | `/recommendations` (`recommendations`) | `pages/dashboard/recommendations/RecommendationsPage.tsx` | `GET /campaigns?brand=me` |
| E01 Ranked list | `/campaigns/:id/recommendations` (`campaignRecommendations`) | `discovery/CampaignRecommendationsPage.tsx` | `GET /campaigns/{id}` · `GET /campaigns/{id}/recommendations?top_k=75` · `POST /campaigns/{id}/recommendations/generate?top_k=75` ("Find creators" / "Run again") |
| E02 Why this creator | `/campaigns/:id/recommendations/:creatorId` (`campaignWhyCreator`) | `discovery/WhyCreatorPage.tsx` | `GET /campaigns/{id}` · `GET /campaigns/{id}/recommendations?top_k=75` · `GET /campaigns/{id}/recommendations/{creatorId}/explanation` (`?force=true` for "Write it again") |
| E03 Creators left out | `/campaigns/:id/excluded` (`campaignExclusions`) | `discovery/ExcludedCreatorsPage.tsx` | `GET /campaigns/{id}` · `GET /campaigns/{id}/exclusions` |
| E04 Creator profile | `/creators/:id?campaign_id=:id` (`creatorDetailFor`), or `/creators/:id` (`creatorDetail`) | `pages/dashboard/creators/CreatorProfilePage.tsx` | `GET /creators/{id}?campaign_id=` · `GET /campaigns/{id}` (with a campaign) · `GET /campaigns?brand=me&status=PUBLISHED` (without one) |
| E05 Invite | `/campaigns/:id/invite?creators=a,b` (`campaignInvite`) | `discovery/InvitePage.tsx` | `GET /campaigns/{id}/invite-drafts?creators=` · `POST /campaigns/{id}/invitations` once per creator |
| Approval step | `/campaigns/:id/approve` (`campaignApproval`) | `discovery/ApprovalPage.tsx` | `GET /campaigns/{id}` · `POST /campaigns/{id}/workflow/start` · `POST /ai/runs/{runId}/decide` · `POST /campaigns/{id}/invitations/from-drafts` |

The mockup names the routes `/campaigns/:id/discover…`. The app keeps the existing
`…/recommendations…` URLs so that links already in use keep working (see §8).

### E01 · Ranked list

- **Header:** "N creators, ranked", then "From X creators in reach. Y left out before ranking —
  see who and why · updated date". Buttons: Export (CSV), Run again, Invite selected (N).
- **Filter bar:** search by name or city, sort (best match, most followers, lowest card rate),
  one chip per platform, Verified only, Hide flagged, and the "Give newer creators a fair
  chance" switch.
- **Each row:** tick box, rank, name with Verified and flag badges, city · languages ·
  platforms, the card total with the deliverables and the difference to the cap, the two
  fit bars, the match. Underneath, across the row: the evidence line (headline · followers ·
  engagement as of the date it was read · categories), a note when the fairness re-rank moved
  the creator up, the flag text when there is one, and "Why ranked Nth".
- **Paging:** ten rows a page, "Showing 1–10 of 70 · 2 selected", Previous / Next.
- **Side cards:** This list, in numbers (in reach, passed, budget, "See the N left out");
  Shortlist (chosen creators, total at their card rates, share of the budget, Invite selected);
  Saved exactly as ranked (the versions the list was built with, link to the approval step).

### E02 · Why this creator

- **Header:** "Why they're ranked Nth" with the match, then name · city · followers · the date
  the list was built. Previous / Next walk the ranked list.
- **In a sentence:** the grounded explanation with its "numbers checked" line; a template
  sentence is labelled as such.
- **The evidence it was built from:** one line per stored evidence row, grouped as Audience,
  Topics, Budget, Profile and Flag, each with where it came from. Audience lines carry the date
  the numbers were read; the date turns amber when it is older than 30 days.
- **The two sides, separately:** the parts of each side's score as bars, and a note explaining
  why the match leans to the lower side.
- **Side:** "Why not just the average?" (a table of this creator and, when there is one, the
  creator a plain average flatters most), "If a number does not check out", and the actions
  (Invite, Add to / Remove from shortlist, Open full profile).

### E03 · Creators left out

- **Stats:** in reach, left out (and its share), reasons (one creator can fail several rules),
  ranked (of those who passed).
- **By rule:** one row per rule with its count, a bar, and what would change it. "Open below"
  lists that rule's creators; the rule that removed the most is open to begin with.
- **The rule's creators:** name (links to E04), languages, followers and the stored detail,
  eight at a time. The API returns at most 500 rows over all rules; when a rule has more than
  were returned the card says so.
- **Side:** Why we show this, What we keep, Names, carefully.

### E04 · Creator profile (brand view)

- **Top:** breadcrumb, "Why ranked Nth", Shortlist toggle, Invite.
- **Identity:** name with Verified or Self-reported, a flag badge when the pair was flagged,
  handle · city · languages · reply time, headline, the match for this campaign, connected
  platforms.
- **Stats:** followers (with the source and date), median views, engagement, posts in 30 days.
- **What they actually make:** topic shares read from their posts, category and topic chips,
  formats, and how closely the brief matches.
- **Recent work:** date, platform, type, Organic / Sponsored, caption, views and likes.
- **Their rules:** collaboration types, values statement, the brief's own must-haves.
- **Side:** Rate card by platform with bundles and "Your bundle" against the cap; availability
  (open dates, whether the campaign window is clear, capacity, reply time); Not visible to you.
- Opened without `campaign_id`, the page shows no match and offers "Invite to a campaign"
  (pick a published campaign, then the single-invitation card).

### E05 · Invite the shortlist

- **Who, and how much:** per creator the deliverables, their card total, the offer (editable,
  starts at the card total) and a badge: At card, −N %, +N %, over your cap, Sent, or Already
  has an open proposal. "Add creator" goes back to the ranked list.
- **Warnings:** an offer over the cap blocks sending; an offer below the card shows a nudge
  with "Offer their card rate".
- **Message:** one tab per creator, the draft and where it came from (AI-assisted, Template,
  Workflow), a character count, a soft nudge while the draft is untouched, and Regenerate (for
  the open tab only).
- **Send:** how many invitations, the share of the budget, "Send N invitations", and what each
  invitation creates.

### Approval step

Run the workflow → status, versions and guideline passages read → the shortlist with the
explanation per creator → Approve and draft / Reject → Send the drafted invitations. Nothing is
drafted before approval and nothing is sent without the brand pressing Send.

## 4. Navigation map

| From | Control | To |
|---|---|---|
| Menu | Discover | Discover landing → E01 of the latest live campaign (or the empty state) |
| Discover landing (empty) | New campaign / All campaigns | D07 `/campaigns/new` / D06 `/campaigns` |
| D06 / D09 / campaign detail | "Discover creators", "Left out" | E01 / E03 |
| Every screen | Breadcrumb: Campaigns | D06 `/campaigns` |
| Every screen | Breadcrumb: campaign title | Campaign detail `/campaigns/:id` |
| E02–E05, approval | Breadcrumb: Discover | E01 |
| E01 | "see who and why", "See the N left out" | E03 |
| E01 | Creator name (row or shortlist card) | E04 with `campaign_id` |
| E01 | "Why ranked Nth" | E02 |
| E01 | Invite selected (N) (header and shortlist card) | E05 with the shortlisted creators |
| E01 | "Run the AI workflow instead" | Approval step |
| E01 (not ready) | Back to the brief | D08 `/campaigns/:id/review` |
| E02 | Previous / Next | E02 of the neighbouring creator |
| E02 | Invite name | E05 with that creator |
| E02 | Open full profile | E04 |
| E02 (creator not in the ranking) | Back to the ranked list | E01 |
| E03 | Edit requirements | D08 `/campaigns/:id/review` |
| E03 | Back to ranked list | E01 |
| E03 | Creator name | E04 with `campaign_id` |
| E04 | Why ranked Nth | E02 |
| E04 | Invite | E05 with that creator |
| E04 (no campaign) | Breadcrumb: Discover | Discover landing |
| E05 | Back to list, Add creator | E01 |
| E05 | Creator name | E04 |
| E05 | Send N invitations (all succeed) | E06 `/proposals` |
| E05 | Open proposals | E06 `/proposals` |
| Approval | Back to the ranked list | E01 |
| Approval | Creator name | E04 |
| Approval | Open proposals (after sending) | E06 `/proposals` |

In the brand menu, "Discover" is highlighted on all of these pages and "Campaigns" is not
(`isDiscovery` in `src/app/paths.ts`).

## 5. Business rules

- **Ranking belongs to a published, confirmed campaign.** The API answers 409 until then; E01
  shows "This campaign is not ready to rank" with a link to the brief.
- **The list is read from stored rows.** "Run again" re-runs the pipeline and replaces them;
  filters, sorting and paging never re-score.
- **Counts are people, not reasons.** "In reach" is the number of creators with a current
  profile vector, "left out" the creators a must-have removed, "reasons" the exclusion rows
  (one creator can fail several rules). A review flag is not an exclusion.
- **Fairness.** When the campaign's shortlist rules ask for the fairness re-rank, the stored
  rank already includes it. Switching it off on E01 sorts by relevance alone without calling
  the API; a creator the re-rank lifted carries a note with the place they would otherwise
  have. Without the re-rank the switch is disabled and says why.
- **Price shown.** The card total for the campaign's deliverables. When one deliverable has no
  rate on the card, the list shows "from ₹X" (the cheapest matching rate) and says the card
  does not cover every deliverable. The budget rule itself reads the cheapest matching rate
  (see `docs/matching/`), so a creator can pass the rule and still show a card total over the
  cap.
- **Flags rather than exclusions.** A flagged creator stays on the list with the rule's text;
  "Hide flagged" removes them from view only.
- **A creator who blocked the brand is counted, never named.** The exclusions API leaves those
  rows out of the named list and the screen offers no list for that rule.
- **What the brand cannot see.** The minimum acceptable rate, blocked brands and contact
  details are never sent to the browser; E04 says so.
- **Capacity.** When a creator's active collaborations reach their monthly limit, Invite on E04
  is disabled and the reason is shown.
- **Offers.** An offer above the cap cannot be sent. An offer below the card is allowed and
  shown as a choice. A creator who already has an open proposal for the campaign is shown but
  not invited again.
- **Human approval.** Invitations are sent only when the brand presses Send (E05) or approves
  and then sends (approval step). The workflow never sends by itself.
- **Each invitation is a proposal** started by the brand, with the amount, the message and the
  score it came from (`match_score_id`), exactly like a creator applying.

## 6. States handled

| Screen | State | What the user sees |
|---|---|---|
| E01 | Loading | Skeleton rows |
| E01 | Scoring in progress ("Run again" pressed, or `discovery_running` on the campaign) | A notice with a spinner; skeleton rows when there is no list yet |
| E01 | Requirements not confirmed / not published (409) | Empty state with "Back to the brief" |
| E01 | Nothing ranked yet | Empty state with "Find creators" |
| E01 | No results after filters | "No creator on this list matches these filters" with Clear filters |
| E01 | A creator's profile was withdrawn after scoring | The row stays, greyed, labelled "No longer listed", without links |
| E01 | "Run again" failed | A red alert with the reason |
| E01 | Engagement date unknown | "4.3 % engagement" without "as of" |
| E02 | Explanation fell back to the template | "Template" badge instead of "AI, checked" |
| E02 | Evidence older than 30 days | The read date in amber |
| E02 | No flags | No Flag row |
| E02 | Creator not in the stored ranking | Message with a link back to the list |
| E03 | No exclusions | The card says nobody was left out |
| E03 | More rows than the API returned | "Showing the first N of M" |
| E03 | Blocked-brand rule | Counted in the table, no list |
| E04 | Self-reported numbers | "Self-reported" badge instead of "Verified" |
| E04 | At capacity | Invite disabled with the reason |
| E04 | No clusters / posts / rates / dates / values | A plain line for each |
| E04 | Many open date ranges | Back-to-back ranges joined; three shown, "Show all N" |
| E04 | Campaign window against open dates | clear (green), partly open (amber), not open (red) |
| E05 | No creators in the URL | Empty state with a link to the ranked list |
| E05 | Offer above the cap | Row badge, red alert, Send disabled |
| E05 | Offer below the card | Amber nudge with "Offer their card rate" |
| E05 | Draft untouched | A soft nudge under the editor |
| E05 | Already has an open proposal | Row locked; when that is every row, "Nothing to send" |
| E05 | A send failed for one creator | The others are sent; the failure is listed by name and the page stays |
| Approval | Workflow could not start / stopped | A red alert with the reason |
| Discover landing | No live campaign | Empty state with New campaign and All campaigns |

Every page shows `ErrorScreen` with a retry when its main request fails.

## 7. Running and testing it locally

1. Start the API and the frontend as described in the root `README.md` (frontend on
   `http://localhost:5173`, API on `http://localhost:8001/api/v1`).
2. Sign in as a brand with a published campaign that has stored scores, for example
   `aman.thakur@example.com` (campaign `13c7ef0c-9da3-53e7-8840-a21fdc66be6e`).
3. Open **Discover** in the menu. Walk: tick two creators → open one (E04) → Why ranked (E02)
   → back → Invite selected (E05) → change an amount above the cap (Send is blocked) → set a
   valid amount → Send → the proposals inbox opens.
4. Open "see who and why" (E03), open a rule, open a creator, use Edit requirements.

Automated checks:

```bash
# Backend (from backend/)
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/Scripts/python -m pytest -q -p no:cacheprovider \
  tests/unit/test_discovery_list_figures.py tests/unit/test_discovery_service.py
.venv/Scripts/python -m ruff check app/services/discovery.py app/services/invite_drafts.py \
  app/repositories/match_repo.py app/schemas/recommendation.py

# Frontend (from frontend/)
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/pages/dashboard/campaigns/discovery src/pages/dashboard/creators --max-warnings 0
```

`tests/unit/test_discovery_list_figures.py` covers: a stored read counts creators like the run
that produced it; the card total per row; the as-of date and quote of rows stored before those
were kept on the score; a blocked-brand creator is counted and not named; a re-run keeps a
proposal linked to the pair's new score; draft messages name deliverables in words.

## 8. Known gaps and decisions to confirm

| # | Gap or decision | Why |
|---|---|---|
| 1 | Routes are `/campaigns/:id/recommendations…`, the mockup says `/campaigns/:id/discover…`; E04 uses `?campaign_id=`, the mockup `?campaign=`. | Existing links and tests use these URLs. Renaming is a one-line change per path in `paths.ts` and `navigation.tsx` if wanted. |
| 2 | The shortlist is kept in the browser (`localStorage`), not on the server. | There is no shortlist table or endpoint. It does not follow the brand to another device. |
| 3 | E01 has no "More" filters, no "dismissed creators are hidden" rows and no "added back from the left-out list" rows. | The API has no dismiss or add-back action. |
| 4 | E01 loads the best 75 creators and pages them in the browser. | The API takes `top_k` and has no page parameter; the mockup's "best 200" is the same idea with a larger number. |
| 5 | E03 has no "Preview" of a rule change, no "would rank ~8th" column and no "Add English, search again" button. | There are no counterfactual counts and no one-click requirement edit in the API. The screen says what would change each rule, links to Edit requirements, and the list is re-run from E01. |
| 6 | E02's evidence lines do not show "top 19 % of … creators" or a share of posts per topic. | Percentile and per-topic shares are not stored as evidence. Topic shares are shown on E04. |
| 7 | E02's two sides are named "Fit for you" / "Fit for *creator*", with the parts the score really has (overall fit, topics, reach, budget, engagement; pay, deal type, shared values, their categories, audience, workload). | These are the stored components; the mockup's three parts per side were illustrative. |
| 8 | E04 does not show a "Competitor · 67 d" tag on a post, saves per post, or "top N %" under engagement. | Not in the public creator view. |
| 9 | E04 shows the creator's values statement and collaboration types, not rule chips such as "No medical claims". | Creator content rules are not a structured field. |
| 10 | "Floor above cap" is not shown on E04 or E05 ("budget below her floor", "offer below her private floor"). | The API does not return a yes/no for the floor to the brand. The floor itself must stay hidden, so this needs a server-side flag. |
| 11 | E05 has no "Invitation valid for" and no "Save as draft". | Proposals have no expiry and invitations have no draft state. |
| 12 | E05's message limit is 2,000 characters (mockup: 1,000). | 2,000 is what the API accepts. |
| 13 | E05 does not show "creators offered their rate accept 3× more often" as a number. | No historical acceptance figure is available; the nudge is worded without one. |
| 14 | The approval step has no mockup page. | Kept as built, with the flow's breadcrumb, creator links and percentage match. Decide whether it stays reachable from E01 ("Run the AI workflow instead"). |
| 15 | A creator can pass the budget rule and still show a card total over the cap. | The rule reads the cheapest matching rate, the screens show the total for all deliverables. Decide whether the rule should read the total. |
| 16 | `/dashboard/creators` (the list without a campaign) is still a placeholder. | Out of scope; E04 without a campaign links back to Discover instead. |

## 9. Backend changes of this pass

All need the API to be restarted to take effect.

| File | Change |
|---|---|
| `app/services/discovery.py` | `recommendations()`: a stored read now counts in-reach and left-out **creators** the same way the run and E03 do (it used to add up exclusion reasons and call the scored rows "eligible"); each row carries `bundle_total` (card total for the campaign's deliverables); `as_of` and `quote` fall back to what older rows kept (`metric_age_days` with `computed_at`, and the budget evidence line). `exclusions()`: rows of the blocked-brand rule are left out of the named list. |
| `app/schemas/recommendation.py` | `CreatorCardOut.bundle_total` (optional, so older clients are unaffected). |
| `app/services/invite_drafts.py` | Draft messages name deliverables in words ("Instagram reel"), not codes (`INSTAGRAM_REEL`). |
| `app/repositories/match_repo.py` | `replace_scores` / `replace_creator_scores`: proposals that point at a score being replaced are moved to the new score of the same pair. Before this, "Run again" failed on Postgres with a foreign-key error once any invitation had been sent from the list. |
| `tests/unit/test_discovery_list_figures.py` | New tests for the above. |

Until the restart the screens still work: the price column shows "no card rate for these
deliverables", the engagement line has no date, and the header counts use the older figures.

---

## A. File inventory

**Frontend pages** (`frontend/src/pages/dashboard/`)

| File | Role |
|---|---|
| `campaigns/discovery/CampaignRecommendationsPage.tsx` + `.module.scss` | E01 Ranked list |
| `campaigns/discovery/WhyCreatorPage.tsx` + `.module.scss` | E02 Why this creator |
| `campaigns/discovery/ExcludedCreatorsPage.tsx` + `.module.scss` | E03 Creators left out |
| `creators/CreatorProfilePage.tsx` + `.module.scss` | E04 Creator profile (brand view) |
| `campaigns/discovery/InvitePage.tsx` + `.module.scss` | E05 Invite the shortlist |
| `campaigns/discovery/ApprovalPage.tsx` + `.module.scss` | Approval step of the match workflow |
| `recommendations/RecommendationsPage.tsx` | Discover menu landing |

**Shared in the flow** (`frontend/src/pages/dashboard/campaigns/discovery/`)

| File | Role |
|---|---|
| `Breadcrumb.tsx` | The trail above each title |
| `DualScore.tsx` | Two-sided bars and the match badge |
| `ExplanationCard.tsx` | The checked sentence (E02, B12) |
| `OfferCard.tsx` | A single invitation, used on E04 without a campaign |
| `ScorePill.tsx` | A labelled score chip |
| `format.ts` | Number, date and code formatters |
| `useShortlist.ts` | The shortlist of one campaign, kept in the browser |

**Services and shared code**

| File | Role |
|---|---|
| `frontend/src/services/Recommendations/recommendationService.ts`, `types.ts` | Ranking, exclusions, explanation, invite drafts, workflow |
| `frontend/src/services/Creators/creatorService.ts` | `publicView` for E04 |
| `frontend/src/services/Proposals/proposalService.ts` | `invite`, `inviteFromDrafts` |
| `frontend/src/services/Campaigns/campaignService.ts` | Campaign title, cap, budget, dates |
| `frontend/src/features/creators/cardTotal.ts` | Card total on E04 (mirrors the server's `card_total`) |
| `frontend/src/app/paths.ts`, `navigation.tsx` | URLs and routes |
| `frontend/src/i18n/en.ts` | `discovery`, `invite`, `creatorView`, `approval`, `explanation`, `discoverLanding` |

**Backend**

| File | Role |
|---|---|
| `backend/app/api/v1/endpoints/recommendations.py` | Routes for ranking, exclusions, explanation, invite drafts |
| `backend/app/services/discovery.py` | The pipeline and the stored reads |
| `backend/app/services/invite_drafts.py` | E05 rows, card total and draft message |
| `backend/app/services/explanation.py` | The grounded explanation |
| `backend/app/services/creator.py` (`public_view`) | E04 |
| `backend/app/services/proposal.py` (`invite`, `invitations_from_drafts`) | Invitations |
| `backend/app/repositories/match_repo.py` | Scores, evidence, exclusions |
| `backend/tests/unit/test_discovery_service.py`, `test_discovery_list_figures.py`, `test_creator_public_view.py` | Tests |

## B. Revision history

| Date | Change |
|---|---|
| 20 November 2026 | First version. E01–E05, the approval step and the Discover landing reviewed against the v8 mockup: rows restructured with paging and filters, one shortlist across the flow, plain-language evidence and score parts, counts and prices made consistent across screens, duplicate topic rows and long availability lists fixed on E04, over-cap offers blocked on E05, sending lands on the proposals inbox. Backend: consistent counts, `bundle_total`, fallbacks for older rows, blocked-brand privacy, re-run no longer blocked by sent invitations. |
