# Bluesky Adapter Import

The separate adapter is `backend/app/adapters/bluesky/social_data_adapter.py`.
It follows the Bluesky mappings in the V4 database workbook and uses the same
SQLAlchemy database connection as YouTube (`DATABASE_URL` in the root `.env`).
No additional Supabase SDK or Bluesky credentials are required.

## Social Page

1. Start the backend and open `/api/v1/integrations/social/ui`.
2. Enter the Bluesky handle and an existing creator profile UUID.
3. Click Connect. A successful database commit shows a green confirmation and
   the number of posts saved. The response also contains the database row IDs.

The button shows a loading spinner while collection and import are running.
Bluesky controls are disabled until the request completes, including failures.
Errors appear in the result panel; success without a creator UUID explicitly
indicates that no database import was requested.

Without a creator UUID, the existing public lookup remains read-only.
`POST /api/v1/integrations/bluesky/connect` accepts
`{"handle": "mdsanghi.bsky.social", "creator_id": "<existing creator UUID>"}`.
Public lookup calls `GET /api/v1/integrations/bluesky/lookup?handle=<handle>`.
Both this route and the existing GET connect endpoint do not write database records.

This is public-data collection, not Bluesky OAuth or proof of ownership. Do not
use this development endpoint as an authenticated account-ownership claim.
Marketplace authentication and creator authorization must be enforced before
exposing it to untrusted users, as with the existing social import tools.

## Table Mapping

| Table | Data saved |
| --- | --- |
| `creator_profiles` | Available display name, bio, avatar, post languages, hashtag topics, content formats, and source metadata under `audience_summary.bluesky` |
| `social_accounts` | Platform, DID, handle, stable profile URL, public provenance, capture time, and sync status |
| `social_metric_snapshots` | Followers, total posts, sampled own posts, date window, average likes/replies, engagement, and platform-specific counters/diagnostics |
| `creator_content_items` | Own post URI, caption, publication date, media type, likes/replies/reposts/quotes, and source metadata |
| `integration_sync_logs` | Import status plus provider collection statuses, generic error categories, and latency when supplied |

`social_accounts` rows belong to a creator or a brand: `profile_id` + `profile_kind`
(migration `0011`; the ORM keeps `creator_id` as a synonym, so this creator import is
unchanged and writes `profile_kind = CREATOR`).

Manual creator values and unrelated YouTube metadata are preserved. The adapter
only refreshes profile fields it previously managed and that have not since
been edited. Existing content annotations are also preserved.

Views, audience demographics, country/city, OAuth tokens, verification, brand
mentions, and sponsorship are not invented. Unavailable numeric metrics stay
NULL, while observed zero counts stay zero. Reposts and other authors' posts
are excluded from content imports and sample statistics.

Engagement is mean interactions (likes + replies + reposts + quotes) per sampled
own post divided by followers. Only posts with all four counters known contribute.
Zero/unknown followers produce NULL. Ratios above one remain in platform JSON
but not the normalized engagement field, whose existing contract is 0 through 1.
Images/text map to POST, video to SHORT per the workbook, and other embeds to OTHER.
Sample-derived languages/topics/formats are not exhaustive profile attributes.

Repeated imports update the same account/content rows and append a new snapshot
and sync logs. Historical captures append snapshots without overwriting newer
account/profile/content data. A DID already linked to another creator is rejected.

## Saved JSON Import

From the project root, using the backend Python environment:

```bash
backend/.venv/bin/python backend/tests/import_bluesky_data.py \
  --creator-id <existing-creator-uuid> \
  --payload data/raw/social_connections/bluesky/combined/did_plc_hg7vlykxec5aifkkiyokpicy.json
```

This commits the import. Use a creator ID from `creator_profiles`, not `users`.
The saved payload must contain the Bluesky profile DID; raw and normalized
identities must agree. A profile with no posts can still save its account,
profile enrichment, metric snapshot, and sync logs.

## Brand accounts (D01)

A brand's account is read **once, for its public profile and numbers**: no posts or content
items. Same file, "Brand accounts" section: `brand_profile_from_bluesky(profile)` and
`persist_brand_bluesky(...)`.

| Table | Data saved |
| --- | --- |
| `social_accounts` | `profile_kind = BRAND`, `profile_id` = brand; DID (checked to be a valid `did:`), handle, profile URL, public provenance; no tokens |
| `social_metric_snapshots` | Followers, post count; `platform_specific`: name, description, avatar, DID, **follows count**, account created date, labels |
| `integration_sync_logs` | `BLUESKY_BRAND_PROFILE`, SUCCESS |

Read from the public `app.bsky.actor.getProfile` (`integrations/social_oauth/bluesky.get_profile`),
both when connecting and when adding by handle. Bluesky profiles have no website field.

`persist_brand_bluesky(db, *, brand_id, profile, verified_by_oauth, data_provenance,
token_expires_at=None)` finds the account by DID, else by handle, refuses it with a
`ValueError` if another creator or brand has it, and flushes (the service commits). Brand
accounts keep no tokens and get no content items or matching. The profile read is a
`BrandAccountRead` (`app/schemas/integration.py`). Tests: `backend/tests/unit/test_brand_adapters.py`.
Full design: [brand-setup/BACKEND_IMPLEMENTATION.md](../brand-setup/BACKEND_IMPLEMENTATION.md) §7.
