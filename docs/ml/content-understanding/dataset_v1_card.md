# dataset_v1 — dataset card

Research only (see [PLAN.md](PLAN.md)). Aggregated counts; no captions. Test is shown as counts only and the test file stays sealed until the Phase 9 one-time test run.

## Identity

| Item | Value |
|---|---|
| Exported at (UTC) | 2026-11-26T02:46:16.177522+00:00 |
| Git commit | `8f91a599e8605b8892bf4b2dc27db6567767cc58` (dirty: False) |
| Source | local PostgreSQL: annotation.content_post_annotations (current rows) |
| Split | creator_profiles.ml_split |
| Field states | field_state_v1 (run `freeze_prep_2026-11-26_field_state`) |
| Taxonomy | `brandbridge_taxonomy_v1_1_draft_defs_d1.json` sha256 `ae44cc730dda29dfe602f54d92ad3f7f431f95ffb457a42b290edc99915f831b` |
| Encoder (for later phases) | `intfloat/multilingual-e5-small@fd1525a9fd15316a2d503bf26ab031a61d056e98` |
| Creator ids | pseudonymised (HMAC-SHA256, local salt not exported) |
| `dataset_v1_trainval.parquet` | 91,317 rows, sha256 `78edfc1ed2be8abee1b5bda5754eaca4362eea05fea7e6ebf847f652063f177f` |
| `dataset_v1_test.parquet` | 7,060 rows, sha256 `7e1a43d56f8bcc0cb72aeb2a8adee070b8a93d60e6628deb153c732efeb658c7` (sealed) |

## Posts and creators

| Split | Creators with annotated posts | YT | IG pub | IG syn | Posts |
|---|---|---|---|---|---|
| train | 1,127 | 47,517 | 2,156 | 25,334 | 75,007 |
| validation | 240 | 10,348 | 371 | 5,591 | 16,310 |
| test | 234 | 4,657 | 258 | 2,145 | 7,060 |

YT = YouTube (all public), IG pub = public Instagram, IG syn = synthetic Instagram. Platform and provenance are confounded: Instagram is mostly synthetic, so every Instagram result must say so.

**Profile-split creators (all):** train 1,154, validation 247, test 247.

**Test-creator coverage:** 234 of 247 profile-test creators have at least one annotated test post (239 test creators have any post).

## Label source

| Split | imported (`label_source`) | AI-finalised (`label_source`) | imported (`label_source_pre_freeze`) | AI-finalised (`label_source_pre_freeze`) |
|---|---|---|---|---|
| train | 36,928 | 38,079 | 37,201 | 37,806 |
| validation | 8,109 | 8,201 | 8,162 | 8,148 |
| test | 2,161 | 4,899 | 2,176 | 4,884 |

AI-finalised and imported labels count equally (weight 1.0). AI-finalised is not human verification. The C041 step re-labelled 341 imported rows as AI-finalised (the second-pass writer's rule); `label_source_pre_freeze` keeps each post's source before the freeze prep, and the earlier versions are kept in history.

## Field states and masks

| Dimension | State | Mask reason | train | validation | test |
|---|---|---|---|---|---|
| category | labeled | — | 75,007 | 16,310 | 7,060 |
| subcategory | labeled | — | 73,733 | 16,082 | 6,800 |
| subcategory | not_annotated | pending_review | 300 | 62 | 12 |
| subcategory | not_annotated | reviewed_empty:insufficient_evidence | 955 | 161 | 248 |
| subcategory | not_annotated | reviewed_empty:no_applicable_existing_label | 19 | 5 | 0 |
| subject_tags | labeled | — | 37,015 | 8,052 | 3,969 |
| subject_tags | not_annotated | category_adjudication_required | 66 | 15 | 2 |
| subject_tags | not_annotated | never_reviewed | 35,652 | 7,784 | 2,107 |
| subject_tags | not_annotated | requires_semantic_review | 24 | 7 | 0 |
| subject_tags | reviewed_empty | insufficient_evidence | 987 | 168 | 546 |
| subject_tags | reviewed_empty | no_applicable_existing_label | 1,224 | 279 | 429 |
| subject_tags | reviewed_empty | no_applicable_existing_label_after_category_adjudication | 39 | 5 | 7 |
| editorial_format | labeled | — | 43,601 | 9,578 | 4,188 |
| editorial_format | not_annotated | never_reviewed | 29,060 | 6,289 | 1,912 |
| editorial_format | not_annotated | requires_semantic_review | 33 | 4 | 0 |
| editorial_format | reviewed_empty | insufficient_evidence | 1,833 | 351 | 919 |
| editorial_format | reviewed_empty | no_applicable_existing_label | 480 | 88 | 41 |
| intent | labeled | — | 67,468 | 14,915 | 6,383 |
| intent | not_annotated | not_applicable | 718 | 115 | 46 |
| intent | not_annotated | promote_ambiguous | 6,821 | 1,280 | 631 |
| commercial_intent | labeled | — | 74,267 | 16,215 | 6,972 |
| commercial_intent | not_annotated | reviewed_unresolved | 740 | 95 | 88 |
| language | labeled | — | 75,007 | 16,310 | 7,060 |

`labeled` is used for training and scoring; `not_annotated` is masked for that dimension; `reviewed_empty` (tags, formats) is kept but never used as a negative: tags and formats are positives-only. Category `unclear` is labeled as the gate label: excluded from 14-class training and scoring, used only to evaluate the gate.

**Gate label `unclear` (category):** train 0, validation 0, test 162.

## Support policy

Trainable: ≥50 train posts from ≥10 creators. Measurable: ≥20 posts from ≥5 creators in validation **and** in test. Trainable but not measurable: trained, reported as low support, left out of headline macro-F1.

| Dimension | Labels | Trainable | Evaluated-only | Trainable + measurable | Trainable, low support |
|---|---|---|---|---|---|
| category | 14 | 14 | 0 | 14 | 0 |
| subcategory | 74 | 74 | 0 | 51 | 23 |
| subject_tags | 90 | 90 | 0 | 56 | 34 |
| editorial_format | 16 | 16 | 0 | 15 | 1 |
| intent | 7 | 7 | 0 | 7 | 0 |
| commercial_intent | 4 | 4 | 0 | 4 | 0 |
| language | 5 | 5 | 0 | 5 | 0 |

### Labels below the policy (posts / creators per split)

| Dimension | Label | Status | train | validation | test |
|---|---|---|---|---|---|
| subcategory | `beauty_and_personal_care__grooming` | trainable | 144 / 55 | 22 / 13 | 8 / 6 |
| subcategory | `beauty_and_personal_care__beauty_and_personal_care_other` | trainable | 240 / 104 | 60 / 25 | 3 / 3 |
| subcategory | `fashion__accessories_and_jewellery` | trainable | 414 / 83 | 60 / 21 | 13 / 9 |
| subcategory | `fashion__tailoring_and_sewing` | trainable | 698 / 28 | 327 / 12 | 101 / 4 |
| subcategory | `fashion__fashion_other` | trainable | 262 / 81 | 47 / 13 | 19 / 4 |
| subcategory | `tech_and_gadgets__tech_news` | trainable | 201 / 33 | 19 / 8 | 15 / 6 |
| subcategory | `tech_and_gadgets__tech_and_gadgets_other` | trainable | 257 / 93 | 71 / 25 | 19 / 4 |
| subcategory | `music_and_dance__theatre_and_stage` | trainable | 226 / 14 | 20 / 4 | 17 / 8 |
| subcategory | `music_and_dance__music_and_dance_other` | trainable | 59 / 36 | 6 / 6 | 8 / 6 |
| subcategory | `film_and_tv__horror_and_story_narration` | trainable | 405 / 35 | 36 / 7 | 13 / 6 |
| subcategory | `film_and_tv__film_and_tv_other` | trainable | 58 / 26 | 14 / 6 | 2 / 2 |
| subcategory | `kids_and_parenting__parenting_and_baby_care` | trainable | 812 / 102 | 191 / 21 | 11 / 5 |
| subcategory | `kids_and_parenting__rhymes_and_kids_music` | trainable | 507 / 21 | 24 / 5 | 1 / 1 |
| subcategory | `kids_and_parenting__kids_and_parenting_other` | trainable | 193 / 77 | 40 / 17 | 4 / 3 |
| subcategory | `education_and_finance__business_and_entrepreneurship` | trainable | 159 / 39 | 17 / 8 | 6 / 4 |
| subcategory | `education_and_finance__exam_preparation` | trainable | 351 / 42 | 95 / 19 | 16 / 5 |
| subcategory | `education_and_finance__personal_finance_and_investing` | trainable | 314 / 39 | 5 / 4 | 14 / 4 |
| subcategory | `education_and_finance__education_and_finance_other` | trainable | 210 / 74 | 53 / 22 | 4 / 4 |
| subcategory | `spirituality_and_motivation__religion_and_devotion` | trainable | 265 / 58 | 22 / 4 | 56 / 15 |
| subcategory | `spirituality_and_motivation__spiritual_practice_and_philosophy` | trainable | 298 / 34 | 19 / 3 | 20 / 7 |
| subcategory | `spirituality_and_motivation__spirituality_and_motivation_other` | trainable | 134 / 65 | 26 / 17 | 3 / 2 |
| subcategory | `other__art_and_crafts` | trainable | 281 / 34 | 59 / 9 | 5 / 4 |
| subcategory | `other__gaming` | trainable | 283 / 33 | 28 / 9 | 2 / 2 |
| subject_tags | `acne` | trainable | 175 / 74 | 35 / 16 | 5 / 3 |
| subject_tags | `hair_growth_and_hair_fall` | trainable | 293 / 97 | 47 / 18 | 17 / 11 |
| subject_tags | `blouse_and_neck_designs` | trainable | 348 / 35 | 216 / 11 | 24 / 3 |
| subject_tags | `budget_fashion_hauls` | trainable | 479 / 80 | 66 / 24 | 18 / 10 |
| subject_tags | `seasonal_wear` | trainable | 320 / 54 | 36 / 9 | 5 / 3 |
| subject_tags | `beaches` | trainable | 147 / 45 | 32 / 16 | 12 / 6 |
| subject_tags | `camping` | trainable | 198 / 42 | 8 / 5 | 6 / 3 |
| subject_tags | `road_trips` | trainable | 278 / 71 | 85 / 16 | 7 / 5 |
| subject_tags | `train_and_bus_journeys` | trainable | 446 / 70 | 67 / 14 | 13 / 8 |
| subject_tags | `repair` | trainable | 335 / 37 | 59 / 8 | 38 / 4 |
| subject_tags | `remix` | trainable | 464 / 92 | 128 / 20 | 8 / 4 |
| subject_tags | `husband_wife_comedy` | trainable | 106 / 23 | 18 / 4 | 5 / 3 |
| subject_tags | `jokes` | trainable | 195 / 31 | 50 / 6 | 11 / 5 |
| subject_tags | `pranks` | trainable | 51 / 22 | 60 / 4 | 5 / 3 |
| subject_tags | `ghost_and_haunted` | trainable | 154 / 17 | 2 / 2 | 21 / 7 |
| subject_tags | `alphabet_and_phonics` | trainable | 253 / 45 | 15 / 8 | 4 / 3 |
| subject_tags | `animals` | trainable | 182 / 55 | 42 / 12 | 19 / 11 |
| subject_tags | `baby_names` | trainable | 128 / 16 | 130 / 5 | 0 / 0 |
| subject_tags | `cartoons` | trainable | 251 / 39 | 22 / 4 | 68 / 5 |
| subject_tags | `counting_and_numbers` | trainable | 170 / 33 | 15 / 9 | 2 / 2 |
| subject_tags | `english_learning` | trainable | 188 / 32 | 32 / 13 | 17 / 5 |
| subject_tags | `investing_and_markets` | trainable | 148 / 21 | 2 / 2 | 0 / 0 |
| subject_tags | `maths` | trainable | 178 / 29 | 36 / 11 | 2 / 1 |
| subject_tags | `science` | trainable | 182 / 52 | 109 / 20 | 11 / 8 |
| subject_tags | `gifts` | trainable | 160 / 77 | 41 / 21 | 7 / 5 |
| subject_tags | `home_cleaning_and_organising` | trainable | 116 / 50 | 19 / 12 | 3 / 2 |
| subject_tags | `morning_and_daily_routine` | trainable | 361 / 97 | 36 / 18 | 13 / 10 |
| subject_tags | `puja_and_rituals` | trainable | 127 / 60 | 25 / 13 | 12 / 9 |
| subject_tags | `village_life` | trainable | 96 / 37 | 44 / 13 | 11 / 5 |
| subject_tags | `weddings` | trainable | 162 / 65 | 18 / 9 | 31 / 8 |
| subject_tags | `success_and_confidence` | trainable | 120 / 52 | 14 / 11 | 33 / 22 |
| subject_tags | `cars_and_bikes` | trainable | 250 / 50 | 56 / 12 | 17 / 10 |
| subject_tags | `drawing_and_painting` | trainable | 205 / 24 | 34 / 5 | 2 / 1 |
| subject_tags | `mobile_games` | trainable | 133 / 20 | 4 / 3 | 1 / 1 |
| editorial_format | `haul_and_try_on` | trainable | 375 / 88 | 62 / 25 | 15 / 9 |

## Extensibility held-out labels

| Dimension | Label | Train posts / creators | Validation posts / creators | Test posts / creators | ≥200 train, ≥50 val, ≥10 creators |
|---|---|---|---|---|---|
| subcategory | `food_and_cooking__restaurants_and_eating_out` | 895 / 141 | 266 / 32 | 139 / 32 | yes |
| subject_tags | `street_food` | 537 / 121 | 128 / 27 | 127 / 33 | yes |
| editorial_format | `comparison` | 1827 / 414 | 334 / 85 | 134 / 58 | yes |

## Prose groups (exact prose after hashtag removal)

| Item | Count |
|---|---|
| Posts with prose / without (hashtag-only or empty) | 98,046 / 331 |
| Prose groups / repeated groups | 80,406 / 3,812 |
| Posts in repeated groups | 21,452 |
| Groups annotated in more than one split (posts) | 1,758 (15,451) |
| Posts whose prose crosses splits among ALL posts (annotated or not) | 16,337 |
| validation posts whose prose is also annotated in train | 2,915 of 16,310 |
| test posts whose prose is also annotated in train | 1,108 of 7,060 |

Training uses `sample_weight` = 1/n within (prose group, split). Cross-split groups are flagged, not moved; they are excluded from the prose-unseen slice.

## published_at and has_title

| Platform | Provenance | Split | valid | missing | invalid |
|---|---|---|---|---|---|
| INSTAGRAM | PUBLIC_OBSERVABLE | test | 258 | 0 | 0 |
| INSTAGRAM | PUBLIC_OBSERVABLE | train | 2,156 | 0 | 0 |
| INSTAGRAM | PUBLIC_OBSERVABLE | validation | 371 | 0 | 0 |
| INSTAGRAM | SYNTHETIC | test | 2,145 | 0 | 0 |
| INSTAGRAM | SYNTHETIC | train | 25,334 | 0 | 0 |
| INSTAGRAM | SYNTHETIC | validation | 5,591 | 0 | 0 |
| YOUTUBE | PUBLIC_OBSERVABLE | test | 4,657 | 0 | 0 |
| YOUTUBE | PUBLIC_OBSERVABLE | train | 47,517 | 0 | 0 |
| YOUTUBE | PUBLIC_OBSERVABLE | validation | 10,348 | 0 | 0 |

Invalid = before the platform's launch or after the export time.

**has_title (YouTube):** 0 of 62,522. No annotated post stores a title (`metrics_json.title` is absent), so the caption is the description only; posts the app syncs later put the title first.

## Label-noise notes (not fixed: annotation is closed)

| Note | Count |
|---|---|
| Posts whose subject tag repeats their subcategory (2 pairs: `family_and_relationships`~`lifestyle_and_daily_life__family_and_relationships`, `religion_and_devotion`~`spirituality_and_motivation__religion_and_devotion`) | 858 |
| Repeated prose groups with conflicting category labels | 78 |
| Repeated prose groups with conflicting subcategory labels | 491 |
| Repeated prose groups with conflicting subject_tags labels | 318 |
| Repeated prose groups with conflicting editorial_format labels | 390 |
| Repeated prose groups with conflicting intent labels | 677 |
| Repeated prose groups with conflicting language labels | 103 |
| Repeated prose groups with conflicting commercial_intent labels (hashtags can change it; for information) | 65 |

## Other notes

- Freeze prep run `freeze_prep_2026-11-26`, three steps, each one transaction with a count check: `_c041`, `_t005_corrections`, `_field_state`. Every change is a new annotation version; history kept (251,588 rows, 98,377 current).
- Freeze-prep scripts archive (local `.local` scripts, reports, pre-change backups; not in git; kept next to dataset_v1 on the private Drive folder): `archive/freeze_prep_2026-11-26_scripts.tar.gz`, 16 files, sha256 `94932c8991895fbc9f4bc8b8b5584857952c88c3d360a0fd039afe3cdbd12e05`.
- Re-export 2026-11-26 (`--replace-verified`): added `label_source_pre_freeze` only; without it both files reproduced the previous SHA-256 byte for byte (labels, states and masks unchanged). Previous files and manifest are in `dataset_v1/superseded/`.
- C041 (missing tags/formats second pass) saved for all 500 posts (474 train/validation, 26 test): 384 fills (186 tags, 198 formats), 272 review-only decisions. 42 posts whose rows changed after the writer's baseline export were validated against their current rows (`--current-snapshot`); fills were applied on top of the live rows; 0 field decisions skipped, 0 wrong-home decisions excluded (the 3 earlier failures came from category changes made after the export).
- C041 `category_adjudication_required` (subject tags): 10 posts ({'train': 9, 'test': 1}); not adjudicated, current category kept, tags masked (`not_annotated`). Train/validation post ids: `07095be5-07ef-594b-b411-51337b82c6ed`, `07e63c49-d1d3-52a5-8058-ebc9325d1632`, `083d855a-cd82-5e25-9d51-0ed3bf638f2b`, `08bb6b39-fc78-567d-b0f2-0066aa532907`, `08bd46f9-70b6-5da8-9873-0c502db75b0b`, `08ee4c20-e4e5-58ab-96bc-7b48edad1991`, `094452ec-78db-55ec-ae9f-139b1bb1ef34`, `0988d4f0-92ed-52db-bf66-2eb5ff58b97c`, `0c25fb6e-d3ec-5f84-8402-e0327368a3d2`; test: 1 (count only).
- T005: 2 reviewed test corrections applied (one formats field, one tags field); prior versions kept.
- Test drafts T006 (280), T007 (48), T008 (180) and T037 (396; 43 required independent reviews missing) were not saved; files left on disk. Second-pass B042/A043 not saved. Test stays at 7,060 annotated posts.
- Intent masked with commercial intent `organic`: 258 posts (239 promote-null without review, 2 of the 212 test intentional blanks, 17 not_applicable), ids in `data/content_understanding/aux/intent_masked_organic_post_ids.txt` for later re-annotation.
- Taxonomy v1.2 notes: the 2 subject tags that repeat a subcategory are listed in [taxonomy_v1_2_notes.md](taxonomy_v1_2_notes.md).
- The experiment taxonomy records `source_taxonomy_json_sha256` 9155…; today's production file has a different hash but identical ids, kinds, parents, order and label indexes (checked by a unit test).
- Language `unclear` is a labeled class (5 language classes).
