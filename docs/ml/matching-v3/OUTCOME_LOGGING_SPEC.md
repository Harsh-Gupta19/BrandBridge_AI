# Outcome logging spec (Matching v3, spec section 12)

This is a **design only** document; there is no production code in v3. It defines what the product logs so that
future matching versions can be judged by real behaviour instead of AI judges.

## Goal

Every matching version so far (v1, v2, v3) was evaluated with AI judges. To replace AI labels with outcome labels,
the product must record what brands and creators actually do with each ranked pair, and which scorer produced the
rank they saw.

## Link to scores

- **One score row per pair.** Every event refers to the `match_scores` row the person saw, through
  `match_score_id`. That row already holds:
  - `campaign_id`, `creator_id`, `direction`;
  - `brand_side_score`, `creator_side_score`, `reciprocal_score`, `final_rank`;
  - `feature_version`, `model_version`, `scoring_profile`, `components`, `evidence`;
  - `run_id` (→ `match_runs.versions`).
- **One new field.** The **arm** is the scorer whose rank was shown: `B0` or `scoring-v3`, plus `shadow` for rows
  computed but not shown. Store it on the event, and on the score row as `scoring_profile` or in `components`.
- **Shadow rows.** During shadowing, both arms' score rows exist for the same pair. Events point to the row that was
  **shown**; the shadow row is kept for offline comparison.

## Events

| Event | When | Fields (in addition to the common fields) |
|---|---|---|
| `impression` | a creator card is rendered in Discover (brand) or Opportunities (creator) | `rank`, `arm`, `surface` (discover / opportunities / search), `page`, `below_gate_badge` (bool) |
| `profile_view` | the person opens the other side's profile or campaign | `dwell_ms` (time on the page, capped at 10 min) |
| `shortlist` | the brand adds or removes the creator on a shortlist | `action` (add / remove) |
| `invite` | the brand sends an invitation or proposal | `offered_pay_inr` (per creator, as sent), `deal_model` |
| `accept` / `decline` | the creator answers | `reason` from a fixed list: `pay`, `timing`, `content_fit`, `other` (decline only; optional on accept) |
| `completion` | the collaboration is closed | `on_time` (yes / no) |
| `brand_rating` | the brand rates the collaboration | `rating` 1–5 |

**Common fields on every event:**
- `event_id` (UUID), `event_type`, `ts` (UTC);
- `match_score_id`, `campaign_id`, `creator_id`, `arm`;
- `actor_role` (brand / creator) and `actor_user_id`;
- `session_id`, a random per-session id that is not linkable to a device.

**Storage:** an append-only table `match_events`, written only by the backend.
- Events can be corrected only by a later event; rows are never updated in place.
- Index it on `(campaign_id, creator_id)` and on `(match_score_id)`.
- Retain it as long as the collaboration records.

## What is never stored

- No message text, brief text, captions or notes. `reason` is the fixed code only. A free-text "other" is not
  collected in v1 of the log.
- No handles or names in event rows; ids only.
- No tokens or credentials.
- No data from external social APIs in event rows.

## Derived labels (offline, later)

| Label | Definition |
|---|---|
| brand interest | shortlist or invite within 14 days of an impression |
| mutual | invite followed by accept |
| creator-side | accept vs decline, with the reason |
| quality | completion on time, plus brand_rating ≥ 4 |

**Position bias:** analyses must correct for it. Impressions record the rank and surface, so inverse-propensity or
interleaving estimates are possible.

## Rollout

1. **Log only, with B0 live, for 4–8 weeks.** Establish base rates per surface and rank: click-through, shortlist,
   invite and accept rates, and decline reasons. scoring-v3 runs in shadow; its rows are stored but not shown.
2. **Interleaving of B0 and the winner** (scoring-v3 = HY + no-posts fix, AWARENESS campaigns). Each list merges both
   arms by team-draft interleaving, and every impression records which arm contributed the slot. The first
   comparison is shortlist and invite credit per arm.
3. **Later, A/B testing by campaign.** Outcome labels (mutual, accept, quality) replace AI labels as the evaluation
   target. The decision rule is pre-registered as in v1–v3: one primary metric, a frozen analysis, one look.

## Privacy and access

- **Access:** events are product analytics about named users, so access follows the same role rules as the
  collaboration tables.
- **Exports:** exports for research use pseudonymous ids (HMAC with a local salt, as in the experiments) and
  aggregates only.
- **Retention:** a user's deletion removes their events, by cascade or anonymisation, as with their profile.
