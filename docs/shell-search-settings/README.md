# The shell, search, notifications and settings (v8 page 7, A04 → A07)

Implementation guide for everything reachable from the header on every signed-in screen: the
two-row shell with the role switcher and the per-role menu, universal search (the command
palette and the results page), notifications and account settings.

| | |
|---|---|
| **Status** | Frontend aligned with the v8 mockup; several A05 / A07 items wait on API data (§10) |
| **Branch** | `feature/discovery-scoring` |
| **Screens** | The shell (page 7), A04 Command palette, A05 Search results, A06 Notifications, A07 Account settings (pages 66–70 of *BrandBridge_PostLogin_Screens_v8.pdf*) |
| **Backend** | No new endpoint. Reads `GET /notifications`, `GET /search/grouped`, `GET /proposals`, `GET /creators/me`, `GET /brands/me` |
| **Builds on** | Creator setup (`docs/creator-setup/`), brand setup (`docs/brand-setup/`), main's ranked search (`docs/search/`) |
| **Last updated** | 20 November 2026 |

---

## Contents

1. [What was built, in short](#1-what-was-built-in-short)
2. [Architecture](#2-architecture)
3. [The shell](#3-the-shell)
4. [The menu per role and which item is highlighted](#4-the-menu-per-role-and-which-item-is-highlighted)
5. [Role switching](#5-role-switching)
6. [Screens, routes and the calls they make](#6-screens-routes-and-the-calls-they-make)
7. [Navigation map](#7-navigation-map)
8. [Business rules](#8-business-rules)
9. [States handled](#9-states-handled)
10. [Known gaps and decisions to confirm](#10-known-gaps-and-decisions-to-confirm)
11. [Running and testing it locally](#11-running-and-testing-it-locally)
- [A. File inventory](#a-file-inventory)
- [B. Revision history](#b-revision-history)

### Words used in this guide

| Term | Meaning |
|---|---|
| **Shell** | The signed-in frame around every dashboard page: the fixed two-row header and the page area (`DashboardLayout`). |
| **Active role** | The side a signed-in account is acting as: `CREATOR` or `BRAND`. Kept in the auth store and sent to the API as `X-Active-Role`. |
| **Dual-role account** | An account that holds both roles. It switches side from the header without signing in again. |
| **Inbox** | The answer of `GET /notifications`: a list derived on each request for the active role. There is no notifications table. |
| **Read mark** | "I have seen this notification." Kept in the browser only (`localStorage`). |
| **Hit** | One search result. Creators, campaigns, brands and products come from `GET /search/grouped`; proposals are the user's own, matched in the browser. |
| **Setup pill** | "Profile 45% complete" at the right end of the menu row, shown until the active role's profile is published. |

---

## 1. What was built, in short

- **One fixed header in two rows** (mockup page 7). Row 1: logo, role switcher, the search box in
  the centre, bell, the signed-in email, theme switch, Sign out. Row 2: the menu of the role in
  use, with count badges, and the setup pill at the right end.
- **Role switcher** with the profile behind each role: name, initials, and "BRAND · active · 45%
  set up". The button reads "Brand · Taj Hotels" for a brand and "Creator" for a creator, as in
  the mockup. Account settings and Sign out are in the same menu.
- **Badges that count what needs action**: Proposals and Collaborations show how many items wait
  on the user (the inbox's own counts).
- **The bell** has a dot while something is unread and opens the notification list from the
  mockup (All / Unread, Today / Earlier, unread first, Mark all as read, Notification settings,
  View all).
- **Command palette (A04)**: opens over the header box with Ctrl+K / ⌘K or a click, 560 px,
  grouped results, keyboard navigation, recent searches, jumps and actions. It now also finds
  the user's own proposals, and says who is searching ("Searching as Brand · Taj Hotels").
- **Search results (A05)**: tabs per type, filters built from the results, proposals as a type,
  and links that only exist where the role can open the page.
- **Notifications page (A06)**: the full list behind "View all", sharing rows and read marks
  with the bell.
- **Account settings (A07)**: opens on a section from a link (`#settings-notifications`), and
  the side menu marks the section in use.
- **A page that belongs to one role switches the role**: opening a creator page by link, URL or
  reload on a dual-role account in brand mode switches it to creator first (and the other way
  round), so the menu, the accent and the API header always match the page.
- **The role survives a reload**: the last role a dual-role account switched to is remembered.

Everything else on the four screens that the API has no data for is shown as "not available
yet" or left out, and listed in §10. No numbers are invented.

---

## 2. Architecture

```text
DashboardLayout (pages/dashboard)                       FastAPI
├─ useShellStatus (features/shell) ───────────────────► GET /creators/me, GET /brands/me   (profiles)
│    └─ useShellStore: profiles for search             GET /notifications                 (inbox)
├─ RoleSwitcher (components)        reads profiles
├─ CommandPalette (components) ───────────────────────► GET /search/grouped?q=&limit=5
│    └─ features/search/searchHits                     GET /proposals                     (own proposals)
├─ NotificationsBell (features/notifications)  reads the inbox, useReadMarks
├─ nav: navItemsFor(role) from app/paths.ts   badges from inbox.counts
└─ <Outlet/>  the page
     ├─ search/GlobalSearchPage   ────────────────────► GET /search/grouped?q=&limit=20, GET /proposals
     ├─ notifications/NotificationsPage ──────────────► GET /notifications
     └─ settings/SettingsPage ────────────────────────► GET /creators/me, GET /brands/me
```

- **Layers** are the project's usual ones: page → hook (`useApi`) → service → API. Nothing in
  this flow writes to the API.
- **Shared state** is three small zustand stores: the auth store (user, active role), the read
  marks (`features/notifications/readMarks.ts`) and what the header knows about the user's
  profiles (`features/shell/shellStore.ts`).
- **The role travels in a header.** `services/apiClient.ts` adds `X-Active-Role` to every
  request from the auth store; the server resolves the profile itself.

### How often the header calls the API

The header must stay cheap, so `useShellStatus` never calls on every navigation:

| Call | When |
|---|---|
| `GET /creators/me`, `GET /brands/me` | Once per held role when the shell mounts. Again only while the active role's profile is **not published**: when the user moves into or out of a setup page, or when the last read is over a minute old at a navigation. A published profile is not read again. |
| `GET /notifications` | When the shell mounts, on a role switch, and at a navigation when the last read is over a minute old. Opening the bell reads it again if the last read is over 15 seconds old. |

A profile read that fails (or is still loading) is treated as unknown: the switcher shows the
role without a name and the setup pill is hidden. The header never shows an error screen.

---

## 3. The shell

File: `frontend/src/pages/dashboard/DashboardLayout.tsx` (+ `.module.scss`).

| Part | Mockup | What the code does |
|---|---|---|
| Row 1 · left | Logo, then the role switcher | `BrandLogo` links to Home; `RoleSwitcher` (§5). |
| Row 1 · centre | Universal search, 560 px, always centred; ⌘K or a click opens the palette | `CommandPalette` renders the box and the dialog. The grid has two equal side columns while there is room; on a narrower screen the box gives up width first (down to 192 px) and nothing overlaps. Below 1024 px the box moves to its own line. |
| Row 1 · right | Bell with unread dot, the signed-in email, Sign out | `NotificationsBell`, the email (from 1280 px up), `ThemeToggle`, Sign out. The theme switch is not in the mockup; the project rule keeps it in the header. |
| Row 2 | Icon + label items filtered by role; badges count what needs action; setup progress at the right end until the profile is published | `navItemsFor(role)` (§4). A badge shows `inbox.counts.proposals` / `.collaborations` when above zero. The setup pill links to Home (the setup hub while unpublished). |

The setup pill reads:

| Profile of the active role | Pill |
|---|---|
| Not started (no profile row) | "Set up your profile" |
| Below the publish threshold | "Profile 45% complete" |
| At or above the threshold, not published | "Profile 100% complete" (the tooltip says it is ready to publish) |
| Published (`status = PUBLISHED`) | no pill |

The root element carries `data-role="CREATOR|BRAND"`. The accent of a role is coral for brand
and teal for creator (the switcher's dot and the profile initials).

---

## 4. The menu per role and which item is highlighted

Defined in `frontend/src/app/paths.ts` (`navItemsFor`, one list per role). Each item has an
`isActive(pathname)` rule because a section spans several URLs; the header uses that rule, not
the router's own match. Covered by `frontend/tests/shellNav.test.ts`.

### Creator

| Item | Opens | Highlighted on |
|---|---|---|
| Home | `/dashboard/home` | Home, Creator home (`/dashboard/creator-portal`), every creator setup page |
| Opportunities | `/dashboard/creator-portal/opportunities` | The feed, a campaign, Apply, a brand page (`…/brands/{id}`) |
| Proposals (badge) | `/dashboard/proposals` | The list and a proposal thread |
| Collaborations (badge) | `/dashboard/collaborations` | The board and a collaboration workspace |
| Knowledge | `/dashboard/creator-portal/knowledge` | The menu page and a campaign's `…/knowledge` |
| Wall | `/dashboard/wall` | The feed, a thread, My Wall activity |
| My profile | `/dashboard/creator-portal/profile` | My profile and Availability |

### Brand

| Item | Opens | Highlighted on |
|---|---|---|
| Home | `/dashboard/home` | Home, Brand home (`/dashboard/brand-portal`), brand setup except Company and Products |
| Campaigns | `/dashboard/campaigns` | The list, a campaign, the new-campaign steps (describe, review, discovery), results |
| Discover | `/dashboard/recommendations` | A campaign's ranked list, why-ranked, left out, approval, invite; the creator list and a creator's page |
| Proposals (badge) | `/dashboard/proposals` | The list and a proposal thread |
| Collaborations (badge) | `/dashboard/collaborations` | The board and a collaboration workspace |
| Knowledge | `/dashboard/setup/brand/products` | Products & guidelines |
| Wall | `/dashboard/wall` | The feed, a thread, My Wall activity |
| Brand profile | `/dashboard/setup/brand/company` | Company details |

Search, Notifications and Account settings are reached from the header, so no menu item is
highlighted there.

"Discover" opens the ranked list of the brand's most recently updated published campaign, or a
landing that says how to get one (`recommendations/RecommendationsPage`, `MenuLanding`).
"Knowledge" for a creator opens the first brand in the feed or a landing
(`creator-portal/KnowledgeIndexPage`).

---

## 5. Role switching

File: `frontend/src/components/RoleSwitcher.tsx`.

- The menu lists the roles the account holds. Each row shows the profile's initials (coral
  square for the brand, teal circle for the creator), its name, and a status line: the role,
  "active" for the one in use, then "not started", "45% set up" or "published".
- Picking the other role sets the active role and opens **Home**. The page on screen may not
  exist for the other role, so the switch always starts from the other side's home. Nothing is
  asked again: the same session continues.
- After the switch the menu, the accent, the inbox (bell and badges), the palette's scope and
  every list that reads `X-Active-Role` belong to the new role.
- **A page of one role opened in the other role.** `roleForPath` (in `paths.ts`) names the role
  a URL belongs to: creator portal, creator setup and `/dashboard/opportunities` are creator
  pages; brand portal, brand setup, `/dashboard/campaigns…` and `/dashboard/recommendations` are
  brand pages; everything else is shared. When a dual-role account opens such a page in the
  other role (a link, a typed URL, a reload), the shell switches the role before the page
  renders. It checks once per URL, so a switch made in the header is never undone.
- **Reload.** The last role picked in the switcher is remembered in `localStorage`
  (`brandbridge.activeRole`) and restored at sign-in and on reload, if the account still holds
  it. It is a display preference, not a credential.
- A single-role account sees the same menu with its one profile.
- "Add another role" is shown disabled: "both held" for a dual-role account, "not available
  yet" otherwise. No API adds a role to an existing account.
- "Account settings" opens A07; "Sign out" ends the session.

---

## 6. Screens, routes and the calls they make

| Screen | Route | Page / component | API calls |
|---|---|---|---|
| Shell | every `/dashboard/…` page | `pages/dashboard/DashboardLayout.tsx` | `GET /creators/me`, `GET /brands/me` (per held role), `GET /notifications` (§2) |
| A04 Command palette | any page, Ctrl+K / ⌘K or the header box | `components/CommandPalette.tsx` | `GET /search/grouped?q=&limit=5` (200 ms after typing stops, from 2 letters); `GET /proposals` once each time it opens |
| A05 Search results | `/dashboard/search?q=` | `pages/dashboard/search/GlobalSearchPage.tsx` | `GET /search/grouped?q=&limit=20`; `GET /proposals` |
| A06 Notifications · bell | any page | `features/notifications/NotificationsBell.tsx` | none of its own: the shell's inbox |
| A06 Notifications · page | `/dashboard/notifications` | `pages/dashboard/notifications/NotificationsPage.tsx` | `GET /notifications` |
| A07 Account settings | `/dashboard/settings` (`#settings-…` opens a section) | `pages/dashboard/settings/SettingsPage.tsx` | `GET /creators/me`, `GET /brands/me` (per held role) |

### A04 · Command palette

- Empty box: recent searches (this browser), "Jump to" (the role's menu, then Notifications and
  Account settings) and "Actions" (creator: Edit rate card, Block dates; brand: New campaign).
- Typing two letters or more searches. Groups, in the role's order: for a creator Campaigns,
  Brands, Proposals, Products (a creator does not search other creators); for a brand Creators,
  Campaigns, Proposals, Brands, Products. Then the jumps and actions whose label contains the
  text.
- A hit shows a "Name" badge when the words matched its name, or the similarity as a
  percentage when it matched by meaning; a proposal shows its status.
- ↑ ↓ move, ↵ opens, esc closes. "See all results for …" (or ↵ with nothing selected) opens A05.
- Hits with no page the role can open are left out of the palette (§8).

### A05 · Search results

- The query, tab, filters and sort live in the URL (`q`, `types`, `category`, `platform`,
  `match`, `sort`), so a search can be shared and Back works.
- Tabs: All and one per type with its count. Filters (left column): Type, Match (name /
  similar in meaning), Category and Platform, each built from what the results carry, with
  counts. "Clear filters" appears when any filter is on.
- Each row: type icon, title, type badge, subtitle, categories and platforms, how it matched,
  and the button that opens it. A row the role cannot open says so instead of linking.
- "Sort: Best match" puts results that matched by name before those that only mean the same,
  whatever their type; "Name A–Z" sorts by title.
- "Show N more" reveals the next 8 rows of what was already fetched (up to 20 per type).

### A06 · Notifications

- The inbox is derived on the server (`backend/app/services/notifications.py`) from proposals
  waiting on the user, collaborations needing an action, Wall activity on the user's posts and,
  for creators, the top campaigns of the opportunity feed not yet proposed on.
- The bell lists up to 6, unread first, grouped Today / Earlier; a row that waits on the user
  shows its next step as a button ("Review", "Review agreement", …).
- The page shows everything, with a tab per category (Proposals, Collaborations, Wall, and
  Opportunities for creators) besides All and Unread.
- Opening a row marks it read. "Mark all as read" marks everything in view.

### A07 · Account settings

Sections: Sign-in, Roles on this account, Notifications, Connected accounts, Appearance,
Privacy & data, Danger zone. What works today: the email shown, Sign out, the roles table with
each profile's name, published state and completeness, "Switch to" the other role, "Manage"
(to the profile), the connected accounts of each profile with their state, and the theme. The
rest is drawn disabled with "Not available yet" (§10).

---

## 7. Navigation map

### Header (every page)

| From | To |
|---|---|
| Logo | `/dashboard/home` |
| Role switcher → a role | switches the role, then `/dashboard/home` |
| Role switcher → Account settings | `/dashboard/settings` |
| Role switcher → Sign out | signs out → `/login` |
| Search box / Ctrl+K | opens the palette (no navigation) |
| Bell | opens the list (no navigation) |
| Bell → a notification | its object (table below), and marks it read |
| Bell → Notification settings | `/dashboard/settings#settings-notifications` |
| Bell → View all | `/dashboard/notifications` |
| Menu item | §4 |
| Setup pill | `/dashboard/home` |
| Sign out | signs out → `/login` |

`/dashboard/home` shows the setup hub until the active role's profile is published, then sends
the creator to `/dashboard/creator-portal` and the brand to `/dashboard/brand-portal`
(`home/HomeRoute.tsx`).

### Where a notification opens

| Kind | Target |
|---|---|
| Proposal waiting on me | `/dashboard/proposals/{id}` |
| Agreement to approve, content to review, payment to record | `/dashboard/collaborations/{id}` |
| Comment or like on my post | `/dashboard/wall/{postId}` |
| New follower | `/dashboard/wall/me` |
| New opportunity (creator) | `/dashboard/creator-portal/opportunities/{campaignId}` |

### Where a search result opens

| Result | Creator | Brand |
|---|---|---|
| Campaign | `/dashboard/creator-portal/opportunities/{id}` | Own campaign: `/dashboard/campaigns/{id}`. Another brand's: no link |
| Brand | `/dashboard/creator-portal/brands/{campaignId}` when the brand has a published campaign, else no link | Own brand: `/dashboard/setup/brand/company`. Another brand: no link |
| Product | The product's brand, as above | Own product: `/dashboard/setup/brand/products`. Another brand's: no link |
| Creator | Not searched in creator mode | `/dashboard/creators/{id}` |
| Proposal | `/dashboard/proposals/{id}` | `/dashboard/proposals/{id}` |

### Palette jumps and actions

| Role | Entry | To |
|---|---|---|
| Creator | Home, Opportunities, Proposals, Collaborations, Knowledge, Wall, My profile | the same pages as the menu |
| Creator | Edit rate card | `/dashboard/setup/creator/rates` |
| Creator | Block dates | `/dashboard/creator-portal/availability` |
| Brand | Home, Campaigns, Discover, Proposals, Collaborations, Knowledge, Wall, Brand profile | the same pages as the menu |
| Brand | New campaign | `/dashboard/campaigns/new` |
| Both | Notifications | `/dashboard/notifications` |
| Both | Account settings | `/dashboard/settings` |
| Both | See all results | `/dashboard/search?q=…` |

### A05, A06 page, A07

| From | To |
|---|---|
| A05 breadcrumb "Home" | `/dashboard/home` |
| A05 a result's title or button | table above |
| A06 breadcrumb "Home" | `/dashboard/home` |
| A06 Notification settings | `/dashboard/settings#settings-notifications` |
| A06 a row | its object |
| A07 breadcrumb "Home" / "Settings" | `/dashboard/home` / `/dashboard/settings` |
| A07 Roles → Manage | creator: `/dashboard/creator-portal/profile` (or `/dashboard/setup/creator` when not started); brand: `/dashboard/setup/brand/company` (or `/dashboard/setup/brand`) |
| A07 Roles → Switch to | switches the role, stays on settings |
| A07 Open notifications | `/dashboard/notifications` |
| A07 Manage creator / brand accounts | `/dashboard/setup/creator/accounts` / `/dashboard/setup/brand/accounts` |
| A07 Sign out | signs out → `/login` |

---

## 8. Business rules

1. **One menu per role.** A dual-role account sees the menu of the role in use, never a merged
   one.
2. **Badges count what waits on the user**, not everything new: proposals where it is the
   user's move, and collaborations with an agreement to approve, content to review (brand) or a
   payment to record (brand). They are the inbox's `counts`, so the badge, the bell and the
   Notifications page always agree.
3. **Unread is a browser fact.** The server stores no read state. A notification's id changes
   when something new happens on its object (a proposal's id carries its version), so it
   becomes unread again by itself.
4. **A link exists only where the page exists for that role.** The palette leaves out hits the
   role cannot open; the results page shows them without a link. A brand cannot open another
   brand's campaign (`GET /campaigns/{id}` answers 403), so it gets no link there.
5. **Search scope.** `GET /search/grouped` returns public rows only (discoverable creators,
   published campaigns, brands and their products) and is the same for every signed-in account;
   the role decides the order of the groups and where a hit opens. Proposals are only the
   user's own, for the role in use.
6. **The page decides the role, the switcher decides the page.** Opening a one-role page
   switches to that role (§5); switching role in the header goes to Home.
   The brand's campaign pages and "Discover" (`/dashboard/campaigns…`,
   `/dashboard/recommendations`) sit behind the brand route guard in `app/navigation.tsx`, so an
   account without the brand role is sent Home instead of meeting a 403 error screen; creator
   pages were already guarded the same way.
7. **Published means `status = PUBLISHED`** for the setup pill and the switcher's status line.
8. **Only what works is clickable.** Settings that have no API are drawn disabled and labelled
   "Not available yet".

---

## 9. States handled

| Screen | State | What shows |
|---|---|---|
| Shell | Profile still loading or its read failed | Role without a name, no setup pill |
| Shell | Nothing unread / nothing waiting | No dot on the bell, no badges |
| Shell | Narrow screen | Search box on its own line below 1024 px; the menu scrolls sideways; the email hides below 1280 px |
| Switcher | Profile not started / in setup / published | "not started" / "45% set up" / "published" |
| A04 | Empty query | Recent searches, jumps, actions |
| A04 | Loading | "… results for", three skeleton rows |
| A04 | No results | "Nothing matched … Check the spelling, or see all results to filter." |
| A04 | Search failed | The error message in place of the list |
| A05 | No query yet | "Search everything you can see" |
| A05 | Loading | Four skeleton rows |
| A05 | No results | "Nothing matched …" with a spelling hint |
| A05 | Filtered to zero | "No results with these filters" and Clear filters |
| A05 | A result the role cannot open | "No page to open yet" / "Another brand's: no page to open" |
| A05 | Request failed | `ErrorScreen` with retry |
| A06 | Loading | Skeleton rows (bell), page loader (page) |
| A06 | Empty | "You are up to date" |
| A06 | Unread tab empty | "Nothing unread" |
| A06 | No profile yet | "Set up a brand or creator profile first" |
| A06 | Object gone (no id to open) | Row greyed, "No longer available", not a link |
| A07 | Loading / request failed | Page loader / `ErrorScreen` with retry |
| A07 | Role with no profile | "Not started" and "Set up" |
| A07 | Profile draft / published | "Draft · not published" / "Published", with completeness |

---

## 10. Known gaps and decisions to confirm

### Search: main's ranked search is the only search (decided 21 November 2026)

The owner decided that main's ranked search (`GET /search`, `docs/search/README.md`) survives.
This branch's grouped search was removed: `GlobalSearchPage`, `groupedSearchService`, and the
backend `grouped_search` endpoint, service, repository, schemas and test. `/dashboard/search`
renders main's `SearchPage` again, and those files are identical to `origin/main`.

The command palette (A04) keeps its design and reads its hits from the same endpoint:
`features/search/searchHits.ts` → `rankedGroups` splits main's one ranked list into Campaigns,
Brands and Creators (products are not indexed). Proposals are still matched in the browser.
A brand hit has no campaign id, so a creator cannot open it from the palette; Enter opens the
full results page.

**Known gap, local runs:** main's search answers 503 ("Search is being prepared") until its
index is built. It has not been built on the local copy because the indexer and discovery's
representation builder both write a creator's current `passage` row in
`creator_representations` (one current row per creator and role), with different text and
recipe. Whichever runs last wins: indexing replaces the vectors discovery ranks with, and
rebuilding those makes search answer 503 again. This must be settled before both features run
on one database (see "Decisions to confirm").

### Not built, or not matching the mockup

| Where | Mockup | Now | Why |
|---|---|---|---|
| A04, A05 | A "Documents" group with the page of the match | No documents in search; the results page says so | No search API over document chunks. Documents are asked in Knowledge |
| A04 | Match score per campaign ("81%"), "Signed" state | Name badge or similarity of the words | The search API does not return the creator's match or the collaboration state |
| A04 | Single-letter shortcuts on actions (R, B) | None | Not built |
| A04, A05 | Proposals found by the server | Matched in the browser over `GET /proposals`, on the campaign title and the other party's name | No proposals in the search API |
| A05 | Snippet showing where the result mentions the words | The subtitle with the words marked | The API returns no snippet |
| A05 | Brand filters (verified, has open campaigns, city, I follow), Date filter | Type, Match, Category, Platform | Hits carry no dates, verification, city or follow state |
| A05 | Follow / Following on a brand row | Not shown; a creator follows from the brand page | Hits carry no follow state |
| A05 | "Show 5 more loads the next page" | Reveals more of the 20 per type already fetched | The API has no paging |
| A06 | Read state on the server (`read_at`) | In the browser only | No notifications table |
| A06 | "Document finished processing" and other system events | Not listed | The inbox is derived from proposals, collaborations, the Wall and the feed |
| A06 | Greyed row for an object since deleted | Handled in the row, but cannot occur today | A derived inbox never lists a deleted object |
| A06 | New-opportunity rows | Listed, and unread again after each nightly scoring | Their id is the stored score's id |
| A07 | Change email, change password, verified badge, active sessions | Disabled, "Not available yet" | No `PATCH /users/me`, no session list |
| A07 | Privacy switches, Download my data | Disabled | No privacy flags or export endpoint |
| A07 | Deactivate a role, Delete account | Disabled | No endpoint |
| A07 | "Activated" date per role | Not shown | Not returned by the API |
| A07 | Appearance | Extra section with the theme switch | Not in the mockup; kept as a convenience |
| Shell | "Add another role" | Disabled | No endpoint adds a role to an account |
| Shell | ⌘⇧R to switch role | None | Not built (the browser uses it for reload) |
| Shell | Search exactly centred at every width | Centred from about 1340 px; slightly off between 1024 and 1340 px with a long brand name | The side columns cannot be equal there without shrinking the box below use |
| Shell | Placeholder "Search campaigns, creators, proposals, docs…" | "Search campaigns, creators, brands, proposals…" | Documents are not searched |
| Shell | Brand "Knowledge" and "Brand profile" | Open the setup pages for products and company | No separate pages exist |

### Found in the navigation audit, owned by other flows

| Where | What happens | Cause |
|---|---|---|
| Creator home, Opportunities, Knowledge, Availability | `GET /creators/me/opportunity-feed` answers 404 on the running API; the pages show their "couldn't be loaded" state | The route was renamed in the working tree (`endpoints/recommendations.py`); the API container has not been restarted since |
| A creator's own page as brands see it (`/dashboard/creators/{id}`, opened from My profile) | Its "back" breadcrumb points at `/dashboard/recommendations`, a brand page. A creator is now sent Home from there (before the route guard: a 403 error screen) | `creators/CreatorProfilePage.tsx` uses the brand's back link for every role |
| Dual-role test account `laxmisoroutc5n@example.com` | `GET /creators/me` answered 500, so the hub's creator card and Account settings showed an error | A stored collaboration type the API no longer knows (`BARTER_PLUS_FEE`). Fixed in `services/creator.py` (unknown values are left out); needs an API restart |

### Other decisions to confirm

- **Home after publishing** uses `published_at` (`HomeRoute`), the setup pill uses
  `status = PUBLISHED`. A brand with `published_at` set but status `DRAFT` (Taj Hotels in the
  local data) lands on Brand home and still sees the setup pill. Pick one rule.
- **Badges on both Proposals and Collaborations.** The mockup draws one on Proposals; the
  inbox counts both kinds of waiting work, so both are shown.
- **Switching role always opens Home**, also from a page both roles share (Proposals, Wall).

---

## 11. Running and testing it locally

1. Start the API and the frontend as in the root `README.md` (frontend on `:5173`).
2. Sign in as a brand, a creator and a dual-role account, and for each: open every menu item,
   press Ctrl+K and type two letters, open the bell, open "View all", open Account settings
   from the role switcher.
3. Dual-role: switch role in the header (menu, accent, bell and badges change, Home opens);
   reload (the role stays); in brand mode open `/dashboard/creator-portal/profile` (the shell
   switches to creator).

Automated:

```bash
cd frontend
NODE_OPTIONS=--no-experimental-webstorage npx vitest run tests/shellNav.test.ts --testTimeout=20000
npx tsc -p tsconfig.app.json --noEmit
```

`tests/shellNav.test.ts` covers the menu of each role and its order, the badge items, the
highlighted item on every route of both roles (deep pages included), the role each page
belongs to, where each kind of search result opens for each role, and the matching of the
user's proposals.

---

## A. File inventory

| File | Role |
|---|---|
| `frontend/src/pages/dashboard/DashboardLayout.tsx`, `.module.scss` | The shell: header rows, badges, setup pill, the one-role-page switch |
| `frontend/src/components/RoleSwitcher.tsx`, `.module.scss` | The role switcher and account menu |
| `frontend/src/app/paths.ts` | Every URL, `navItemsFor` (menu and active rules), `roleForPath` |
| `frontend/src/app/navigation.tsx` | The route tree; brand-only pages behind the brand guard |
| `frontend/src/features/shell/useShellStatus.ts` | Profiles and inbox for the header, and when they are read |
| `frontend/src/features/shell/shellStore.ts` | The header's profile facts, for search |
| `frontend/src/features/auth/authStore.ts` | Active role; remembers the role last switched to |
| `frontend/src/components/CommandPalette.tsx`, `.module.scss` | A04 |
| `frontend/src/features/search/searchHits.ts` | Group order, icons, links per role, proposal matching, recent searches |
| `frontend/src/features/search/Highlight.tsx`, `.module.scss` | Marks the searched words |
| `frontend/src/services/Search/groupedSearchService.ts` | `GET /search/grouped` |
| `frontend/src/pages/dashboard/search/GlobalSearchPage.tsx`, `.module.scss` | A05 |
| `frontend/src/features/notifications/NotificationsBell.tsx`, `.module.scss` | A06, the bell and its list |
| `frontend/src/features/notifications/NotificationRow.tsx`, `.module.scss` | One notification row (bell and page) |
| `frontend/src/features/notifications/notificationCopy.ts` | A notification's headline and link |
| `frontend/src/features/notifications/readMarks.ts` | Read marks store (browser only) |
| `frontend/src/services/Notifications/notificationService.ts`, `types.ts` | `GET /notifications` |
| `frontend/src/pages/dashboard/notifications/NotificationsPage.tsx`, `.module.scss` | A06, the full list |
| `frontend/src/pages/dashboard/settings/SettingsPage.tsx`, `.module.scss` | A07 |
| `frontend/src/pages/dashboard/home/HomeRoute.tsx` | Home: setup hub or the role's own home |
| `frontend/src/components/MenuLanding.tsx`, `.module.scss` | The page a menu item shows when its real page does not exist yet |
| `frontend/src/i18n/en.ts` | Copy: `nav`, `shell`, `palette`, `searchPage`, `search`, `notifications`, `settings` |
| `frontend/tests/shellNav.test.ts` | Tests for the menu, active rules, page roles and search links |
| `backend/app/services/notifications.py`, `api/v1/endpoints/notifications.py` | The derived inbox (unchanged) |
| `backend/app/services/grouped_search.py`, `api/v1/endpoints/grouped_search.py` | Grouped search (unchanged) |
| `backend/app/services/creator.py` | Fix: an unknown stored collaboration type no longer fails `GET /creators/me` |
| `backend/tests/unit/test_creator_api.py` | Test for that fix |

Frozen and not touched: `search/SearchPage.tsx`, `search/OpportunitiesPage.tsx`,
`services/Search/searchService.ts`, `tests/search.test.tsx` (main's ranked search).

---

## B. Revision history

| Date | Change |
|---|---|
| 20 November 2026 | First version. Shell finished against mockup page 7 (role label with the brand name, profile rows in the switcher, badges, bell dot and list, setup pill, header grid for the wider logo). One-role pages switch the role; the role survives a reload. Palette: proposals group, jumps aligned with the menu, opens over the header box. Search results: proposals, links only where the role can open the page. Notifications: bell list, shared rows and read marks, Today / Earlier. Settings: opens on a section, side menu marks it. Backend: `GET /creators/me` tolerates an unknown stored collaboration type. |
| 21 November 2026 | Main's ranked search is the only search; the grouped search and its page were removed. The palette reads main's endpoint. "Published" on the home route follows the profile status, as the menu pill already did. |
