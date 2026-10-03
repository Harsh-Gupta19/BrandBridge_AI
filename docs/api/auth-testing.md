# Testing authentication locally

Start the API from `backend/`:

```sh
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://localhost:8000/docs. Use `POST /api/v1/auth/register` with:

```json
{
  "email": "your-email@example.com",
  "password": "ExamplePass123",
  "roles": ["CREATOR", "BRAND"],
  "creator_profile": {"display_name": "Priya", "bio": "Food creator", "location": "Mumbai"},
  "brand_profile": {"brand_name": "Priya Studio", "industry": "Food", "description": "Recipes"},
  "accepted_terms": true
}
```

Registration creates a real account in the configured database. Use your own test
address and password. Then call `POST /api/v1/auth/login` with `email`, `password`
and optionally `remember` (default `true`). Both endpoints return `user` and
`tokens.access_token`, and set the refresh token as an httpOnly `bb_refresh` cookie
scoped to `/api/v1/auth`; it is never in a response body. Paste `access_token` into
Swagger's **Authorize** dialog to test `/auth/me`. `POST /auth/refresh` takes no
body: it reads the cookie, rotates it and returns a new access token.
`POST /auth/logout` needs no token and clears the cookie.

With curl, keep the cookie in a jar:

```sh
curl -c jar.txt -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com","password":"ExamplePass123"}' \
  http://localhost:8000/api/v1/auth/login
curl -b jar.txt -c jar.txt -X POST http://localhost:8000/api/v1/auth/refresh
```

From `frontend/`, run `npm run dev` and open http://localhost:5173/login.
Auth requests always use the real API; the old auth mock handlers were removed.

The implementation follows the supplied AUTH_FLOW.md with the existing project
architecture: axios, Zustand, shared useApi errors, and dashboard portal routes.
The database already uses `user_roles`, so users return `roles: ["CREATOR"]`
instead of the document's older singular `role`. Registration accepts one or both roles and requires the corresponding
`creator_profile` and/or `brand_profile` details. Creator display name and brand
name are required; the other profile fields are optional. Both profiles are
saved with the account in one transaction. The legacy singular `role` request
is still accepted without profile details for older clients. Creator and brand homes are `/dashboard/creator-portal` and
`/dashboard/brand-portal`.

Nothing auth-related is stored in `localStorage` or `sessionStorage`. The access
token lives in memory only; on startup the app calls `/auth/refresh` (the browser
sends the cookie) and then `/auth/me`. Concurrent expired access tokens share one
refresh request. "Keep me signed in" decides whether the cookie survives closing
the browser; a new registration gets a browser-session cookie. Logout asks the API
to clear the cookie and clears the in-memory session regardless of the outcome.
Open the frontend on `localhost`, not `127.0.0.1`, so it shares a site with the
API and the SameSite=strict cookie is sent. Refresh tokens remain stateless: issuing a new pair does not revoke
older tokens, and logout does not revoke them on the server. Password reset is
still an explicit placeholder.

Checks:

```sh
# backend/
.venv/bin/pytest tests/unit -q
# frontend/
npm run lint
npm test
npm run build
```
