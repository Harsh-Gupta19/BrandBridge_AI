# preprocess_v2 — stats report

Aggregates only (no captions), train and validation of dataset_v1. Test is processed only by the Phase 9 script. Everything learned (segmenter counts, generic-tag candidates, domain list, hashtag prior) comes from train only.

| Item | Value |
|---|---|
| Built at | 2026-11-26T06:54:49.753257+00:00 |
| Git commit | `8774e88266be28f76931e8d3500c707c74bdf8ae` |
| Config sha256 | `dc671760e58271bbb8adecc59899ad541c7b34c093ad285fdff501c00691f474` |
| Link domains sha256 | `a77d4412e42c6e8c0eaf9bca5da23f1055ae91185389751b5476ef26ea62e274` |
| Tokenizer sha256 (pinned e5) | `0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39` |
| Dataset | dataset_v1 trainval `78edfc1ed2be8abe…` |
| Generic-tag candidates (for review) | 7 (applied: 7 reviewed) |

## Privacy check

Posts whose body, language input or any model input still holds an @handle or an email (anything other than `@user`): **0** of 91,317. Raw handles and removed-line text live only in features_private.parquet.

## Hand-check

150 stratified train posts (100 YouTube, 50 Instagram) checked by the project owner on the build of commit `b930243`: OK 150 (0.0% over-removed, 0.0% under-removed). Changes made after the check (Devanagari / keycap hashtags, truncated stored tags, the Links section, reviewed generic tags) are covered by golden tests.

## Hashtag and Links-section notes

- Platform-stored tags dropped as cut-off prefixes of a caption tag (mostly Devanagari cut at the first vowel sign): **8,085** tags in 2,770 posts. The stored lists come from the platform adapters (production, unchanged); Output01 merges these fragments today.
- Posts with a language hashtag (feature for the language model only): 10.4%; language hashtags learned from train: 172.
- Posts with a Links section: 22.1%.


## Lengths and truncation

| Platform | Split | Posts | Chars raw (median / p90) | Chars body | Body tokens | Truncated 128 | 256 | 512 |
|---|---|---|---|---|---|---|---|---|
| INSTAGRAM | train | 27,490 | 201 / 311 | 109 / 183 | 31 / 50 | 2.6% | 0.9% | 0.0% |
| INSTAGRAM | validation | 5,962 | 213 / 328 | 113 / 189 | 32 / 52 | 3.6% | 2.4% | 0.7% |
| YOUTUBE | train | 47,517 | 776 / 2881 | 547 / 2163 | 148 / 587 | 59.7% | 35.4% | 13.5% |
| YOUTUBE | validation | 10,348 | 870 / 2802 | 627 / 2315 | 170 / 621 | 64.4% | 39.5% | 14.5% |

## Lines removed per rule

Share of posts with at least one removal by the rule, and removed lines per post.

| Platform | Split | Any removal | timestamp_chapter | social_contact | subscribe_ask | gear_music_credits | legal_disclaimer | link_only | repeated_line |
|---|---|---|---|---|---|---|---|---|---|
| INSTAGRAM | train | 0.2% | 0.0% (0.00) | 0.0% (0.00) | 0.0% (0.00) | 0.0% (0.00) | 0.0% (0.00) | 0.0% (0.00) | 0.1% (0.00) |
| INSTAGRAM | validation | 0.4% | 0.0% (0.00) | 0.0% (0.00) | 0.0% (0.00) | 0.0% (0.00) | 0.0% (0.00) | 0.0% (0.00) | 0.3% (0.01) |
| YOUTUBE | train | 59.0% | 3.6% (0.36) | 23.5% (0.64) | 28.4% (0.36) | 7.9% (0.11) | 11.0% (0.18) | 17.1% (0.74) | 24.9% (0.76) |
| YOUTUBE | validation | 62.0% | 3.3% (0.36) | 24.2% (0.66) | 26.8% (0.35) | 7.2% (0.10) | 11.5% (0.17) | 17.4% (0.93) | 24.7% (0.63) |

Disclosure and coupon lines are never removed (property-tested). Lines that carry commercial links (marketplace, affiliate, payment, shop) are kept and typed.

## Hashtags (mean per post)

| Platform | Split | All | Disclosure | Generic | Content | In Tags section (256) |
|---|---|---|---|---|---|---|
| INSTAGRAM | train | 6.79 | 0.12 | 0.30 | 6.37 | 5.62 |
| INSTAGRAM | validation | 7.04 | 0.11 | 0.25 | 6.67 | 5.65 |
| YOUTUBE | train | 9.65 | 0.02 | 0.68 | 8.95 | 2.79 |
| YOUTUBE | validation | 11.51 | 0.01 | 0.69 | 10.81 | 2.65 |

## Links

| Platform | Split | Links | Typed (list or pattern) | Shortened | Not `other` | Affiliate-flagged |
|---|---|---|---|---|---|---|
| INSTAGRAM | train | 21 | 38.1% | 9.5% | 38.1% | 0.0% |
| INSTAGRAM | validation | 3 | 100.0% | 66.7% | 100.0% | 0.0% |
| YOUTUBE | train | 126,831 | 86.8% | 15.1% | 85.3% | 17.4% |
| YOUTUBE | validation | 29,959 | 88.7% | 9.4% | 87.6% | 23.7% |

**Typed-link coverage, all posts: 87.2%** (target ≥ 90.0%: **not met**). The committed list holds only domains used by ≥ 5 train creators plus public platforms; the rest are creator-owned or rare domains typed by path patterns or left `other`. Shortener services are typed `shortener` (never expanded).

Untyped remainder by URL shape (TLD class | path depth | query); no domain names:

| URL shape | Links |
|---|---|
| .com | domain only | no query | 5,157 |
| other TLD | 1 path segment | no query | 3,385 |
| .co | 1 path segment | no query | 1,763 |
| .com | 1 path segment | no query | 1,578 |
| .in | domain only | no query | 1,433 |
| .com | 2+ path segments | no query | 1,040 |
| other TLD | 2+ path segments | no query | 876 |
| .com | 2+ path segments | query | 805 |
| .org | domain only | no query | 676 |
| .in | 1 path segment | no query | 505 |
| .me | 2+ path segments | no query | 401 |
| other TLD | domain only | no query | 366 |
| .me | 1 path segment | no query | 233 |
| .com | 1 path segment | query | 224 |
| .in | 1 path segment | query | 197 |
| .in | 2+ path segments | no query | 171 |
| .org | 1 path segment | no query | 164 |
| .co | domain only | no query | 159 |
| .com | domain only | query | 143 |
| .co | 2+ path segments | query | 130 |
| .co | 2+ path segments | no query | 93 |
| .net | domain only | no query | 84 |
| .info | domain only | no query | 81 |
| .io | 1 path segment | no query | 73 |
| .co | domain only | query | 68 |
| .app | domain only | no query | 61 |
| other TLD | domain only | query | 54 |
| .org | 2+ path segments | no query | 44 |
| .org | 1 path segment | query | 34 |
| .net | 2+ path segments | no query | 28 |
| .io | 2+ path segments | no query | 21 |
| other TLD | 2+ path segments | query | 18 |
| .in | 2+ path segments | query | 10 |
| .io | domain only | no query | 8 |
| other TLD | 1 path segment | query | 7 |
| .net | 1 path segment | no query | 6 |
| unparseable | 5 |
| .in | domain only | query | 5 |
| .me | 1 path segment | query | 3 |
| .app | 2+ path segments | query | 2 |
| .app | 1 path segment | no query | 2 |
| .org | 2+ path segments | query | 2 |
| .net | 2+ path segments | query | 2 |
| .info | 1 path segment | no query | 1 |
| .app | 2+ path segments | no query | 1 |
| .org | domain only | query | 1 |
| .co | 1 path segment | query | 1 |
| .io | 1 path segment | query | 1 |

## Gate and empty bodies

| Platform | Split | gate_unclear | body_empty | body_empty with content tags (not gated) |
|---|---|---|---|---|
| INSTAGRAM | train | 0.1% | 0.1% | 7 |
| INSTAGRAM | validation | 0.0% | 0.0% | 0 |
| YOUTUBE | train | 0.0% | 0.7% | 325 |
| YOUTUBE | validation | 0.0% | 0.4% | 43 |

How body-empty posts with content tags are labelled (category, top 5 per split):

| Split | Posts | Top categories |
|---|---|---|
| train | 332 | `travel` 137, `music_and_dance` 58, `food_and_cooking` 30, `health_and_wellness` 28, `fashion` 19 |
| validation | 43 | `music_and_dance` 23, `travel` 5, `fashion` 4, `kids_and_parenting` 3, `beauty_and_personal_care` 2 |

## Signal checks

| Platform | Label | Posts | Signal in features (disclosure / affiliate / coupon / shop link) | …of those, also in model input 128 | 256 | 512 |
|---|---|---|---|---|---|---|
| INSTAGRAM | affiliate_marketplace | 118 | 15.3% | 66.7% | 94.4% | 100.0% |
| INSTAGRAM | brand_sponsored | 3,977 | 96.6% | 99.5% | 99.9% | 100.0% |
| YOUTUBE | affiliate_marketplace | 2,221 | 62.1% | 91.4% | 97.9% | 99.5% |
| YOUTUBE | brand_sponsored | 475 | 91.6% | 94.3% | 98.9% | 99.8% |

A commercial post without any signal is a labelling or caption limit, not a preprocessing loss: disclosure and coupon lines and commercial links are never removed. A signal missing from the model input is lost to head truncation (it sits late in a long caption); the features keep it.

Category keywords (the d1 subject-tag regexes of the labelled category) found **only** in removed lines (not in the kept body nor in the Tags section):

| Platform | Split | Posts with a keyword | Only in removed lines | Rate |
|---|---|---|---|---|
| INSTAGRAM | train | 15,269 | 0 | 0.0% |
| INSTAGRAM | validation | 3,553 | 0 | 0.0% |
| YOUTUBE | train | 30,351 | 432 | 1.4% |
| YOUTUBE | validation | 6,895 | 126 | 1.8% |

By removing rule (a post can count under more than one):

| Rule | Posts |
|---|---|
| legal_disclaimer | 377 |
| social_contact | 71 |
| timestamp_chapter | 54 |
| subscribe_ask | 39 |
| link_only | 19 |
| gear_music_credits | 2 |

### Chapter-title decision

Rule: if a category keyword appears **only** in removed chapter lines for more than 2% of YouTube train/validation posts, the default becomes `titles_one_line` (strip timestamps, keep chapter titles as one line) and `remove` becomes the Phase 6 ablation.

| Split | YouTube posts (labelled category) | Keyword only in chapter lines | Rate |
|---|---|---|---|
| train | 47,517 | 50 | 0.1% |
| validation | 10,348 | 4 | 0.0% |
| train + validation | 57,865 | 54 | 0.1% |

**Decision: `remove`** (0.1% ≤ 2%). The other mode stays available as the config switch `chapter_mode` for Phase 6.
