# Taxonomy audit and v1.1 draft

Read-only audit, 21 November 2026. Branch `feature/mohit-work-2026-11-12` compared with
`origin/main` (`2ac7739`). No code, migration, database or the v1.0 file was changed. Source of
truth: `experiments/output_01/taxonomies/user_taxonomy_v1_0.json` (v1.0).

## Summary

1. 68 label lists were found: 24 on the branch, 17 in main's code, 27 in stored data. Only the
   branch's taxonomy, its runtime catalog and the annotation data use v1.0 ids.
2. Main uses at least nine different category vocabularies (12–25 values each), written by four
   people; none matches v1.0. Most legacy values map cleanly via v1.0's own `source_categories`.
3. The v1.0 crosswalk covers 1,206 values: 786 map exactly or by rename, 295 many-to-one,
   42 one-to-many, 76 have no match. 152 rows need a decision (mostly free-text topics and
   foreign languages; the substantive ones are listed at the end).
4. Inside the branch, Output02 and Output03 store display names, not ids, and Output02 is
   spelled three ways. v1.1 maps 10 stored values to ids (`id_renames.csv`); no Output01 id changes.
5. v1.0 has no definitions for any of its 74 subcategories, 90 subject tags or 16 formats.
   Guides supply glosses only for the formats.
6. Three v1.0 definitions are out of date against the guides: Hindi ("script not known"),
   Hinglish (missing "in any script"), Other Indian (missing Marathi and Odia).
7. Evidence (deployed A+C, per-label scores recomputed on Validation and matching the recorded
   head scores exactly): `other` F1 0.38, `film_and_tv` 0.56, `education_and_finance` 0.57,
   `spirituality_and_motivation` 0.59; 47 tags suppressed; 29 subcategories, 5 formats and 1 active
   tag score below 0.30.
8. Output03 cannot detect Marathi: Devanagari text only reaches Hindi/Hinglish/Other, and
   Other gets ISO `und` (7,900 posts). Marathi is listed in guides, not detectable.
9. v1.1 draft is non-structural: same 211 terms, ids, parents and label indexes; definitions,
   ISO lists, selectable flags and one `source_categories` addition only.
10. Seven structural ideas go to `v2_backlog.md`; none is needed to align main.

Files: `label_inventory.csv` (Step 1), `crosswalk.csv` and `crosswalk_brand_product.csv`
(Step 3), `label_evidence.csv` (Step 4), `id_renames.csv`, `brandbridge_taxonomy_v1_1.draft.json`,
`CHANGELOG_v1_1.md`, `v2_backlog.md`.

---

## Step 1 — Inventory of every list

Full values and counts: `label_inventory.csv` (1,327 rows). Authors are the git author who added
the file; data counts are READ ONLY.

### Guidelines used

| File | Scope | Status |
|---|---|---|
| `experiments/taxonomy_database/caption_finalization_guide.md` (guide g1) | v1.0 annotation of all fields | current |
| `caption_finalization_guide_addendum_01.md`, `_02.md`, `_03.md` | clarifications (code-mixing, self-promotion, gifted, recipes, memes, instruments) | current |
| `docs/ml/output_03/language_guideline_v1_1_draft.md` | language boundaries (Hinglish in any script, Devanagari routing) | draft, current |
| `backend/app/ml/training/caption_annotation/assets/annotation_guide.json` + `taxonomy.json` | exploratory 18-category discovery guide | superseded (guide g1 says so) |
| `backend/app/ml/inference/category_review/annotation_guide.md` | blank review template | superseded |

**Re-check (21 November 2026).** The annotation run's `guide/` folder was read after download from
iCloud. Its `guide.md` and `addendum_01–03.md` are byte-identical to the repository copies above.
Its `vocabulary.md` (98 lines, "generated from the database") repeats v1.0's category, intent,
commercial and language definitions word for word, and lists subcategories, subject tags and
formats by id and name only. It contains **no** subcategory or tag definitions, so Step 2 is
unchanged and decision 7 still needs new text.

### Lists found

| Id | Branch | Path | Kind | Used for | Author | Live code reads it |
|---|---|---|---|---|---|---|
| B01 | branch | experiments/output_01/taxonomies/user_taxonomy_v1_0.json | all 7 kinds | source of truth | mohitgupta1989 | yes |
| B02 | branch | backend/app/core/output01_label_catalog.json | Output01 heads | runtime catalog | mohitgupta1989 | yes |
| B03 | branch | experiments/output_02/.../config.py | commercial | Output02 classes ("Affiliate / marketplace") | mohitgupta1989 | yes (bundle) |
| B04 | branch | backend/app/schemas/output02_03.py (+ DB checks, aggregates) | commercial | stored values ("Affiliate-marketplace") | mohitgupta1989 | yes |
| B05 | branch | experiments/output_03/.../config.py | language group | Output03 classes, stored display names | mohitgupta1989 | yes |
| B06 | branch | experiments/output_03/.../config.py `ISO` | ISO | training weak labels (no `mr`, no `or`) | mohitgupta1989 | training |
| B07 | branch | experiments/output_03/.../rules.py `ISO_SCRIPT` | ISO | emitted codes: bn pa gu or ta te kn ml ur + und | mohitgupta1989 | yes |
| B08 | branch | caption_finalization_guide.md | purpose (9), style (12), commercial (+`unresolved`) | annotation | mohitgupta1989 | annotation DB |
| B09 | branch | caption_annotation/assets/taxonomy.json | category (18) | discovery | mohitgupta1989 | no |
| B10–B12 | branch | category_classification/taxonomies/original_23, reduced_12, reduced_11 | category | old classifier scenarios | mohitgupta1989 | no (frozen research) |
| M01 | main | frontend/.../creators/setup/catalog.ts `CATEGORIES` + i18n | category (12) | B04 choices | Harsh-Gupta19 | yes |
| M02 | main | backend/app/services/content_analysis.py | category (12) | keyword suggestions | Harsh-Gupta19 | yes |
| M03 | main | backend/app/services/brief_reader.py `CATEGORY_WORDS` | category (10) | brief parsing | Laxmi Goswami | yes |
| M04, M05 | main | frontend/src/mocks/campaignMock.ts, creatorMock.ts | category | dev mocks | Laxmi Goswami, Harsh-Gupta19 | mocks |
| M06 | main | backend/app/synthetic/youtube_data_v3_collector.py `YT_CATEGORY` | category (14) | synthetic data | Manjusha Deore | data generation |
| M07 | main | backend/app/integrations/social_oauth/youtube.py | category (20) | YouTube connect topics | Manjusha Deore | yes |
| M08 | main | backend/app/integrations/youtube/youtube_data_api_all_fields.py | category (8) | collector topics | Manjusha Deore | data collection |
| M09 | main | backend/app/adapters/youtube/social_data_adapter.py | category (10) | adapter topic_categories | Mayank Sanghi | yes |
| M10 | main | backend/app/integrations/base.py | sponsorship (3) | `organic_or_sponsored` | Harsh-Gupta19 | yes |
| M11, M12 | main | catalog.ts `LANGUAGES`; campaignFlow.ts `CAMPAIGN_LANGUAGES` | ISO (10, 7) | creator/campaign languages, eligibility R4 | Harsh-Gupta19, Laxmi Goswami | yes |
| M13 | main | backend/app/schemas/creator.py `ContentFormat` | platform format (7) | deliverables (not editorial format) | Harsh-Gupta19 | yes |
| X01–X04 | main | brand_profile.py `BRAND_VERTICALS`; brands catalog `INDUSTRIES`, `PRODUCT_CATEGORIES`; brief_reader product map | brand/product concepts | brand setup | Harsh-Gupta19 et al. | yes |
| D01–D14, X05–X08 | data | frozen v2 (main schema, `localhost:5435`) | see below | stored values | — | — |
| S01–S04 | data | shadow DB 55440 predictions | Output01/02/03 values | stored predictions | — | — |
| A.* | data | annotation snapshot (Train+Validation) | all v1.0 heads | training labels | — | — |

### Stored values (frozen v2, counts)

| Column | Values (count) |
|---|---|
| creator_profiles.categories | lifestyle 428, food 239, beauty 220, music 219, fitness 201, tech 198, fashion 192, travel 175, comedy 174, kids 132, yoga 110, education 102, film 87, dance 64, nutrition 54, parenting 33, auto 27, art 19, gaming 13, finance 7 |
| campaigns.creator_categories / requirements.preferred_categories | lifestyle 164, fashion 128, beauty 121, tech 99, travel 94, food 86, fitness 86, comedy 67, education 48, music 47, kids 30, dance 29, nutrition 20, yoga 20, film 10, parenting 7, art 4, finance 3, auto 3, gaming 3 |
| campaign_requirements.category | fashion 105, beauty 103, tech 91, fitness 78, travel 57, food 51, **entertainment 50**, kids 33, lifestyle 29 |
| brand_profiles.vertical | beauty 59, tech 53, fashion 52, fitness 48, entertainment 40, lifestyle 25, travel 21, food 19, kids 9 |
| creator_content_items.organic_or_sponsored | ORGANIC 148,900, SPONSORED 6,707 |
| metrics_json.content_category (source labels) | food 14,341, tech 11,265, travel 9,748, beauty 9,179, fashion 9,074, music 8,118, fitness 6,548, lifestyle 6,264, kids 5,436, yoga 4,114, comedy 3,571, nutrition 3,567, personal 2,913, education 2,329, dance 2,095, film 1,893, abstract 1,626, parenting 886, auto 471, gaming 393, finance 392, art 381, sports 60, sustainability 28, pets 14 |
| creator_profiles.languages | en 1,647, hi 1,129, bn 40, ta 31, te 28, mr 17, zxx 14, kn 13, … and 23 foreign codes |
| campaign_requirements.languages | en 583, hi 484, mr 125, kn 74, ta 63, bn 54 |
| metrics_json.caption_language (Instagram) | en 30,356, hi-Latn 5,130, hi 3,022, bn 372, ta 199, te 188, ml 100, kn 70, pa 56, ur 41, gu 11 |
| creator_profiles.content_topics | 2,488 distinct free-text values (raw hashtags: "ad", "collab", "explorepage", …) |

Annotation (Train+Validation positives) and shadow-DB prediction counts are in the CSV.

---

## Step 2 — Taxonomy versus guidelines

### Definitions that disagree or are out of date

| Term | v1.0 definition | Guideline text | Finding |
|---|---|---|---|
| language `hindi` | "Mostly Hindi (script not known from current data)." | g1: "mostly Hindi in Devanagari"; language guideline: "primarily Hindi prose in Devanagari without substantive English code-mixing" | out of date |
| language `hinglish` | "Romanised Hindi and/or Hindi-English code-mixed text." | language guideline: "… in any script"; addendum 03: a Devanagari Hindi line in English prose is Hinglish | incomplete |
| language `other_indian_languages_and_dialects` | Bengali, Telugu, Tamil, Malayalam, Kannada, Punjabi, Urdu, Gujarati and Hindi-belt dialects | g1 adds **Marathi, Odia**; addendum 03 adds "<Language>-English code-mix" | incomplete |
| language `english` | "Caption is in English." | g1: Indian dish/place names stay English; addendum 03: non-Indian foreign language → English with flag | vague |
| intent `inform` | "…facts, news, specs, product information, reviews" | g1: review → Inform **only with the review format**; addendum 03: evaluating sponsored post → review | missing condition |
| intent (vocabulary) | 7 intents | g1 purpose has 9: adds `review` (→ inform) and `promote` (→ intent empty, commercial) | different list, mapped by code |
| commercial `organic` | "No commercial push; brand mentions without a pitch." | g1: absence of disclosure does not prove organic; addendum 03: unnamed recommendation → organic | incomplete |
| commercial `self_promotion` | own channel, class, course, product, shop, service, release | addenda 01–03: "our …" = own brand; own release with #ad stays self-promotion; teaser + own link | incomplete |
| commercial `brand_sponsored` | paid, partnered, sent (incl. gifted/PR) | addendum 01: #hosted / "Hosted by" also brand_sponsored | incomplete |
| commercial (status) | 4 classes | g1 adds `comm_status = unresolved` (no class) | different list |
| category `comedy` | sketches, skits, stand-up, pranks, humour-first | addendum 03: relatable memes → comedy__comedy_other + tag relatable_comedy | missing example |
| category `music_and_dance` | songs, covers, devotional, dance, theatre | addendum 03: instrument practice/lessons → songs_and_music_general | missing example |
| category `unclear` | "Too little signal…"; source: "no posts carry it yet" | g1: `cap_cat = unclear` for insufficient text; never for missing work | used by guide, unlearned in model |
| v1.0 regex `skit` topic rule | `^relatable$` → skit format | addendum 03 treats relatable memes as comedy subcategory/tag, not necessarily a skit | rule may over-assign skit |

### In one but not the other

- **Empty in v1.0:** definitions for all 74 subcategories, 90 subject tags and 16 editorial formats.
  Guide g1 glosses all 16 formats; nothing in the repository defines subcategories or tags beyond
  their names and regex rules.
- **Only in the guide:** `style` (12 values) and `audience` free text — kept as provenance, not
  taxonomy terms; `topics` free text; flags; `unresolved` commercial status.
- **Only in v1.0:** `rules.source_categories`, tag `home_category`, regex and `from_style` rules,
  training status per subcategory.

### Boundary rules missing (or only implicit)

Scores are the deployed A+C per-label F1 on public validation (Step 4).


| Boundary | Where it bites | Evidence |
|---|---|---|
| `other` vs `unclear` | `other` = clear topic in a small category; `unclear` = too little text | `other` F1 0.38; intent `unclear` over-predicted (Step 4) |
| `lifestyle_and_daily_life` vs every category | lifestyle definition lists family, festivals, shopping, home — also cross-cutting tags | lifestyle F1 0.69, its `_other` 0.09 |
| `spirituality_and_motivation` vs `music_and_dance__devotional_music` vs `lifestyle__festivals_culture_and_religion` vs tag `religion_and_devotion` | four places for religion | spirituality F1 0.59; religion tag 0.17; devotional music 0.39 |
| `story_narration` (format) vs `film_and_tv__horror_and_story_narration` vs tag `storytelling` | three places for stories | storytelling tag suppressed in the deployed model (proxy F1 0.07); known mapping issue |
| `comedy` vs `film_and_tv` (web series, skits) | entertainment content | `entertainment` source value has no rule |
| `kids_and_parenting__kids_learning` vs `education_and_finance` | children's academic content | — |
| `tech_and_gadgets` "tech how-tos" vs `tutorial_and_how_to` vs `education` | how-to content | — |
| `health_and_wellness` vs `beauty_and_personal_care` (skin conditions, face yoga) | earlier discovery guide had a rule; v1.0 does not | — |
| tag `nutrition` vs subcategory `nutrition_and_healthy_eating` vs food tag `healthy_food` | three nutrition terms | `healthy_food` suppressed in deployed model |
| `shopping` tag vs `lifestyle__shopping_and_products` vs `fashion__fashion_shopping` vs commercial intent | shopping vs selling | shopping tag F1 0.31 |

### Spelling and id inconsistencies

| Concept | Spellings found | Where |
|---|---|---|
| affiliate class | `affiliate_marketplace` / "Affiliate / marketplace" / "Affiliate-marketplace" | v1.0 id / Output02 config + taxonomy name / schema, DB check, aggregates |
| commercial classes | ids vs "Brand-sponsored", "Self-promotion", "Organic" | Output02 storage stores display names |
| language groups | ids vs "English", "Other Indian languages & dialects", …; Output03 `DETAIL` key `other` | Output03 storage stores display names |
| language kind | `language` (v1.0 kind) vs `language_group` (proposal, storage) | taxonomy JSON vs code |
| art | subcategory `other__art_and_crafts` vs cross-cutting tag `arts_and_crafts` | v1.0 |
| label_indexes text | subject-tag `requested` strings are padded columns ("street_food   street food   Food & cooking") | v1.0 file |
| category `unclear` | in runtime catalog (15th) but not in `label_indexes.category` (14) | intentional: rule-only |

---

## Step 3 — Crosswalk

`crosswalk.csv`: every value from Step 1 → v1.0 kind and term id(s), with mapping type,
confidence and a decision flag. Subcategory hints resolve most many-to-one mappings
(e.g. `fitness` → `health_and_wellness`, subcategory `health_and_wellness__fitness_and_workouts`).

| Mapping type | Rows |
|---|---:|
| exact | 680 |
| rename | 105 |
| many-to-one | 295 |
| one-to-many | 42 |
| no match | 76 |
| not a taxonomy concept (platform formats) | 7 |

### Category values from main (all lists and data)

| Old value | v1.0 term | Type | Note |
|---|---|---|---|
| food | food_and_cooking | rename | |
| fitness, yoga, nutrition | health_and_wellness | many-to-one | subcategories fitness/yoga/nutrition exist |
| **health** | health_and_wellness | many-to-one | not in `source_categories`; added in v1.1 |
| beauty | beauty_and_personal_care | rename | |
| fashion, travel, comedy | same id | exact | |
| tech | tech_and_gadgets | rename | |
| music, dance | music_and_dance | many-to-one | |
| film | film_and_tv | rename | |
| kids, parenting | kids_and_parenting | many-to-one | |
| education, finance | education_and_finance | many-to-one | subcategory personal_finance_and_investing |
| lifestyle, personal | lifestyle_and_daily_life | many-to-one | |
| abstract | spirituality_and_motivation | rename | medium confidence |
| **gaming, auto, art** | other (+ subcategory other__gaming / other__auto_and_vehicles / other__art_and_crafts) | many-to-one | **decision**: main lists gaming as a creator category |
| **sports, pets, sustainability** | other (other__other_other) | many-to-one | **decision**: no subcategory |
| **entertainment** | comedy / film_and_tv / music_and_dance | **one-to-many** | **decision**: no rule; 50 campaign requirements, 40 brand verticals |
| YouTube `26` Howto & Style, `24` Entertainment, `22` People & Blogs | several | one-to-many / low | decision for ingestion only |

### Sponsorship and language values

| Old value | v1.0 term | Type |
|---|---|---|
| ORGANIC (adapter) | organic | rename |
| **SPONSORED** (adapter) | brand_sponsored or affiliate_marketplace | **one-to-many** — decision |
| **UNKNOWN** (adapter), `unresolved` (guide) | — | **no match** — status, not class |
| en, en-IN, en-GB, … | english | many-to-one |
| hi-Latn | hinglish | rename |
| **hi** | hindi or hinglish | **one-to-many** — ISO cannot tell code-mixing |
| bn, te, ta, ml, kn, pa, ur, gu, **mr**, or, bgc, sat, bh | other_indian_languages_and_dialects | many-to-one (mr not detectable) |
| zxx, und | unclear | many-to-one |
| **es, id, de, fr, ja, …** (23 codes) | — | **no match** — decision: guide files foreign prose under English |
| guide purpose `review` / `promote` | inform (with review format) / — | many-to-one / no match |

### Brand verticals and product categories (separate concept)

`crosswalk_brand_product.csv` maps brand verticals, industries and product categories to the
content categories that usually suit them. **These are relevance hints, not taxonomy terms**,
and they must not be forced into the taxonomy. `creator_preferences.accepted_categories`/
`excluded_categories` and `brand_products.category` free text are product/suitability types and
are left unmapped.

---

## Step 4 — Label evidence

Sources: annotation snapshot `annotation_v11/snapshot_20261119T075103514088Z` (Train+Validation;
annotation DB offline); **deployed A+C per-label scores**, recomputed on 21 November 2026 on the
Validation split only and saved in `.local/output_01/ac_per_label_validation_20261120T201442Z/`
(all five head primaries reproduce the recorded A+C public scores exactly, difference 0.0, same
n_eval); v1.1 `new_mlp` scores kept as a second column for comparison; Output02 run `lr_full`;
Output03 run `language_…a9baca6a`. Full table: `label_evidence.csv`. Internal Test was not read.
Public validation support is small for several labels (e.g. `other` 40, `film_and_tv` 24), so
single-label F1 values there are noisy.

### Output01 (deployed A+C, public validation, head level)

| Head | F1 |
|---|---:|
| category | 0.752 |
| subcategory | 0.419 |
| subject tags | 0.550 (47 of 90 tags suppressed: < 20 validation positives) |
| editorial format | 0.378 |
| intent | 0.608 |

### Weak terms (deployed A+C, public validation)

| Kind | Term | Train+val positives | Public val support | F1 | Likely cause |
|---|---|---:|---:|---:|---|
| category | other | 1,164 | 40 | 0.38 | catch-all; boundary with unclear |
| category | film_and_tv | 1,803 | 24 | 0.56 | boundary with comedy, story narration |
| category | education_and_finance | 2,077 | 65 | 0.57 | merged pair |
| category | spirituality_and_motivation | 1,229 | 62 | 0.59 | religion split over four terms |
| category | lifestyle_and_daily_life | 7,670 | 488 | 0.69 | overlaps every category |
| format | transformation_before_after | 607 | 12 | 0.10 | thin public support |
| format | haul_and_try_on | 286 | 9 | 0.16 | thin public support |
| format | poetry_and_shayari | 569 | 71 | 0.19 | known mapping issue |
| format | explainer_and_q_and_a | 679 | 51 | 0.29 | vs inform/tutorial |
| format | behind_the_scenes | 280 | 0 | — | no public examples |
| intent | inspire / unclear | 1,893 / 2,282 | 133 / 380 | 0.42 / 0.43 | unclear over-predicted |
| subcategory | 29 below 0.30, incl. every `…_other` catch-all (0.00–0.16), daily_life_and_vlogs 0.18, theatre_and_stage 0.00, spiritual_practice_and_philosophy 0.00, other__gaming 0.24 | 43–547 | 1–112 | | catch-alls; thin classes |
| subject tag | 47 suppressed (score 0 by design); of the 43 active tags only `religion_and_devotion` is below 0.30 (0.17) | | | | suppression removes the weak tags |
| few examples (< 100) | music_and_dance_other 43, film_and_tv_other 54, other_other 98; tags mindset 79, pranks 98 | | | | |

The v1.1 `new_mlp` proxy used in the first draft of this audit is kept in `label_evidence.csv`
for comparison; it under-stated category weakness (`other` 0.51 vs deployed 0.38).

### Confusion pairs that suggest definition problems

| Model | True → predicted | Count | Reading |
|---|---|---:|---|
| Output01 intent | inform → unclear | 359 | `unclear` intent boundary |
| | share_experience → unclear | 163 | |
| | teach → unclear | 152 | |
| | teach ↔ inform | 136 / 121 | "can do" vs "knows" |
| Output02 | organic → self_promotion | 47 | own-link teaser rule |
| | self_promotion → organic | 36 | |
| | affiliate → organic | 7 of 16 | affiliate has 16 validation rows (F1 0.60) |
| Output03 | Hinglish → Hindi / Hindi → Hinglish | 143 / 134 | "any script" Hinglish definition |
| | English → Hinglish / Hinglish → English | 132 / 107 | borrowed words |

Output02 per-class F1: brand_sponsored 0.97, affiliate_marketplace 0.60, self_promotion 0.64,
organic 0.75. Output03: English 0.93, Hinglish 0.53, Hindi 0.78, Other 0.73, Unclear rule-only.

### Output03 emission and Marathi

| Group emitted | ISO codes emitted (shadow DB, 120,940 rows) |
|---|---|
| English | en (72,223) |
| Hinglish | hi, en (19,710) |
| Hindi | hi (17,907) |
| Other Indian | **und 7,900**, bn 883, pa 178, ml 164, te 125, ta 104, kn 97, **or 91**, gu 45 |
| Unclear | — (1,500) |

ISO codes for "Other" come only from script (`rules.py` `ISO_SCRIPT`). Devanagari has no entry,
so Marathi, Bhojpuri and other Devanagari languages end as Hindi/Hinglish or Other + `und`.
**Marathi is listed in the guide but cannot be detected.** 125 campaign requirements ask for
`mr`.

---

## Step 5 — v1.1 draft

`brandbridge_taxonomy_v1_1.draft.json` has the same structure, the same 211 terms, ids, parents
and label-index order as v1.0 (verified by script). Details in `CHANGELOG_v1_1.md`.

| Group | Change | Count |
|---|---|---:|
| NON-STRUCTURAL | editorial format definitions filled from guide g1 glosses | 16 |
| NON-STRUCTURAL | definitions aligned with guides (4 categories, 3 intents, 4 commercial, 5 languages) | 16 |
| NON-STRUCTURAL | `rules.iso_codes` per language group (hinglish → hi, en; other → bn te ta ml kn pa ur gu mr or) | 5 |
| NON-STRUCTURAL | `rules.selectable` on every term (false for rule-only `unclear` in category, intent, language) | 211 |
| NON-STRUCTURAL | `source_categories` for health_and_wellness adds `health` | 1 |
| NON-STRUCTURAL | `label_indexes[*].requested` text normalised to term names | 5 heads |
| NON-STRUCTURAL | stored value → id renames for Output02/03 (`id_renames.csv`) | 10 |
| STRUCTURAL | moved to `v2_backlog.md` | 7 |

No Output01 id is renamed, so the runtime catalog and stored Output01 predictions keep working.
Subcategory and tag definitions are **not** written: no guideline text exists for them, and
inventing definitions would change annotation meaning without review (decision 7).

---

## Decisions for the team

| # | Decision | Options | Recommendation |
|---|---|---|---|
| 1 | Adopt v1.0 ids in main | (a) migrate main's category columns and lists to v1.0 ids; (b) keep legacy values with a lookup | **(a)**, using the crosswalk; keep old values in an audit table |
| 2 | `entertainment` (campaign category, brand vertical) | comedy / film_and_tv / music_and_dance / ask the brand | **ask on the next edit; default to all three as a multi-select** |
| 3 | `gaming`, `auto`, `art` as creator categories | keep under `other` with subcategory; promote to categories (v2) | **keep under `other`**, expose the subcategory in matching |
| 4 | `sports`, `pets`, `sustainability` | `other__other_other`; new subcategories (v2) | **`other__other_other`** now; backlog the subcategories |
| 5 | Adapter `SPONSORED` / `UNKNOWN` | map SPONSORED → brand_sponsored; keep adapter flag as raw disclosure | **keep adapter flag as raw platform signal**; model class is separate |
| 6 | Foreign languages (23 ISO codes on profiles) | file under English (guide); add a `foreign` group (v2); drop | **follow the guide (English + flag)** until a v2 group |
| 7 | Subcategory and tag definitions (164 empty) | write them now (reviewed); leave empty | **write and review them as v1.1 non-structural text**, starting with weak terms |
| 8 | Boundary rules (Step 2 table) | add to definitions; add to guide | **add to the guide first**, then copy to v1.1 definitions after review |
| 9 | Marathi | list only; retrain Output03 to detect `mr` (v2) | **list only now**; backlog detection; tell campaigns that `mr` is not verified |
| 10 | `selectable` | creators choose all 13 non-unclear categories incl. `other`; exclude `other` | **include `other`** (else gaming creators cannot choose) |
| 11 | `language` vs `language_group` kind name | rename kind in v1.1; keep | **keep `language`** in the JSON; use `language_group` only in storage |
| 12 | `art_and_crafts` vs `arts_and_crafts` | rename subcategory id (catalog mapping needed); keep | **keep**; note the overlap in the definition |
