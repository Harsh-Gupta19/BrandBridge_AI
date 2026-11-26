# The Wall (F01 → F05)

Implementation guide for the Wall: the community feed where brands post open calls and both
sides share results, ideas, questions and tips. It is used by creators and by brands.

| | |
|---|---|
| **Status** | Frontend and backend built · some mockup features not built (see §9) |
| **Branch** | `feature/flow09-wall` (PR 4, built on PR 2 `feature/flow07-proposals`) |
| **Screens** | F01–F05, Flow 09 "The Wall", pages 60–65 of *BrandBridge_PostLogin_Screens_v8.pdf* |
| **Tables** | `wall_posts`, `wall_comments`, `wall_reactions`, `wall_follows` (no migration in this pass) |
| **Builds on** | Proposals (C01–C06, PR 2), E05 invitations (PR 1), Discover (E01–E04), B12 / B16 |
| **Last updated** | 26 November 2026 |

> **The one rule that matters.** The Wall never changes a match. Nothing under `app/ml` or
> `app/services/discovery.py` imports the Wall, and the Wall imports nothing from them; a unit
> test fails if that ever changes. Deals still go through a normal proposal.

---

## Contents

1. [What was built, in short](#1-what-was-built-in-short)
2. [Architecture](#2-architecture)
3. [Post types, and who can post or respond](#3-post-types-and-who-can-post-or-respond)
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
| **Post** | A `wall_posts` row. It has a kind, an author profile, an audience and a status. |
| **Kind** | `IDEA`, `OPEN_CALL`, `RESULT`, `QUESTION` or `TIP` (`wall_posts.post_kind`). |
| **Open call** | A brand's post that links one of its campaigns and asks creators to apply. |
| **Linked campaign** | The campaign an open call (or a result) points to (`linked_campaign_id`). |
| **Audience** | `EVERYONE`, or `FOLLOWERS` (only people who follow the author, and the author). |
| **Status** | `PUBLISHED`, `DRAFT` (only the author reads it), `CLOSED` (an open call its author closed), `REMOVED` (deleted by its author). |
| **Active role** | The side a dual-role account is using. The API client sends it as `X-Active-Role`. |
| **Stored match** | The `match_scores` row for (campaign, creator). The Wall only reads it. |

---

## 1. What was built, in short

- **F01 Wall feed (creator).** Filter tabs with counts, a quick composer, the posts, and a side
  column: how the Wall works, who I follow, trending topics this week, people I might follow.
- **F02 One post opened.** The post, the linked campaign with its terms and my stored match,
  Apply or "View your proposal", the comments (with an *Applied* chip on creators who have a
  proposal on that campaign), an About card for the author and other open calls.
- **F03 New post.** A dialog over the feed: kind, linked campaign or collaboration, text (up to
  1,000 characters), tags (up to 5), who can see it. It can be posted or saved as a draft.
  A phone number or a fee in the text blocks posting.
- **F04 Wall, brand view.** The same page for a brand: a composer that starts on *Open call*
  and needs a live campaign, the brand's own open call with its numbers and Close, the
  **Responses** table (who applied or commented, with their stored match, View proposal /
  Invite / Profile), "At a glance", and then everyone's posts.
- **F05 My Wall activity.** Totals, my drafts and posts, my comments, my Wall profile.

Backend additions in this pass (no schema change): the `TIP` kind, drafts (`DRAFT` status,
`PATCH /wall/posts/{id}`), closing an open call (`CLOSED` status), and three read-only fields
(`my_proposal_id`, `top_comment` on a post; `is_me` on a response).

---

## 2. Architecture

```
frontend/src/pages/dashboard/wall/      pages and their parts (one SCSS module each)
frontend/src/services/Wall/             wallService.ts (HTTP) and types.ts (mirrors the schemas)
backend/app/api/v1/endpoints/wall.py    routes: translate HTTP, call one service method
backend/app/services/wall.py            business rules, owns the transaction
backend/app/repositories/wall_repo.py   all SQL for the four wall tables
backend/app/schemas/wall.py             Pydantic input and output
```

- The author of a post is never sent by the browser. The server resolves the profile from the
  signed-in user and the `X-Active-Role` header, so a dual-role account posts as the side in use.
- The feed is a plain query: live posts, newest first, keyset cursor on `(created_at, id)`,
  optionally narrowed to a kind, a topic or the profiles I follow. There is no ranking model.
- Counters (`reply_count`, `reaction_count`) move in the same transaction as the comment or
  reaction. Reactions and follows are idempotent.
- "Apply via campaign" does not post to the Wall API. It opens the normal apply screen (C01)
  for the linked campaign, so the proposal state machine is the only path to a deal.
- Post text is user content: stored and returned as text, never sent to a model.

---

## 3. Post types, and who can post or respond

| Kind | Who can post | Linked campaign | Notes |
|---|---|---|---|
| Open call | Brands only (API answers 403 for a creator) | Required, and it must be the brand's own (409 without one, 403 for another brand's) | Creators see "Apply via campaign". |
| Result | Both | Creator: one of their collaborations (required in the dialog). Brand: optional | Fees are never shown. Numbers are not attached yet (§9). |
| Idea | Both | None | |
| Question | Both | None | Stands in for the mockup's Poll, which is not built (§9). Listed under *All* only. |
| Tip | Both | None | Listed under *All* only. |

Who can respond:

- **Comment and react (like):** anyone signed in who can see the post, on a live post
  (published or closed). Not on a draft or a removed post.
- **Follow:** anyone can follow a brand or creator profile. Following decides what the
  *Following* tab shows and lets me read that author's Followers-only posts.
- **Apply:** a creator, through the linked campaign's apply screen. A comment is not an
  application; the thread says so.
- **Invite:** a brand can invite the author of a creator's post from the thread, and can invite a
  creator who commented on its open call from the Responses table (through E05).
- **See responses, close, delete:** only the post's author.

### What the Wall never does to matching

- No reaction, comment, follow, post or view is read by eligibility, scoring or ranking.
- The match shown on the Wall (my match on a thread, the Responses table, other open calls) is
  the stored `match_scores` row, the same value Discover shows. The Wall does not compute or
  refresh it; when there is no stored row the screen says "No stored match" / "Not scored".
- "People you might follow" come from the authors of recent posts, never from matches.
- `tests/unit/test_wall.py::test_wall_is_isolated_from_matching` checks the imports both ways.

---

## 4. Screens, routes and the calls they make

| Screen | Route | Page file | API calls |
|---|---|---|---|
| F01 Wall feed (creator) | `/dashboard/wall` (`?tab=OPEN_CALL\|RESULT\|IDEA\|FOLLOWING`) | `WallPage.tsx` | `GET /wall?kind=&following=&topic=&cursor=&limit=20`, `GET /wall/sidebar`, `POST /wall/posts` (quick composer), `PUT`/`DELETE /wall/posts/{id}/reaction`, `PUT`/`DELETE /wall/follows/{profile_id}`, `DELETE /wall/posts/{id}` |
| F02 Post opened | `/dashboard/wall/{id}` | `WallThreadPage.tsx` | `GET /wall/posts/{id}`, `POST /wall/posts/{id}/comments`, reaction and follow as above, `DELETE /wall/posts/{id}`; author of an open call: `GET /wall/posts/{id}/responses`; brand on a creator's post: `GET /campaigns?brand=me&status=PUBLISHED`, `POST /wall/posts/{id}/to-proposal` |
| F03 New post | `/dashboard/wall?new=1`, `/dashboard/wall?draft={id}` (a dialog over F01/F04) | `NewPostDialog.tsx` | Brand: `GET /campaigns?brand=me&status=PUBLISHED`. Creator: `GET /proposals` (accepted ones with a collaboration). `POST /wall/posts` (with `draft: true` for Save draft); on a draft: `GET /wall/posts/{id}` then `PATCH /wall/posts/{id}` (`publish: true` to post) |
| F04 Wall, brand view | `/dashboard/wall` as a brand | `WallPage.tsx` with `WallComposer`, `MyOpenCallCard`, `ResponsesCard` | Everything F01 calls except the sidebar cards, plus `GET /campaigns?brand=me&status=PUBLISHED`, `GET /wall/me` (to find my open call), `GET /wall/posts/{id}/responses`, `PATCH /wall/posts/{id}` (`closed`) |
| F05 My activity | `/dashboard/wall/me` | `MyActivityPage.tsx` | `GET /wall/me`, reaction, `DELETE /wall/posts/{id}` |

### API, in one table

| Method and path | What it does |
|---|---|
| `GET /wall` | The feed: live posts newest first, tab counts per kind, and `me` (the profile I post as). |
| `POST /wall/posts` | Post as the active profile. `draft: true` saves it for me only. |
| `GET /wall/posts/{id}` | The thread: post, comments, my stored match, my proposal, the author, other open calls. |
| `PATCH /wall/posts/{id}` | Author only. A draft: change kind, text, tags, audience, linked campaign; `publish: true` posts it. A published open call: `closed: true` / `false`. Anything else: 409. |
| `DELETE /wall/posts/{id}` | Author only. Soft delete (status `REMOVED`). |
| `POST /wall/posts/{id}/comments` | Comment as the active profile. |
| `PUT` / `DELETE /wall/posts/{id}/reaction` | Like / remove my like. |
| `PUT` / `DELETE /wall/follows/{profile_id}` | Follow / unfollow a brand or creator profile. |
| `POST /wall/posts/{id}/to-proposal` | A normal proposal from a thread: a creator's application (PR 2's path) or a brand's invitation to the author of a creator's post (E05's path, PR 1). Both need an amount, like C01 and E05. Refused on a closed open call (409). |
| `GET /wall/sidebar` | Who I follow, topics this week, authors I might follow. |
| `GET /wall/me` | My posts (drafts included), my comments, totals, follower counts. |
| `GET /wall/posts/{id}/responses` | Author only: creators who applied to the linked campaign or commented, with the stored match. |

---

## 5. Navigation map

Into the Wall: the **Wall** item in the header menu of both roles → F01 (creator) or F04 (brand).

### F01 / F04 · `/dashboard/wall`

| From | To |
|---|---|
| My activity (creator) / My posts (brand) | F05 `/dashboard/wall/me` |
| New post | F03 dialog |
| Composer: Post / Post open call | Posts, the feed reloads with the post on top |
| Composer: Result chip | F03 dialog on *Result*, keeping the typed text |
| Composer (brand, no live campaign): "Start a campaign" | D07 `/dashboard/campaigns/new` |
| Filter tab | Same page, `?tab=` in the URL |
| Post text, "n comments", first-comment strip | F02 `/dashboard/wall/{id}` |
| Share, menu → Copy link | Copies the post's URL |
| Menu → Follow / Unfollow author | Stays; the feed and side column update |
| Menu → Delete post (mine) | Confirm, then the post leaves the feed |
| Apply via campaign (creator, open call) | C01 `/dashboard/opportunities/{campaignId}/apply` |
| View your proposal (creator who already applied) | `/dashboard/proposals/{proposalId}` |
| See responses (my open call in the feed) | F02 for that post |
| Trending topic | Same page, feed filtered to that topic; the chip clears it |
| Following card → See all | Same page, *Following* tab |
| Follow / Following buttons in the side cards | Stays; follows or unfollows |
| Brand: my open call → Open post | F02 |
| Brand: my open call → Close / Reopen open call | Stays; the post is marked closed (or live) |
| Brand: my open call → View campaign | `/dashboard/campaigns/{id}` |
| Brand: Responses → Open in Proposals | `/dashboard/proposals` |
| Brand: Responses row → View proposal | `/dashboard/proposals/{proposalId}` |
| Brand: Responses row → Invite | E05 `/dashboard/campaigns/{id}/invite?creators={creatorId}` |
| Brand: Responses row → Profile | E04 `/dashboard/creators/{creatorId}?campaign_id={id}` |

### F02 · `/dashboard/wall/{id}`

| From | To |
|---|---|
| Breadcrumb "Wall", Back to the Wall | F01 / F04 |
| Breadcrumb "Open calls" / "Results" / "Ideas" | F01 on that tab (`?tab=`) |
| View campaign (creator) | B12 `/dashboard/matches/{campaignId}/{creatorId}` (with a stored match; else C01) |
| Apply via campaign (creator) | C01 apply screen |
| View your proposal | `/dashboard/proposals/{proposalId}` |
| View campaign (author brand) | `/dashboard/campaigns/{id}` |
| Open Discover (author brand) | E01 `/dashboard/campaigns/{id}/recommendations` |
| Responses card (author brand) | Same links as on F04 |
| About → Brand profile (creator, brand author with a linked campaign) | B16 `/dashboard/brands/{brandId}` |
| About → Creator profile (brand, creator author) | E04 `/dashboard/creators/{creatorId}` |
| Invite card → Send invitation (brand, creator author) | The new proposal, `/dashboard/proposals/{id}` |
| Other open calls → a row | F02 for that post |
| See all open calls | F01 on the *Open calls* tab |
| Draft notice → Continue editing (my draft) | F03 on that draft |
| Menu → Delete post (mine) | Confirm, then back to the Wall |

### F03 · New post dialog

| From | To |
|---|---|
| Post | Dialog closes, the feed reloads with the post on top |
| Save draft | F05 `/dashboard/wall/me`, the draft at the top |
| Cancel, ×, Esc | Closes; asks "Discard this post?" first when the text or tags changed |

### F05 · `/dashboard/wall/me`

| From | To |
|---|---|
| Breadcrumb "Wall", Back to the Wall | F01 / F04 |
| New post (header and empty state) | F03 (`/dashboard/wall?new=1`) |
| Draft → Continue editing | F03 on that draft (`/dashboard/wall?draft={id}`) |
| Draft → Delete | Confirm, then the draft is gone |
| A post, "n comments" | F02 |
| Comments tab → a comment | F02 of the post it is on |

---

## 6. Business rules

1. **Posting as a profile.** The server picks the author from the user and `X-Active-Role`.
   An account without a brand or creator profile cannot post (403) and sees a hint instead of
   the composer.
2. **Open calls.** Brand only, and one of the brand's own campaigns must be linked. The quick
   composer keeps *Post open call* disabled until a live (published) campaign is chosen.
3. **Results.** In the dialog a creator must pick a collaboration (any that is not cancelled);
   with none, *Result* is disabled with the reason. A brand may link one of its live campaigns.
   The API itself does not check the link for results (§9).
4. **Length and tags.** The composer posts up to 1,000 characters and 5 tags. The API stores up
   to 2,000 characters and 10 tags; a draft may be saved up to the API limit.
5. **Guideline check.** Before posting, the text is checked in the browser for a phone number
   (ten or more digits) or an amount of money (₹, Rs, INR followed by a digit). Either blocks
   *Post* with a plain message. It is pattern matching only; the server does not repeat it.
6. **Audience.** A Followers-only post is in the feed, the counts and the thread only for the
   author and the people who follow the author. Everyone else gets 404.
7. **Drafts.** A draft is visible only to its author, is not in the feed or the counts, and
   takes no comments or reactions. Publishing stamps `created_at`, so it enters the feed on top.
   Once published the text cannot be edited (409).
8. **Closing an open call.** Only its author. The post stays readable with a *Closed* badge,
   Apply is disabled for creators, and the thread no longer creates proposals. The campaign is
   not touched. An open call also reads as closed when its campaign is no longer published.
9. **Applied chip.** A comment shows *Applied* when its author is a creator with a proposal on
   the post's linked campaign.
10. **Responses.** Only the author of the post. Rows are creators who sent a proposal to the
    linked campaign, or who commented. "Good fit" and the "70% match or more" filter use the
    stored match (≥ 0.70). The brand user's own creator profile gets no Invite.
11. **Deleting.** Author only, after a confirmation. It is a soft delete.

---

## 7. States handled

| Screen | State | What the user sees |
|---|---|---|
| F01/F04 | Loading / failed | `PageLoader` / `ErrorScreen` with retry |
| F01/F04 | Empty feed, empty tab | "Nothing here yet. Follow a few people or open the Open calls tab." with a button to that tab |
| F01/F04 | Following tab, nobody followed | "You don't follow anyone yet…" |
| F01/F04 | No profile yet | A hint instead of the composer |
| F01 | Creator already applied to the linked campaign | The button reads "View your proposal" |
| F01/F02 | Open call closed (by its author or because the campaign is not live) | *Closed* badge, Apply disabled, a notice on the thread |
| F01 | More posts | "Load more" (cursor) |
| F04 | No live campaign | The campaign field explains it and links to "Start a campaign" |
| F04 | No open call yet | "You have no open call yet…" |
| F04 | No responses / nobody in the filter | "No responses yet." / "No one in this view." |
| F04 | Responder without a stored match | "Not scored" |
| F04 | Responder is the brand user's own creator profile | No Invite |
| F02 | No stored match for me | "No stored match for you and this campaign yet." |
| F02 | My own deleted post | "You deleted this post. Nobody else can see it." |
| F02 | My own draft | A notice with Continue editing; no comments |
| F02 | Someone else's draft, deleted or Followers-only post | `ErrorScreen` (404) |
| F03 | Open call disabled for creators | The kind is greyed out, with the reason under the picker |
| F03 | No collaborations | *Result* is disabled, with the reason |
| F03 | Over 1,000 characters | The counter turns red, a message explains, *Post* is disabled (Save draft still works) |
| F03 | Phone number or fee in the text | A message explains, *Post* is disabled |
| F03 | Closing with unsaved text | "Discard this post?" |
| F03 | Server refused | The server's message above the buttons |
| F05 | No posts / no comments | Empty card with New post / a line |
| F05 | Draft | Dashed card, "only you can see this", Delete and Continue editing |

All screens use theme tokens only, so they follow the light and dark themes.

---

## 8. Running and testing it locally

No AI on these screens (the mock shows none): no LangChain or LangGraph call is made.

1. Backend and frontend running (`MATCHING_V2_ENABLED` / `VITE_MATCHING_V2_ENABLED` on, for the
   stored matches the Wall shows). Password for the local test users: `Test@12345`.
2. **F04 (brand, `aman.thakur@example.com`)**: publish the Taj campaign (Campaigns → Continue →
   D09 Publish). Wall → New post → *Open call* → link the campaign → text → Post. The brand's open
   call shows on top with its numbers.
3. **F01 / F02 (creator, `cookingshookingin@example.com`)**: Wall shows the open call with its
   linked campaign. Open it: campaign terms, your stored match, comments. Add a comment.
   *Apply via campaign* opens C01; send the proposal there (PR 2). Back on the post, the button
   reads *View your proposal* and your comment has the *Applied* chip.
4. **F04 responses (brand)**: open the post. *Responses* lists the creator as Applied +
   Commented with the same match % as Discover; View proposal opens it in Proposals.
5. **F03 Result (creator with a collaboration, e.g. `kabita@example.com` after accepting an
   invitation)**: New post → *Result* → choose the collaboration → text → Post. It shows at the top
   of the feed. A creator without a collaboration sees *Result* disabled with the reason.
6. **F05**: My activity lists the post and comments with the totals; Save draft in F03 lands here.
7. Database: `wall_posts` (`post_kind`, `status`, `linked_campaign_id`), `wall_comments`, and the
   creator's proposal (initiated_by CREATOR) on the campaign.

Automated: from `backend/`,
`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q -p no:cacheprovider tests/unit/test_wall.py`
(6 tests: post / feed / react / comment / follow / bridge, dual-role author, isolation from
matching, Followers-only posts, drafts, open-call rules with close and the feed extras).

---

## 9. Known gaps and decisions to confirm

Not built, because the tables have no place for the data and this pass makes no migration:

| Mockup element | Screen | Why not |
|---|---|---|
| Poll (options, votes, closing date) | F01, F03, F05 | Needs poll option and vote tables. *Question* is offered instead. |
| Save / Saved posts, Saved tab | F01, F02, F05 | No saves table. |
| Views ("1,240 views"), "Where views came from", month post views | F02, F04, F05 | Views are not recorded. |
| Reaction types (Useful, Interested), "I'm interested" on ideas | F01, F02 | One reaction per user and post (like). |
| Replies to a comment, likes on a comment | F02 | `wall_comments` has no parent or counter. The author's comments are indented and tinted instead. |
| Report post, Hide post, Hide posts from an author, comment moderation | F02 | No report or mute tables. |
| Removed by moderation, appeal, posting paused | F05 | No moderation. `REMOVED` only means the author deleted it. |
| Result numbers from Instagram with their source, "Compared with your usual" | F01, F03 | Posts carry no metric snapshot ids. The dialog says so and shows only the "Your fee · Never shown" row. |
| Images on a post | F03 | `media_uri` exists but there is no upload. |
| Wall notification switches, email summary, "Show my Wall posts on my profile" | F05 | No preference storage. |
| Month picker and "new followers this month" | F05 | Totals are all-time. |
| Sort the feed other than newest first | F01 | The feed is keyset-paginated newest first; the toolbar says "Newest first". |
| Community guidelines link | F01, F03 | There is no guidelines page to link to. |
| Pin to top of your profile, Edit a published post | F04 | Not built. A published post's text is fixed. |
| "Still needed n creators", responder excluded by a campaign rule | F04 | The Wall does not read the campaign's creator count or eligibility results. |
| Product and price in the linked campaign's terms | F02 | Not in the linked-campaign payload. |

Decisions to confirm:

1. **Applications are counted on the campaign, not on the post.** The mockup says "Applied via
   this post"; proposals do not record which Wall post they came from, so the screens say
   "Applied to the campaign" and count every creator-initiated proposal on it.
2. **Question instead of Poll.** Keep *Question* as a kind, or build polls (needs a migration)?
3. **Guideline check is browser-only.** Should the API also refuse a phone number or a fee?
4. **Results are not verified by the API.** The dialog requires a collaboration for a creator's
   result; the API accepts a result with any or no campaign.
5. **Closing is enforced on the Wall only.** A creator can still open the campaign's apply
   screen directly while the campaign itself is live; closing the post does not close the campaign.
6. **A dual-role account's My activity** lists the posts and comments of both of its profiles.
7. **One open call on F04.** The brand view features the brand's newest live open call (else the
   newest closed one). Older ones are under My posts and in the feed.
8. **"1 comments".** The comment count label is not pluralised.
9. **The brand header keeps "New post".** The mockup's brand header has only "My posts"; the
   button stays because the full composer is the only place a brand can save a draft or add tags.
10. **Time labels** are relative ("7 hours ago"), not "Yesterday, 18:40" as in the mockup.

---

## A. File inventory

Frontend, `frontend/src/pages/dashboard/wall/` (each `.tsx` has its `.module.scss`):

| File | What it is |
|---|---|
| `WallPage.tsx` | F01 and F04: header, tabs, composer, feed, side column, the brand's open call and responses. Reads `?tab`, `?new`, `?draft`. |
| `WallComposer.tsx` | The quick composer for both roles. |
| `PostCard.tsx` | One post: header, menu, text, tags, linked campaign, actions, first-comment strip, delete confirmation. |
| `LinkedCampaignCard.tsx` | The linked campaign inside a post. |
| `MyOpenCallCard.tsx` | F04: the brand's own open call with its numbers, Close / Reopen and View campaign. |
| `ResponsesCard.tsx` | F04: the Responses table (used on the Wall and on the thread). |
| `WallThreadPage.tsx` | F02: one post opened; also the invite card for a brand on a creator's post. |
| `NewPostDialog.tsx` | F03: the full composer, drafts, discard confirmation. |
| `MyActivityPage.tsx` | F05: totals, drafts, posts, comments, Wall profile. |
| `wallFormat.ts` | Kind icons and order, dates, the closed check, the guideline check, the length limit. |

Frontend, shared:

| File | Change |
|---|---|
| `frontend/src/services/Wall/types.ts`, `wallService.ts` | `TIP`, post status, `PostUpdate`, `update()`, the new read-only fields. |
| `frontend/src/app/paths.ts` | `wallTab(tab)`, `wallNewPost(draftId?)`. |
| `frontend/src/i18n/en.ts` | Keys under `wall.*` only. |

Backend:

| File | What it is |
|---|---|
| `backend/app/api/v1/endpoints/wall.py` | Routes (adds `PATCH /wall/posts/{id}`). |
| `backend/app/services/wall.py` | Rules: author resolution, open-call rules, drafts, close, feed, thread, responses, activity. |
| `backend/app/repositories/wall_repo.py` | SQL; live posts are `PUBLISHED` or `CLOSED`. |
| `backend/app/schemas/wall.py` | `PostCreate.draft`, `PostUpdate`, `PostOut.my_proposal_id` / `top_comment`, `ResponseOut.is_me`. |
| `backend/tests/unit/test_wall.py` | The six tests in §8. |

## B. Revision history

| Date | Change |
|---|---|
| 16 November 2026 | First version of the Wall screens against the v8 mockups (F01–F05). |
| 26 November 2026 | PR 4 on top of PR 2: stored match read with `get_pair`; a brand's invitation from a thread goes through E05's invitation path; F03 lists a creator's collaborations from `GET /proposals`; links follow the current routes (C01, B12, B16); `my_match.creator_id` for the B12 link. |
| 20 November 2026 | Review against the v8 mockup for both roles. Frontend: quick composer that posts in place (brand: open call with a required campaign), post menu with delete confirmation, tabs as in the mockup with the tab in the URL, brand view with its open call, numbers and the Responses table on the Wall itself, thread with campaign terms, closed and draft notices, comment order, profile links and "See all open calls", composer dialog with Tip, drafts, the 1,000-character limit, the phone / fee check and discard confirmation, My activity with drafts. Navigation fixes: "New post" on My activity now opens the composer; a creator who already applied gets "View your proposal" instead of Apply; breadcrumb and "See all" lead to the filtered feed. Backend: `TIP`, drafts and `PATCH`, close / reopen, open-call rules enforced, `my_proposal_id`, `top_comment`, `is_me`; two new tests. This guide written. |
