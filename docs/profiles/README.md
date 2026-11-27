# Profiles & active role

One account can hold both the CREATOR and the BRAND role. The **active role** is the one the
user is working as right now. It decides which profile, navigation and data the app shows. The
user changes it in the role switcher in the dashboard header.

Design: `BrandBridge_profiles_knowledge/docs/BrandBridge_Profiles_Knowledge_Architecture_v1.1.md`
(not in the repo). API reference: [docs/api/README.md](../api/README.md).

## Storage: `users.active_role` (migration 0019)

| Column | Type | Rule |
|---|---|---|
| `users.active_role` | `VARCHAR(16)`, nullable | `ck_users_active_role`: NULL, `CREATOR` or `BRAND` |

- Alembic `0019_active_role` is the only schema change for this work.
- SQL for the shared database is in [sql/](sql/):
  - `0019_upgrade.sql`;
  - `0019_verify.sql` (four checks, each must return `true`);
  - `0019_rollback.sql`.
- NULL means "never chosen". The default rule below applies then.

## Endpoints

| Method | Path | What it does |
|---|---|---|
| GET | `/auth/me` | The user and roles, plus `active_role` and `profiles` (one summary per held role) |
| PUT | `/auth/me/active-role` | Body `{role}`. Stores the chosen role |
| GET | `/creators/me/content-insights` | B17 summary (content-analysis flag) |
| GET | `/creators/me/content-insights/posts` | B17 post list with filters |
| POST | `/creators/me/content-items/{item_id}/topic` | B17 "Fix topic" |
| GET | `/knowledge/campaigns` | B15a: the campaigns a creator can ask about (RAG flag) |
| GET | `/knowledge/campaigns/{campaign_id}` | One of them, or 404 if not linked |

### `GET /auth/me`

Each item in `profiles` has these fields:

- `role`;
- `profile_id` (null while not started);
- `display_name`, `initials`;
- `status`;
- `completeness` (live, 0 when not started);
- `publish_threshold`;
- `setup_step`.

`active_role` is:

- the stored role, if the account still holds it;
- otherwise the role whose profile is furthest along.

### `PUT /auth/me/active-role`

- It accepts only `CREATOR` or `BRAND`. Anything else, including ADMIN, returns 422.
- A role the account doesn't hold returns 403.
- It returns the same body as `GET /auth/me`.

## The `X-Active-Role` header

The frontend's axios client sends `X-Active-Role: <active role>` on every request.

The backend reads it in one place, `deps.get_active_role` (type `ActiveRole`):

| Request | Result |
|---|---|
| Header with a role the account holds (ADMIN included) | That role |
| Header with a role the account doesn't hold | **403** |
| No header | The stored `users.active_role` if still held. Otherwise CREATOR if held, otherwise BRAND, otherwise none |

- The check is membership only. It runs no completeness queries.
- Each endpoint still decides which roles it serves. For example:
  - `/search` uses it as the search actor;
  - `/knowledge/ask` uses it as the asking role;
  - `/knowledge/campaigns` is creator only.

## Frontend

- `features/auth/authStore` holds `activeRole` and `profiles`.
- `features/auth/session.ts`:
  - `startSession` asks `/auth/me` before the session counts as signed in, so the first page
    already uses the stored role.
  - `switchActiveRole` switches optimistically, drops the cached queries of the old role, then
    stores the role with PUT. On failure it rolls back and shows a toast.
- `RoleSwitcher` in the dashboard header shows one line per profile (status and %).
  "Add another role" and "Account settings" are shown inactive (D5).
- `RequireActiveRole role=…` guards role-only routes. In the wrong role it shows a card offering
  the switch, never a redirect.

### Routes per role

| Role | Routes (under `/dashboard`) |
|---|---|
| Both | `home`, `search`, `profile` (B13 creator / D11 brand, by active role), `knowledge` (B15a creator / D10 brand), `campaigns`, `campaigns/:id`, `creators`, `creators/:id`, `recommendations`, `proposals` |
| CREATOR only | `knowledge/campaigns/:campaignId` (B15), `profile/content` (B17), `opportunities`, `setup/creator/*` |
| BRAND only | `setup/brand/*`, `campaigns/new`, `campaigns/:id/describe`, `campaigns/:id/review`, `discover`, `campaigns/:id/recommendations`, `campaigns/:id/creators/:creatorId`, `campaigns/:id/exclusions` |
| Both (matching) | `matches/:campaignId/:creatorId` (B12), `brands/:id` (B16) |
| Removed | `creator-portal`, `brand-portal` → redirect to `profile` (D6) |

## Decisions

| | Decision |
|---|---|
| D1 | The active role is stored on the **server** (`users.active_role`). `/auth/me` returns it and `PUT /auth/me/active-role` stores it |
| D2 | **Open.** Creators may ask about **Review** (`REVIEW_REQUIRED`) campaigns only if the knowledge owner agrees. Until then those campaigns are listed on B15a with Ask disabled ("Ask once you're matched"). If the answer is yes, the change goes in one place, `chunk_search_repo.LINKED_CAMPAIGNS` |
| D3 | D11 (brand profile, owner view) uses the B16 layout with Edit links |
| D4 | Creators ask **only on B15**. The entries that lead there are: B12 "Ask about their rules"; the campaign page (the embedded ask panel was replaced by the same button); B16 "Their rules"; the B15a list; and the creator Knowledge tab |
| D5 | "Account settings" and "Add another role" are inactive (greyed) |
| D6 | `/creator-portal` and `/brand-portal` redirect to `/dashboard/profile`. Their pages and i18n keys are removed |
