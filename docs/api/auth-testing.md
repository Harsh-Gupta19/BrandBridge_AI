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
address and password. Then call `POST /api/v1/auth/login` with just `email` and
`password`. Both endpoints return `user` and `tokens`. Paste `access_token` into
Swagger's **Authorize** dialog to test `/auth/me` and `/auth/logout`.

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

Sessions are checked against `/auth/me` on startup. Concurrent expired access
tokens share one refresh request. Logout clears browser storage regardless of
API outcome. Refresh tokens remain stateless: issuing a new pair does not revoke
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
