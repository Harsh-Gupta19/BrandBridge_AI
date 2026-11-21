# Creator, week to week (B10 → B16)

Implementation guide for what a published creator uses day to day: the home page, the
opportunity feed, one campaign up close, the brand behind it, managing the profile, blocking
dates and asking a brand's documents.

| | |
|---|---|
| **Status** | Built and aligned with the v8 mockup (flow 03, pages 22–29). Gaps are listed in §9. |
| **Branch** | `feature/discovery-scoring` |
| **Screens** | B10, B11, B12, B16, B13, B14, B15 from *BrandBridge_PostLogin_Screens_v8.pdf* |
| **Builds on** | Creator setup A03 → B09 (`docs/creator-setup/`), matching (`docs/matching/`) |
| **Hands over to** | C01 Apply and C02–C08 proposals / collaborations, the Wall, search |
| **Last updated** | 20 November 2026 |

---

## Contents

1. [What was built, in short](#1-what-was-built-in-short)
2. [Architecture](#2-architecture)
3. [Screens, routes and the calls they make](#3-screens-routes-and-the-calls-they-make)
4. [Navigation map](#4-navigation-map)
5. [Business rules](#5-business-rules)
6. [States handled](#6-states-handled)
7. [Running it locally](#7-running-it-locally)
8. [Testing and verification](#8-testing-and-verification)
9. [Known gaps and decisions to confirm](#9-known-gaps-and-decisions-to-confirm)
- [A. File inventory](#a-file-inventory)
- [B. Revision history](#b-revision-history)

### Words used in this guide

| Term | Meaning |
|---|---|
| **Feed** | The campaigns a creator is eligible for and fits well enough, best for them first (`match_scores`, direction creator → brand). |
| **Match** | The reciprocal score of a creator and a campaign: both sides have to fit, so it sits closer to the lower of "for you" and "for them". |
| **Left out** | Published campaigns one of the creator's own hard limits removed before any scoring (floor, places, platform, dates…). |
| **Card total** | What the creator's own rate card charges for the deliverables a brief asks for. |
| **Cap** | The most the brand pays one creator (`campaign_requirements.max_rate_inr`). |
| **Floor** | The creator's private minimum (`creator_preferences.min_rate_inr`). Only the creator sees it. |
| **Block** | A date range the creator marked unavailable (`creator_availability`, status `UNAVAILABLE`). |
| **Marks** | A creator's own "Saved" and "Not for me" marks on the feed. Kept in the browser (see §5.6). |

---

## 1. What was built, in short

Seven screens under `/dashboard/creator-portal`, all reading real data:

- **B10 Creator home** — what waits for a reply, what is in progress, the three best matches at
  the creator's own card price, profile health and this month's capacity.
- **B11 Opportunities** — the feed as cards (match, both sides, card against cap, the plain
  reason), tabs for All / Invited / Saved (and Not for me), platform and window filters, sort,
  and the card that counts what did not reach the creator and why.
- **B12 Campaign detail** — the brief word for word, the ask priced line by line, the rules
  the creator would agree to, why it suits them, what is worth weighing, the brand's track
  record, Apply / View application / Review invitation, and "Not for me".
- **B16 Brand page** — who the brand is, its open campaigns with the creator's match, products,
  the Wall, a track record from real deals, where to find them and whether their rules can be
  asked.
- **B13 My profile** — discoverable switch, preview as a brand, a summary of each setup section
  with Edit, connected accounts with their status, completeness and availability.
- **B14 Availability** — a two-month calendar, the ranges table, and what a new block would
  take out of the feed, shown before saving.
- **B15 Knowledge** — a conversation with one brand's uploaded documents: cited answers, the
  closest passages, or an honest "I don't know" with a drafted question for the application.

No new tables and no migration. One backend route was renamed (§2.3).

---

## 2. Architecture

### 2.1 Frontend

```text
app/navigation.tsx            routes "creator-portal/…" (lazy pages)
app/paths.ts                  paths.dashboard.creatorPortal / opportunities / opportunityDetail /
                              opportunityApply / brandView / opportunityKnowledge / knowledge /
                              myProfile / myProfileTab(tab) / myAvailability
pages/dashboard/creator-portal/   one page file + one .module.scss per screen
features/creators/cardTotal.ts    bundleTotal(): the card price of a brief's deliverables
features/creators/feedMarks.ts    useFeedMarks(): Saved and Not-for-me marks (localStorage)
services/Recommendations/         feed, left-out counts, explanation, brand view, knowledge query
services/Creators/                the creator's own profile (read, save)
services/Proposals/               proposals, collaboration board, apply context
services/Integrations/            disconnect an account
services/Wall/                    follow / unfollow a brand
```

Pages follow the house pattern: `useApi` for every request, `<PageLoader>` / `<Skeleton>` while
loading, `<ErrorScreen>` for real errors, strings in `i18n/en.ts`, styles in the co-located SCSS
module with theme tokens.

Shared pieces reused, not rebuilt: `DualScore` and `MatchBadge`
(`pages/dashboard/campaigns/discovery/DualScore.tsx`), `Breadcrumb`, `CompletenessBar`,
`PlatformIcon`, `MenuLanding`, the setup catalog labels (`features/creators/setup/catalog`).

### 2.2 The brand page and Knowledge are addressed by campaign

`/creator-portal/brands/:id` and `/creator-portal/opportunities/:id/knowledge` take a
**campaign id**. A creator always reaches a brand through one of its campaigns (the feed, a
search hit, a proposal), and the server uses that campaign to decide whether the creator may
ask the brand's documents. Search links a brand hit through one of its published campaigns
(`features/search/searchHits.ts`).

### 2.3 Backend route change: the feed moved to its own path

`GET /creators/me/opportunities` was defined twice: by the search module (main's suggestions
list, `OpportunityResponse`, needs the search encoder) and by the discovery module (the scored
feed, `OpportunitiesOut`). The search router is registered first, so the discovery handler was
never reached and every creator-portal screen that reads the feed got the search module's
answer (503 where the encoder is not installed).

The discovery feed is now **`GET /creators/me/opportunity-feed`**. Main's path, page and service
are untouched. `tests/unit/test_discovery_service.py` has a test that fails if the two routers
ever share a method and path again.

---

## 3. Screens, routes and the calls they make

| ID | Screen | Route | Page file | API calls |
|---|---|---|---|---|
| B10 | Creator home | `/dashboard/creator-portal` (`/dashboard/home` sends a creator here) | `CreatorPortalPage.tsx` | `GET /creators/me` · `GET /creators/me/opportunity-feed?top_k=50` · `GET /creators/me/opportunities-left-out` · `GET /proposals?box=all` · `GET /collaborations` |
| B11 | Opportunities | `/dashboard/creator-portal/opportunities` | `OpportunitiesPage.tsx`, `OpportunityRow.tsx` | `GET /creators/me/opportunity-feed?top_k=50` · `GET /creators/me/opportunities-left-out` · `GET /creators/me` · `GET /proposals?box=incoming` · Refresh: `POST /creators/me/opportunities/refresh?top_k=50` |
| B12 | Campaign detail | `/dashboard/creator-portal/opportunities/:id` | `OpportunityDetailPage.tsx` | `GET /creators/me/opportunities/{id}` · `GET /creators/me/opportunities/{id}/apply` · `GET /creators/me/opportunities/{id}/explanation` (only when the campaign is in the feed) · `GET /creators/me/opportunities/{id}/brand` · `GET /proposals?box=all` · `GET /creators/me` |
| B16 | Brand page | `/dashboard/creator-portal/brands/:id` | `BrandViewPage.tsx` | `GET /creators/me/opportunities/{id}/brand` · Follow: the Wall follow call (`wallService.follow`) |
| B13 | My profile | `/dashboard/creator-portal/profile` (`?tab=accounts\|profile\|rates\|values`) | `MyProfilePage.tsx` | `GET /creators/me` · `PUT /creators/{id}` (discoverable, publish) · `DELETE /integrations/{platform}/{account_id}` |
| B14 | Availability | `/dashboard/creator-portal/availability` | `AvailabilityPage.tsx` | `GET /creators/me` · `GET /creators/me/opportunity-feed?top_k=50` · `GET /collaborations` · Save: `PUT /creators/{id}` with `availability` |
| B15 | Knowledge | `/dashboard/creator-portal/opportunities/:id/knowledge` | `KnowledgePage.tsx` | `GET /creators/me/opportunities/{id}/brand` · `GET /creators/me/opportunity-feed?top_k=75` (brand switcher) · `GET /creators/me` · `POST /knowledge/query` |
| B15 | Knowledge, from the menu | `/dashboard/creator-portal/knowledge` | `KnowledgeIndexPage.tsx` | `GET /creators/me/opportunity-feed` · `GET /proposals?box=all` · `GET /creators/me/opportunities/{id}/brand` for up to 8 campaigns, then redirects |

The mockup's routes (`/home`, `/opportunities`, `/brands/{id}`, `/profile`, `/knowledge/:brandId`)
are the same screens under the app's `/dashboard/creator-portal` prefix.

---

## 4. Navigation map

Every link and button, from → to. Checked by opening each page (§8).

### B10 Creator home

| Control | Goes to |
|---|---|
| Browse opportunities, All opportunities | B11 `/creator-portal/opportunities` |
| All proposals | C03 `/dashboard/proposals` |
| Review / Open on a waiting row | C02/C04 `/dashboard/proposals/{id}` |
| Open on a top match | B12 `/creator-portal/opportunities/{campaignId}` |
| "Invited you" on a top match | the invitation, `/dashboard/proposals/{id}` |
| Open on an in-progress row | `/dashboard/collaborations/{id}` |
| Reconnect (health row) | B13 on the Accounts tab, `/creator-portal/profile?tab=accounts` |
| Connect Bluesky (or another missing platform) | the connect dialog, `/dashboard/setup/creator/accounts/connect/{platform}` |
| Edit availability | B14 |
| Continue setup (unpublished) | `/dashboard/setup/creator` |

### B11 Opportunities

| Control | Goes to |
|---|---|
| Campaign title, Open | B12 |
| Save / Saved | stays; the card joins or leaves the Saved tab |
| Put back (Not for me tab) | stays; the card returns to the feed |
| See why | scrolls to the "Why N didn't reach you" card (`#left-out`) |
| Review my floor | B13 on the Rates & availability tab (`?tab=rates`); "Review my limits" → B13 when the floor is not among the reasons |
| Refresh | recomputes the feed and reloads both lists |
| Finish setup (locked) | `/dashboard/setup/creator` |

### B12 Campaign detail

| Control | Goes to |
|---|---|
| Breadcrumb "Opportunities" | B11 |
| Apply | C01 `/creator-portal/opportunities/{id}/apply` |
| View application (already applied) | `/dashboard/proposals/{open_proposal_id}` |
| Review invitation (invited) | `/dashboard/proposals/{open_proposal_id}` |
| Not for me | reason picker → the campaign is hidden → back to B11 |
| Put back in my feed | stays; removes the hidden mark |
| Ask about their rules | B15 for this campaign's brand |
| Brand page | B16 |
| See why on Opportunities (campaign not in the feed) | B11 `#left-out` |
| Back to opportunities (campaign not available) | B11 |

### B16 Brand page

| Control | Goes to |
|---|---|
| Breadcrumb "Opportunities" | B11 |
| Website, a connected account | the brand's site / profile, new tab |
| Follow / Following | stays; follows or unfollows on the Wall |
| See open campaigns | scrolls to the campaigns table |
| Open (a matched campaign) | B12 |
| Why (a campaign the creator is not eligible for) | B11 `#left-out` |
| A Wall post | `/dashboard/wall/{postId}` |
| Ask about their rules | B15 (shown only when the creator matches one of the brand's campaigns) |
| Back to opportunities (brand not taking creators) | B11 |

### B13 My profile

| Control | Goes to |
|---|---|
| Discoverable switch | stays; saves `is_discoverable` at once |
| Publish (unpublished, ready) / Finish setup to publish | publishes / `/dashboard/setup/creator` |
| Preview as a brand | E04 `/dashboard/creators/{myId}` |
| Tabs | stay; the tab is kept in the URL (`?tab=`) |
| Edit on About you / What you create / Rates / Values | the setup step: `…/profile/basics`, `…/profile/content`, `…/rates`, `…/values` |
| Completeness rows | the same setup steps (`…/accounts` for Connect) |
| Sync now / Reconnect, Connect {platform} | the connect dialog for that platform |
| Disconnect | confirm dialog → `DELETE /integrations/{platform}/{id}` |
| Edit (Availability card) | B14 |

### B14 Availability

| Control | Goes to |
|---|---|
| Breadcrumb "My profile", Cancel | B13 |
| Save availability | saves, toast, stays |
| Calendar days, Add a range, delete, Show past ranges | stay |

### B15 Knowledge

| Control | Goes to |
|---|---|
| Brand page | B16 |
| Switch brand | B15 for the chosen brand (another campaign id) |
| Open my application (after an "I don't know") | C01 Apply for this campaign, with the drafted question in the link state (`draftQuestion`) |
| Copy | copies the drafted question |
| Menu "Knowledge" | `KnowledgeIndexPage` → redirects to a brand (§5.7) or shows "No brand to ask yet" with a link to B11 |

---

## 5. Business rules

### 5.1 What is in the feed

The server decides (see `docs/matching/`): published campaigns, minus those one of the
creator's hard limits removes, minus those under the creator-side gate. The feed is computed
on first open and on Refresh. The page never re-ranks; its sorts ("Highest cap", "Starts
soonest") only reorder what the server returned.

### 5.2 Card total: one rule on every screen

`bundleTotal()` prices each deliverable at the cheapest offered rate-card row **of the same
content type** (`INSTAGRAM_REEL` → `REEL`), and returns nothing when one deliverable has no
price. This mirrors the server's `card_total` used by B12 and C01, so B10, B11, B12 and C01
show the same number for the same campaign. (Before, the frontend matched by format, which
priced a Post at the Story's rate because both live under "Post and Story".)

### 5.3 Invited, applied, closed

- **Invited** = an open proposal the brand started that waits on the creator. On B11 it is a
  badge and a tab; on B12 a banner with the offered amount and "Review invitation".
- **Applied** = the open proposal is the creator's own: Apply becomes "View application".
- **Closed** = the apply context answers 404 (not published): the page still shows what it
  has, with no Apply.
- A campaign that is **not in the feed** (reached from search, a brand page or a proposal)
  still opens: brief, ask and rules are shown, the match card says there is no match and links
  to the left-out reasons.
- A campaign neither the feed nor the open campaigns know shows "This campaign isn't
  available".

### 5.4 Profile health (B10)

- *Complete* is the server's completeness score.
- *Up to date* is the share of connected accounts whose numbers are under seven days old (the
  last sync, or the date of the stored numbers).
- A connection that ended or failed is the red row; one ending within seven days is amber.
  Both link to the Accounts tab of B13.

### 5.5 Availability (B14)

- Selecting a first and last day adds an unsaved "Blocked" range.
- Before saving, the page lists the feed campaigns whose dates fall inside the new block.
- A block that overlaps a signed collaboration cannot be saved.
- Ranges that have ended are ignored by matching and are folded away behind
  "Show N past ranges"; saving keeps them.
- Brands only ever see "unavailable"; notes are private.

### 5.6 Saved and "Not for me" are kept in the browser

The API has no saved or hidden campaigns. `useFeedMarks` keeps both lists in `localStorage`
under `brandbridge.feedMarks.{creatorId}`. They are a personal bookmark: they change nothing in
matching, no brand sees them, and they do not follow the creator to another device. The reason
picked for "Not for me" is shown on the card in the Not for me tab and on B12, and nowhere else.

### 5.7 Which brand "Knowledge" opens from the menu

Up to eight campaigns are looked at, the creator's own proposals first and then the best of the
feed. The first whose brand has a document that finished reading wins; if none has, the first
brand opens and its page says nothing is uploaded yet. A brand's documents can be asked only
when the creator matches one of its campaigns (the server's `ask_campaign_id`).

### 5.8 Privacy

The brand page never returns the brand's contact name, e-mail or GSTIN. The creator's floor
and availability notes are shown to the creator only.

---

## 6. States handled

| Screen | State | What shows |
|---|---|---|
| B10 | Unpublished / no profile | Empty state with the completeness bar and "Continue setup" |
| B10 | Nothing waiting | "You're all caught up" |
| B10 | Connection expired / failed / ending | red or amber health row with Reconnect |
| B10 | Feed unavailable or still computing | the rest of the page works; the matches card says so |
| B11 | Unpublished (feed answers 404 / 409) | locked Empty state with "Finish setup" |
| B11 | Loading | three skeleton cards |
| B11 | No eligible campaigns | Empty state, with the left-out card beside it |
| B11 | A tab or filter with nothing | Empty state with "Show all campaigns" |
| B12 | Already applied | "You applied" badge, note, "View application" |
| B12 | Invited | banner with the brand's offer, "Review invitation" |
| B12 | Campaign closed | "Not taking applications", no Apply |
| B12 | Not in my feed | no match; link to the left-out reasons |
| B12 | Not available at all | Empty state with "Back to opportunities" |
| B12 | Put aside | note with the reason and "Put back in my feed" |
| B16 | No completed deals | "No completed collaborations yet", "Not enough data yet" per line |
| B16 | No open campaigns | "Follow them to hear about the next one" |
| B16 | Brand unpublished (404) | "This brand isn't taking creators yet" with a way back |
| B16 | Rules locked (not matched) | lock icon, no Ask button |
| B16 | No logo, or the logo fails to load | the brand's initials |
| B13 | Unpublished | Publish button (or "Finish setup to publish") instead of the switch |
| B13 | Connection expiring / expired / sync failed | badge and note on the account, Reconnect as the main button |
| B14 | No upcoming ranges | "open by default" |
| B14 | Overlap with signed work | alert; Save is blocked |
| B14 | Range in the past | marked "Past · ignored", folded away |
| B15 | Brand has no documents | Empty state |
| B15 | Document still being read | "Processing" badge |
| B15 | Answering | skeleton lines |
| B15 | Not matched | lock note; the question box is disabled |

---

## 7. Running it locally

1. Start the API and the frontend as in the root `README.md` (API on `:8001`, frontend on
   `:5173`). **Restart the API after pulling this change**: the feed moved to
   `/creators/me/opportunity-feed` (§2.3) and the running process only learns it on restart.
2. Sign in as a published creator, e.g. `kabita@example.com` / `Test@12345`.
3. Home opens at `/dashboard/creator-portal`; the menu has Opportunities, Knowledge and
   My profile.

---

## 8. Testing and verification

- Backend: `tests/unit/test_discovery_service.py` (feed over the new path, the route-collision
  guard). Run from `backend/`:
  `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/Scripts/python -m pytest -q -p no:cacheprovider tests/unit/test_discovery_service.py`
- Frontend: `npx tsc -p tsconfig.app.json --noEmit` and `npx eslint` on the files in appendix A.
- By hand, as `kabita@example.com`, on 20 November 2026 (headless Edge, 1440 px): B10, B11
  (loaded, skeleton), B12 (in the feed, not in the feed, invited, not available), B16, B13 (overview
  and `?tab=accounts`), B14, B15 (brand with no documents). Until the API was restarted the feed
  call was answered from the refresh endpoint, which returns the same shape.

Not verified against live data, because the local database has none: a B15 conversation (no
brand in this database has an uploaded document), an expired or failed connection on
B10 / B13, and the unpublished states of B10 / B11 / B13 (the test creator is published).

---

## 9. Known gaps and decisions to confirm

| # | Gap | Why | Suggested next step |
|---|---|---|---|
| 1 | Saved and "Not for me" live in the browser only | No endpoint or table for them | Add `creator_campaign_marks` and move `useFeedMarks` to the API; the reason could then inform matching |
| 2 | B11 has no Category filter, and no one-line brief on the card | The feed item carries neither a category nor the brief text | Add both to `CampaignCard` in the feed response |
| 3 | B11 "Lowering your floor to ₹X would show you N more" is not shown | Needs a what-if count from the server | A small endpoint over the left-out rows |
| 4 | B10 "New matches this week" is shown as "Campaigns for you" (the whole feed) | Feed items carry no "first seen" date | Return `created_at` of the score row |
| 5 | B10 reply line shows the stated reply time, not the measured median | No reply-time figure for creators | Compute it from proposals, as the brand track record does |
| 6 | B10 "Invitations expire after 7 days" is not shown | Proposals do not expire | Decide whether they should |
| 7 | B10 in-progress rows show status and due date, not "Nothing needed from you today" | The board does not say whose move it is | Add `waiting_on` to the collaboration summary |
| 8 | B12 status badge has no "applications close {date}" | Campaigns have no closing date | Add one, or keep the window |
| 9 | B12 rules show "From their brief", not "Already one of your rules / New for you" | The creator's own rules are free text | Needs structured creator rules |
| 10 | B13 "Sync now" opens the connect dialog (which re-reads the account) | There is no sync endpoint | `POST /integrations/{platform}/{id}/sync` |
| 11 | B13 has no "Add a portfolio document" card | No creator document upload | Reuse the brand document upload for creators |
| 12 | B15 "Add to my application" opens Apply with the question in the link state; Apply does not read it yet | C01 belongs to the proposals flow | Read `location.state.draftQuestion` in `ApplyPage` and append it to the message |
| 13 | B16 and B15 are addressed by campaign id, not brand id | See §2.2 | A `/brands/{id}/public` endpoint if brand pages must open without a campaign |
| 14 | B16 breadcrumb is "Opportunities › Brand" from every entry point | The page does not know where the creator came from | Pass the origin in link state |

---

## A. File inventory

**Pages** (`frontend/src/pages/dashboard/creator-portal/`, each with its `.module.scss`)

| File | Screen |
|---|---|
| `CreatorPortalPage.tsx` | B10 |
| `OpportunitiesPage.tsx`, `OpportunityRow.tsx` | B11 |
| `OpportunityDetailPage.tsx` | B12 |
| `BrandViewPage.tsx` | B16 |
| `MyProfilePage.tsx` | B13 |
| `AvailabilityPage.tsx` | B14 |
| `KnowledgePage.tsx`, `KnowledgeIndexPage.tsx` | B15 |
| `ApplyPage.tsx` | C01 (proposals flow; linked from B12 and B15) |

**Shared frontend**

| File | What |
|---|---|
| `frontend/src/features/creators/cardTotal.ts` | `bundleTotal()` |
| `frontend/src/features/creators/feedMarks.ts` | `useFeedMarks()` |
| `frontend/src/services/Recommendations/recommendationService.ts`, `types.ts` | feed, left-out, explanation, brand view, knowledge |
| `frontend/src/app/paths.ts`, `navigation.tsx` | URLs and routes |
| `frontend/src/i18n/en.ts` | `creatorHome`, `opportunities`, `opportunityDetail`, `brandViewPage`, `myProfilePage`, `availabilityPage`, `knowledgePage`, `knowledgeLanding` |

**Backend**

| File | What |
|---|---|
| `backend/app/api/v1/endpoints/recommendations.py` | feed (`/creators/me/opportunity-feed`), refresh, one item, explanation, apply context, brand view, left-out |
| `backend/app/services/discovery.py`, `apply.py`, `brand_view.py`, `explanation.py`, `knowledge.py` | the business rules behind them |
| `backend/tests/unit/test_discovery_service.py` | feed and route-collision tests |

---

## B. Revision history

| Date | Change |
|---|---|
| 20 November 2026 | First version. Feed moved to `/creators/me/opportunity-feed` (it was hidden behind the search module's route). B10–B16 aligned with the v8 mockup: first-name greeting, real counts, health rows, Saved / Not for me, window filter, skeleton and locked states, invitation banner, track record on B12, campaigns outside the feed open instead of erroring, tabs in the URL on B13, past ranges folded on B14, Knowledge opens a brand with documents first. Card total now follows the server's rule. |
