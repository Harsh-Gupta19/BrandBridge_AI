# YouTube Adapter Import

The social page can enrich an existing creator profile and save YouTube evidence
using the creator's profile UUID. The creator must already exist in the database.
Use the root `.env` for `DATABASE_URL` and Google integration settings.

## From the Social Page

1. Start the backend or the VS Code debug configuration.
2. Open `http://127.0.0.1:8000/api/v1/integrations/social/ui`.
3. Enter the exact YouTube `@handle` or channel ID.
4. Enter an existing **Creator profile UUID**.
5. Click **Connect with Google** and authorize the Google/Brand Account that owns
   the entered channel.
6. After collection and database commit, the callback page shows
   **Saved to database successfully.**

Without a creator UUID, the callback only saves the combined JSON file.
The callback passes trusted OAuth verification and token expiry to the adapter.
It collects per-video Analytics using the IDs of the sampled videos.

## Mapped Tables

| Table | Mappings |
| --- | --- |
| `creator_profiles` | Display name, bio, coarse country/location, categories, declared languages, tags/hashtags as topics, observed content-format heuristics, profile image, audience report metadata, profile version |
| `social_accounts` | Platform/channel ID, verified handle and URL, granted scopes, trusted OAuth verification, live token expiry, collection-time last sync, SUCCESS/PARTIAL provider status |
| `social_metric_snapshots` | Original capture time, channel totals, sample size and publication-date window, averages/median including known zeros, fraction engagement rate, sampled 30-day activity, Analytics/derived metrics/diagnostics/provenance in JSONB |
| `creator_content_items` | Video ID/account linkage, duration-based format heuristic, title and description, supplied transcript, publication date, positive paid-placement evidence, raw/normalized statistics and Analytics, tags/languages and derived values |
| `integration_sync_logs` | One successful DB import log plus provider/report-level status and sanitized errors; latency only when supplied by the collector |

The adapter validates provider/channel identity and video ownership before writing.

`social_accounts` rows belong to a creator or a brand: `profile_id` + `profile_kind`
(migration `0011`; the ORM keeps `creator_id` as a synonym, so this creator import is
unchanged and writes `profile_kind = CREATOR`).
Known zero metrics are retained. Missing counts and undefined engagement stay NULL.
Channel lifetime metrics and date-window Analytics remain separate.

## Profile Merge Rules

The creator ID identifies an existing profile; it does not create a user or profile.
Empty fields are enriched automatically. Values previously filled by this adapter
can be refreshed until the creator manually changes them. Existing display names,
edited bios, categories and other non-empty creator values are preserved.

Suggested values, original topic URLs, audience report availability and field sources
are retained under `creator_profiles.audience_summary.youtube`. This permits seeing
the imported suggestions without replacing manually entered values. The profile's
row-level provenance is preserved because its fields can have mixed sources.

The topic-category mapping is a small deterministic mapping, not an AI classifier.
Unmapped topics remain in the source metadata. Country Analytics describes viewer
activity; it does not set the creator's home country or city.

## Reimports and Unknown Fields

Saved payloads can still be imported through `backend/tests/import_youtube_data.py`.
Raw and normalized payload fields are supported. A file import does not establish
new OAuth verification or recreate credentials.

Video IDs are deduplicated in the sample and existing account/video rows are updated.
Every import adds a snapshot and import/report logs. Older payloads do not replace
newer account, video or profile values, but may add a historical snapshot.
An existing transcript, sponsorship evidence and manual annotations are preserved
when upstream data provides no replacement evidence.

SHORT is a duration-based <=180-second heuristic, not official YouTube classification.
The mapping basis is recorded in JSONB. A positive paid-placement flag maps to
SPONSORED; absent or false flags do not prove that a video is organic.

These fields remain outside this import:

- City, rates, availability, preferences and other creator-entered marketplace data.
- Caption retrieval: no additional OAuth scopes or transcript download workflow was added.
- Encrypted access/refresh token storage: no encryption key-management mechanism was added.
- AI-generated headlines, brand detection and embeddings/clusters.
- Matching evidence, agreements and collaboration outcomes, which require their own context.

No schema migration is needed for these mappings. The original
[mapping audit](youtube-adapter-mapping-audit.md) remains the historical analysis;
this document describes the implemented behavior.

## Brand accounts (D01)

A brand's channel is read **once, for its profile and numbers**: no videos, Analytics,
transcripts or content items. Same file, "Brand accounts" section:
`brand_profile_from_youtube(channel, handle)` and `persist_brand_youtube(...)`.

| Table | Data saved |
| --- | --- |
| `social_accounts` | `profile_kind = BRAND`, `profile_id` = brand; channel ID, handle (custom URL), `@handle` URL, `account_type = CHANNEL`, OAuth verification; no tokens |
| `social_metric_snapshots` | Subscribers (NULL when the channel hides them), videos, **total views**; `platform_specific`: name, about, picture, country, channel ID, custom URL, channel start date, default language, topic categories |
| `integration_sync_logs` | `YOUTUBE_BRAND_PROFILE`, SUCCESS (SKIPPED when nothing was read) |

Read from `verify_authorized_channel()` at sign-in, or from the public lookup when a brand adds
a channel by handle. The public lookup has no statistics, so those numbers stay NULL.

`persist_brand_youtube(db, *, brand_id, profile, verified_by_oauth, data_provenance,
token_expires_at=None)` finds the account by channel ID, else by handle, refuses it with a
`ValueError` if another creator or brand has it, and flushes (the service commits). Brand
accounts keep no tokens and get no content items or matching. The profile read is a
`BrandAccountRead` (`app/schemas/integration.py`). Tests: `backend/tests/unit/test_brand_adapters.py`.
Full design: [brand-setup/BACKEND_IMPLEMENTATION.md](../brand-setup/BACKEND_IMPLEMENTATION.md) §7.
