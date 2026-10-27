# Instagram Adapter Import

The adapter is `backend/app/adapters/instagram/social_data_adapter.py`. It uses
the same root `.env` and SQLAlchemy `DATABASE_URL` connection as YouTube/Bluesky.
No schema migration or new framework is needed.

## Social Page

1. Open `/api/v1/integrations/social/ui` on the backend.
2. Enter the exact Instagram handle and an existing **creator profile UUID**.
3. Click Connect with Meta and authorize the Instagram account matching that handle.
4. The callback queues collection. Wait for the Instagram processing panel to
   show **Saved to database successfully** and the saved content count.

The creator UUID travels in server-side OAuth state, not in the provider callback
query. The worker owns its database session and checks the collected profile ID
against the authorized account before saving. An account already linked to another
creator is rejected. This follows the development social tool's existing access
model; add marketplace authentication/creator authorization before public deployment.

Without a creator UUID, existing JSON-only collection remains available. Public
lookup still does not write the database. OAuth requires the existing Meta app,
callback URL, scopes and `SOCIAL_TOKEN_ENCRYPTION_KEY`. Do not change encryption
keys while tokens/jobs are in use. Jobs are in memory; avoid backend restarts or
reloads during OAuth/collection and use one backend worker.

## Tables

| Table | Mapped fields |
| --- | --- |
| `creator_profiles` | Available name, biography, profile image, sampled hashtags/topics, media formats, audience/Insights evidence and source metadata |
| `social_accounts` | Instagram user ID, username, URL, account type, permissions, trusted OAuth verification/expiry, capture time, provider sync status |
| `social_metric_snapshots` | Followers/media count, sampled averages and median, date window, sampled 30-day activity, engagement, account Insights in JSON |
| `creator_content_items` | Media ID, caption, publication date, REEL/STORY/POST/VIDEO/CAROUSEL type, likes/comments/Insights/hashtags; supplied transcript only |
| `integration_sync_logs` | Successful import plus profile/media/Insights provider status and measured latency when supplied |

`social_accounts` rows belong to a creator or a brand: `profile_id` + `profile_kind`
(migration `0011`; the ORM keeps `creator_id` as a synonym, so this creator import is
unchanged and writes `profile_kind = CREATOR`).

Unavailable numbers remain NULL; known zero values are retained. Account Insights
views are reporting-period metrics and are not written as lifetime `total_views`.
Per-media `views` are used for sampled averages; reach is not treated as views.
Engagement is mean known (likes + comments) per sampled post divided by followers.
Undefined or greater-than-one ratios remain NULL in the normalized field; the raw
ratio stays in JSON. Historical captures do not overwrite newer profile/content.

Manual profile fields, other-platform metadata, transcripts, brands and sponsorship
annotations are preserved. The adapter does not guess location, demographics,
sponsorship or brand mentions and does not store provider tokens in database JSON.
Profile image URLs longer than the existing 500-character field are retained
under `audience_summary.instagram.suggested_profile`, not truncated or used to
block the import. The skipped field and reason are recorded in source metadata.
Saved file imports do not establish new OAuth verification. Repeated imports upsert
content/account rows and append snapshots and sync logs.

## Saved JSON

From the project root:

```bash
backend/.venv/bin/python backend/tests/import_instagram_data.py \
  --creator-id <existing-creator-uuid> \
  --payload data/raw/social_connections/instagram/combined/28343405315268585.json
```

This commits an import. Use `creator_profiles.id`, not a user ID. Both saved
`instagram_api` payloads and direct normalized collections are supported.

## Brand accounts (D01)

A brand's professional account is read **once, for its profile and numbers**: no media,
Insights or content items. Same file, "Brand accounts" section:
`brand_profile_from_instagram(profile)`, `brand_profile_from_instagram_handle(handle)` and
`persist_brand_instagram(...)`.

| Table | Data saved |
| --- | --- |
| `social_accounts` | `profile_kind = BRAND`, `profile_id` = brand; Instagram user ID, username, URL, account type, OAuth verification; no tokens. Added by handle: handle and URL only, `external_account_id` NULL |
| `social_metric_snapshots` | Followers, media count; `platform_specific`: name, biography, picture, Instagram user ID, account type, **follows count**. None for an account added by handle |
| `integration_sync_logs` | `INSTAGRAM_BRAND_PROFILE`, SUCCESS; SKIPPED for an account added by handle |

Read from the Graph API `/me` at sign-in (`integrations/social_oauth/instagram.get_profile`).
That request does not ask for `website`, so the brand's website is not pre-filled from
Instagram; adding the field needs checking against Instagram Login first, because creator
sign-in uses the same request.

`persist_brand_instagram(db, *, brand_id, profile, verified_by_oauth, data_provenance,
token_expires_at=None)` finds the account by Instagram user ID, else by handle, refuses it with a
`ValueError` if another creator or brand has it, and flushes (the service commits). Brand
accounts keep no tokens and get no content items or matching. The profile read is a
`BrandAccountRead` (`app/schemas/integration.py`). Tests: `backend/tests/unit/test_brand_adapters.py`.
Full design: [brand-setup/BACKEND_IMPLEMENTATION.md](../brand-setup/BACKEND_IMPLEMENTATION.md) §7.
