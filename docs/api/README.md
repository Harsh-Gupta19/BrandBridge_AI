# API

All endpoints are served by the FastAPI backend under `/api/v1` (except the root `/health`).
The live, always-current reference is Swagger at `http://localhost:8001/docs` (OpenAPI JSON at
`/openapi.json`) when the backend runs locally. This page is the map: what exists, who may call
it, and where the detailed design lives.

Every route follows the backend layering (`AGENTS.md`, backend rules):

```text
Route (app/api/v1/endpoints) -> Service (app/services, owns the transaction)
  -> Repository (app/repositories, all SQL) / Adapter (app/adapters, social tables)
```

Request and response bodies are Pydantic models in `app/schemas`. Errors are domain errors
mapped to HTTP status codes in the route; messages are plain language.

## Endpoints

### Health

| Method | Path | Notes |
|---|---|---|
| GET | `/health`, `/api/v1/health` | Liveness |

### Auth — `endpoints/auth.py`

| Method | Path | Notes |
|---|---|---|
| POST | `/auth/register` | Create an account (CREATOR and/or BRAND) and sign in |
| POST | `/auth/login` | Credentials → access token (refresh token in a cookie) |
| POST | `/auth/refresh` | Refresh cookie → new access token |
| POST | `/auth/logout` | Sign out |
| GET | `/auth/me` | The signed-in user and roles |

Testing notes: [auth-testing.md](auth-testing.md).

### Search and creator opportunities — `endpoints/search.py`

| Method | Path | Notes |
|---|---|---|
| GET | `/search?q=&kind=&limit=&offset=` | Authenticated semantic/keyword search. Optional `X-Active-Role` must be an activated user role. Creator mode returns brands/campaigns only. |
| GET | `/creators/me/opportunities?limit=&offset=` | CREATOR role; uses only the authenticated user's creator profile. Read-only eligibility and reciprocal suggestions, paginated after ranking. |

Opportunities returns 404 if the creator profile is absent, 409 if unpublished, and 503 if
required embeddings are not ready. Its response includes the complete post-gate `total`,
campaign excerpts, side/reciprocal scores, review flags and omission reasons. The caller
cannot select another creator ID. Frontend routes: `/dashboard/search` and
`/dashboard/opportunities`. See [search implementation](../search/README.md).

### Creator setup (A03 → B09) — `endpoints/creators.py`, CREATOR role

| Method | Path | Notes |
|---|---|---|
| GET | `/creators/me` | The creator's profile (404 if none yet) |
| POST | `/creators` | First save |
| PUT | `/creators/{creator_id}` | Save one setup step (only that step's sections) |
| GET | `/creators/{creator_id}/content` | Posts read from the connected platforms |

Rules: `AGENTS.md` backend rule 3.

### Brand setup (D01 → D05) — `endpoints/brands.py`, BRAND role

| Method | Path | Notes |
|---|---|---|
| GET | `/brands/me` | The brand's profile (404 until setup starts) |
| POST | `/brands` | First save of brand setup |
| PUT | `/brands/{brand_id}` | Save one setup step; `draft`, `publish` (≥ 60 % complete) |
| GET | `/brands/me/setup/found` | D02 "What we found": fields filled from connected accounts |
| GET | `/brands/me/dashboard` | D05 brand home numbers |
| POST | `/brands/{brand_id}/social-accounts` | Add an account by handle, without signing in |
| POST | `/brands/{brand_id}/documents` | Upload a creator-guidelines PDF (multipart, ≤ 5 MB; the same file twice is refused) |

### Campaigns (D06 → D09) — `endpoints/campaigns.py`, BRAND role

| Method | Path | Notes |
|---|---|---|
| GET | `/campaigns?brand=me&status=` | D06: the brand's campaigns with funnel counts |
| POST | `/campaigns` | D07 first save: a DRAFT (409 until the brand profile is complete) |
| GET | `/campaigns/{campaign_id}` | One campaign |
| PUT | `/campaigns/{campaign_id}` | Save one step: describe / `read_brief` → PARSED, `check` (the brand confirms, incl. the optional terms `collaboration_model`, `deliverables` with counts and `strict_budget`; `BARTER_PLUS_FEE` → 422) → READY, `discovery`, `competitors`, `publish` (READY only) → PUBLISHED. A live campaign only takes a new `discovery` preset |
| GET | `/competitors?q=` | Search the shared competitor registry |

Design, status codes and rules for brands and campaigns:
[brand-setup/BACKEND_IMPLEMENTATION.md](../brand-setup/BACKEND_IMPLEMENTATION.md) (§6, §8).

### Social connections — `endpoints/integrations.py`, CREATOR or BRAND role

Used by creator setup (B01) and brand setup (D01). The browser only ever holds a
`connection_id`; the server reads the account and saves it through the platform adapters.

| Method | Path | Notes |
|---|---|---|
| POST | `/integrations/{platform}/connections` | Start: `profile_kind` CREATOR (default) or BRAND; returns an `authorization_url` for OAuth platforms (503 if `SOCIAL_TOKEN_ENCRYPTION_KEY` is missing) |
| GET | `/integrations/connections/{connection_id}` | Progress (poll until DONE / FAILED) |
| POST | `/integrations/connections/{connection_id}/cancel` | Cancel |
| POST | `/integrations/{platform}/oauth/complete` | The frontend connect dialog hands back the sign-in code (no bearer token; the single-use state proves it) |
| DELETE | `/integrations/{platform}/{account_id}` | Disconnect an account |

Rules: `AGENTS.md` backend rules 4–7 (connections in the database, adapters write the social
tables, tokens encrypted, redirect URIs per site and profile kind).

### Older social-OAuth tools — `endpoints/social_connect.py`

`/integrations/social/*`, `/integrations/{youtube,instagram,bluesky}/{connect,callback,lookup,public-lookup,import}`:
the earlier standalone connect page and saved-JSON imports
(see [integrations](../integrations/README.md)). The setup screens use the routes above.

### Placeholders

`GET /proposals` and `GET /recommendations` return a "planned module" placeholder.
