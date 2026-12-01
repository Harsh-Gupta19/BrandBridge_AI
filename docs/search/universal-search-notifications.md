# Universal search and notifications (A04–A06)

Screens: **BrandBridge_PostLogin_Screens_v10**, Flow 10 — A04 / A04b (search palette), A05 / A05b /
A05c (search results) and A06 (notifications). Build Manual v2.0: search narrowed by meaning and
words, ordered by the two-way match.

---

## 1. Summary

| What | In short |
| --- | --- |
| **A04 · creator palette** | The header search box opens a grouped dropdown: Campaigns (with her match % or *Signed*), Brands, Proposals, Documents and Actions (Edit rate card **R**, Block dates **B**). Before typing: Campaigns · best for you, proposals waiting on her, Actions. |
| **A04b · brand palette** | Creators ranked for the campaign chosen in *Ranked for* (top 3 with *you / her* %), "+N more · K left out (by rule)", Your campaigns, Your proposals, Your documents, Actions (New campaign **N**). Before typing: Your campaigns (live first), proposals waiting on you, Actions. |
| **A05 · creator results** | Campaigns open to the creator, best for her first, in the Opportunities card layout, with a brand strip, "Why N didn't reach you" (counts only) and "How this list is built". |
| **A05c · exact brand name** | The brand card first (*Exact name*, Follow, Brand page, Ask about their rules), its open campaigns, "You and {brand}" and "What we matched". |
| **A05b · brand results** | The Discover (E01) rows for the search: *Matched "word"* chips, flags, "Why ranked Nth in Discover", the numbers panel, the shared shortlist and "How this list is built". |
| **A06 · notifications** | The bell in the header: All / Unread, Today / Earlier, the actions each item needs (Approve, Review, Open draft), Mark all as read. |

**Design in one line:** search decides *who is listed*, the existing two-way match decides *the
order*, and the rows, scores and reasons are the same ones Discover and Opportunities show.

**What it does not add:** no table, no migration, no new package, no LLM call, no write. All new
API routes are read-only and live behind `MATCHING_V2_ENABLED` (404 when off). The frontend shows
the palette and the new result pages only with `VITE_MATCHING_V2_ENABLED=true`; without it the
existing search page is unchanged.

**Reuse:** the result pages reuse the creator flow's components — `DiscoverRow` (E01),
`OpportunityCard` (B11), `MatchPill`, `InitialsAvatar`, the shortlist store and the SCSS module
conventions (`mergeClassProp`, `common.module.scss`). Nothing was copied.

---

## 2. Detail

### 2.1 Backend

#### Routes (all `GET`, read-only)

| Route | Screen | Returns | Notes |
| --- | --- | --- | --- |
| `/creators/me/search/campaigns?q=&limit=&offset=&platform=&sort=` | A04, A05, A05c | `CampaignSearchPage` | Creator only. Campaigns open to her + brand hits + "didn't reach you" counts. |
| `/campaigns/{campaign_id}/search/creators?q=&limit=&offset=&platform=&verified=&hide_flagged=&sort=` | A04b, A05b | `CreatorSearchPage` | The campaign's owner only. 409 when the campaign cannot be ranked (`DiscoveryRejected`). |
| `/search/documents?q=` | A04 / A04b Documents | `DocumentSearchPage` | Keyword match on document chunks, scoped in SQL to the reader (`BrandScope` / `CreatorScope`). |
| `/notifications` | A06 | `NotificationsOut` | For the active role (`X-Active-Role`). |

The three search routes return **404 when `MATCHING_V2_ENABLED` is off**, like the other v2
matching routes. `/notifications` is always on.

#### How a search is answered — `app/services/ranked_search.py`

`RankedSearchService` extends `DiscoveryService`, so the ranking code is shared, not repeated.

1. **Who is listed.** The existing hybrid search (`SearchService`: multilingual E5 meaning + exact
   words, fused with RRF), top `SEARCH_DEPTH = 50`. Creators never see creators; a brand's search
   returns creators only.
2. **Who is left out.** The same must-haves as Discover / Opportunities (eligibility-v4). Brands
   get the counts by rule and a link to E03; creators get counts only, never brand names.
   **A creator searched by name is never hidden** (`creator_named`): when the words are a
   creator's name, or the start of it ("aditi" → "Aditi Designer"), a creator who passes is listed
   first, and one a must-have leaves out comes back in `named_left_out` with the rules. The
   palette shows an exact name first and up to two names that start with the words after the
   ranked creators ("Left out" badge, ↵ opens E04); A05b shows all of them in "Found by
   name, left out of this campaign". A topic word inside a name ("fitness" in "Indian Monster
   Fitness") is not a name search, so a topic search is ranked exactly as before.
3. **In which order.** The two-way match (reciprocal score). A stored pair is read as stored; a
   pair that is not stored is scored on request with the same code and **never written**.
   `sort=relevance` keeps the search order instead.
4. **Why each row matched.** `SearchReason`: exact words, close in meaning (with the similarity),
   exact name.
5. **Exact brand name (A05c).** `name_match` pins a brand whose name matches the words, with its
   open campaigns, a running collaboration (`RUNNING = ACTIVE, IN_PRODUCTION, IN_REVIEW`) and
   similar brands.
6. **Documents.** `documents_for` builds a keyword query (`keyword_query`) and reads
   `ChunkSearchRepository.keyword_candidates`, limited in SQL to the reader's own documents
   (brand) or the documents shared with the creator; top 3 with the page and a passage.

Schemas: `app/schemas/ranked_search.py` — `SearchReason`, `CreatorSearchRow` (a
`RecommendationRow` plus `search`), `CreatorSearchPage`, `CampaignSearchCard`, `BrandSearchHit`,
`CampaignSearchPage`, `DocumentSearchHit`, `DocumentSearchPage`.

#### Notifications — `app/services/notifications.py`

There is **no notifications table**. The inbox is derived on every request from rows that
already exist:

| Kind | Who | From |
| --- | --- | --- |
| `PROPOSAL` | both | proposals waiting on my answer (same last-actor rule as `ProposalService`); carries the amount, the first offer (`previous_amount`) and the pair's match |
| `AGREEMENT` | both | an agreement draft I have not approved |
| `DRAFT_REVIEW` | brand | creator content in review |
| `PAYMENT` | brand | a completed collaboration with no payment recorded |
| `COMMENT`, `REACTION`, `FOLLOW` | both | Wall activity on my posts and profile |
| `OPPORTUNITY` | creator | top campaigns of the stored opportunity feed not yet proposed on |
| `DOCUMENT` | brand | uploaded documents that finished processing (READY, with pages) or failed |

Read / unread is **not stored on the server**: the browser keeps the read ids per user and role
(`localStorage`, `brandbridge.notifications.read.{user}.{role}`). This is a deliberate choice for
the project's scope; a table can replace it later without changing the API.

#### Layers and rules followed

Routes translate HTTP and call one service method; services hold the rules; SQL stays in the
existing repositories; schemas are Pydantic and import no models (AGENTS.md backend rules 1, 3,
8). Errors are plain-language domain errors mapped in the routes.

### 2.2 Frontend

| Piece | File | What it does |
| --- | --- | --- |
| Palette | `components/SearchPalette/SearchPalette.tsx` | Header box, ⌘K / Ctrl+K, grouped listbox (`role="combobox"` / `listbox` / `option`), ↑ ↓ ↵ Esc, Shift ↵ opens a creator's profile (E04). Debounced 250 ms; requests are cancelled by `useApi`. Searches from 2 letters. |
| Before typing | same | Creator: Recent searches → Campaigns · best for you (B11 top 3) → Proposals (waiting on her first) → Actions. Brand: Recent searches → Your campaigns (live first) → Your proposals (waiting on you first) → Actions. |
| Ranked for | same | The brand's live campaigns; the choice is remembered (`brandbridge.searchCampaign`) and shared with A05b. |
| Highlight | `features/search/Highlight.tsx`, `searchWords.ts` | Marks the matched words; recent searches (`brandbridge.recentSearches`, last 5); the results path. |
| A05 / A05c | `pages/dashboard/search/CreatorSearchResults.tsx` | Reuses `OpportunityCard` with a search line; brand card first on an exact name. |
| A05b | `pages/dashboard/search/BrandSearchResults.tsx` | Reuses `DiscoverRow` with "Why ranked Nth in Discover"; the shortlist is the campaign's (E05). |
| Route | `pages/dashboard/search/SearchPage.tsx` | With the flag: A05 for creators, A05b for brands; without it: the existing relevance page. |
| Bell | `components/NotificationsBell/NotificationsBell.tsx` | A06 popover; loads on open; unread dot; All / Unread; Mark all as read. |
| Layout | `pages/dashboard/DashboardLayout.tsx` | The palette and the bell in the header when the flag is on. |
| Services | `services/Matching/matchingService.ts` (`searchCampaigns`, `searchCreators`), `services/Search/searchService.ts` (`documents`), `services/Notifications/*` | Typed API calls. |
| Small exports | `CampaignRecommendationsPage.tsx` (`DiscoverRow`), `OpportunitiesSections.tsx` (`OpportunityCard`), `features/matching/format.ts` (`ordinal`) | Exported for reuse; behaviour unchanged. |
| Text | `i18n/en.ts` | New `universalSearch` and `notifications` sections. |

### 2.3 Configuration

| Setting | Where | Needed for |
| --- | --- | --- |
| `MATCHING_V2_ENABLED=true` | backend `.env` | the three search routes (404 otherwise) |
| `VITE_MATCHING_V2_ENABLED=true` | `frontend/.env.development.local` | the palette, A05 / A05b / A05c |
| `SEARCH_MODEL_PATH` | backend `.env` | the E5 model used by the existing search (see `docs/search/README.md`) |

No new setting was added.

### 2.4 Tests

| Suite | Tests |
| --- | --- |
| `backend/tests/unit/test_ranked_search.py` | 10 — brand search ranked like Discover (live, then the same scores once stored), a creator searched by name listed even when left out, a topic word in a name is not a name search, owner only, creator search with her Opportunities scores, brand name first with its campaigns, `name_match`, routes behind the flag and roles, documents scoped to the reader |
| `backend/tests/unit/test_notifications.py` | 5 — sign-in required, proposals and Wall activity reach the side that must act, collaborations and opportunities, excerpts cut at a word, a brand hears when a document finished processing |
| `frontend/tests/searchNotifications.test.tsx` | 11 — creator and brand palettes (typed and before typing), a left-out creator typed by name, A05, A05b (with "Found by name, left out"), A05c, A06 list and Mark all as read, empty inbox |
| `frontend/tests/matching.test.tsx` | A05 with the flag on and off |

Results on this branch, compared with untouched `main` on the same machine:

- Backend: all new tests pass; the full unit suite has **no failure that main does not also
  have**; `ruff check` clean.
- Frontend: all new tests pass; the full suite has only the 3 `roleSwitch` failures that main also
  has; type-check and lint clean. On Node 26 run tests with `NODE_OPTIONS=--no-webstorage`
  (Node's own `localStorage` otherwise replaces jsdom's, on main too).
- Browser (local copy of the database, brand Taj Hotels, creators Ram Krishna, Kabita, Amnik
  Fitness777): palette for both roles, A05 "wedding", A05c "taj hotels", A05b "travel", the bell
  for three users; no error and no failed API call. LangChain / LangGraph flows (E02, E05 invite,
  B12, C01, accept → agreement) checked unchanged.

### 2.5 How to test locally

1. Set the three settings above; start the API and the frontend.
2. **Creator** — sign in, click the header search: before typing you see your best campaigns,
   proposals and actions. Type a campaign or brand word (e.g. *taj*): Campaigns, Brands,
   Proposals, Documents, Actions. Press ↵ on "See all results" for A05; type a brand's full name
   for A05c.
3. **Brand** — type a topic (e.g. *travel*): creators ranked for the campaign in *Ranked for*,
   "+N more · K left out", your campaigns, proposals, documents. "See all N creators" opens A05b;
   tick creators and they appear in the campaign's shortlist (E05).
4. **Bell** — open it as either role: items needing you first, Approve / Review open the right
   screen, Mark all as read clears the dot (in this browser).

### 2.6 Known limits and open points

- **Speed of the brand palette.** Creators appear after the search (E5 on CPU) and the ranking;
  locally about 7 s on Docker / CPU, of which ~5 s is the existing search. Campaigns, proposals,
  documents and actions appear at once. A faster path (rank only the rows shown) can follow.
- **"her" in the brand palette.** The mock labels the creator's side "her 82 %"; it is shown for
  every creator. Suggest "them", as A05b already says "For them" — a one-word change for the team
  to decide.
- **Read state is per browser.** Marking as read on one device does not clear another.
- **Discover numbering vs E02.** Discover numbers the eligible creators shown (#14), E02's heading
  uses the stored rank ("ranked 25th"). Not changed here; worth aligning separately.
