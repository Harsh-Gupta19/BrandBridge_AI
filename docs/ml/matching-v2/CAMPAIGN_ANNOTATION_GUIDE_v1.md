# Campaign brief annotation guide v1

How to read a campaign brief into "content the brand wants", in the content taxonomy the creator
models (A + C1) use, so campaign and creator sides can be compared per dimension in Matching v2.

- **Taxonomy:** `backend/app/ml/training/content_understanding/config/brandbridge_taxonomy_v1_1_draft_defs_d1.json`,
  SHA-256 `ae44cc730dda29dfe602f54d92ad3f7f431f95ffb457a42b290edc99915f831b` (v1.1-draft, definitions d1).
  Every id must be a term of the right `kind` with `selectable: true`.
- **Record format:** `campaign_annotation_v1.schema.json` (same folder). The validator
  (`app.ml.training.campaign_annotation.validate`) enforces everything marked **[checked]** below.
- **Changes:** this file is versioned; a change is a new file (`…_v2.md`) and a new hash in the manifest.

## 1. What is annotated

One record per campaign whose brief is confirmed. The input is the brief text (`raw_brief`, or
`brief` when that is empty) and, as context for inferences only, the campaign's objective,
platforms, deliverables, deal type, required languages and declared categories.

The brief describes what the brand wants creators to make. Annotate **the content the brand
wants creators to post for this campaign**, not the brand, its product catalogue or its audience.

## 2. Fields

| Field | Count | Rule |
|---|---|---|
| `declared_categories` | as stored | Copy of the campaign's `preferred_categories`; reference only, never edited **[checked]** |
| `subcategories` | 1–3, or `not_stated` | `subcategory` ids, most central first. Prefer subcategories under the declared categories. One outside them is kept and flagged `outside_declared` **[checked]**. Stored categories are often legacy words (`fitness`, `tech`); "declared" means their taxonomy categories as production reads them (`app.core.taxonomy.normalise.normalise_categories`: `fitness` → `health_and_wellness`, `art` → `other`) |
| `subject_tags` | 1–5, or `not_stated` | `subject_tag` ids for specific topics the brief names or clearly implies |
| `editorial_formats` | 1–3, or `not_stated` | `editorial_format` ids in priority order (the format the brand asks for first) |
| `intent` | 1–2, or `not_stated` | `intent` ids: what the wanted post should do for the viewer |
| `commercial_intent` | exactly 1, or `not_stated` | One `commercial_intent` id |
| `language_groups` | 1–3, or `not_stated` | `language` ids |

Counts, kinds, selectability and duplicates are **[checked]**.

## 3. Every value carries confidence and evidence

Each value is `{"id", "confidence", "evidence"}` (subcategories may add `"flags"`).

- **confidence** (0–1) **[checked]**: 0.9+ the brief says it in so many words; 0.7–0.9 clearly
  implied by the brief; 0.5–0.7 a reasonable reading from context; below 0.5 do not output it.
- **evidence** **[checked]**: either a **verbatim quote** from the brief (at most 100 characters,
  exact characters and case, found in the brief), or `inferred: <short reason>` (at most 120
  characters) when the value comes from the campaign context (objective, deliverables, deal type,
  required languages, declared categories) or from the brief's own style.
- **not_stated**: when the brief and its context give nothing for a dimension, the field is the
  string `"not_stated"`. Do not guess. A dimension is not "not stated" just because the evidence is
  an inference from the deliverables or objective, but a guess from the brand's industry alone is.

## 4. How to apply each taxonomy kind

Follow each term's definition and its "Not … (→ …)" exclusions exactly.

**Subcategories.** The topic of the wanted posts. Product type alone points to a subcategory only
through how the product is used in the post: a protein powder brief asking for workout posts is
`fitness_and_workouts`, plus `health_and_fitness_products` if the product itself is the content. Use
a `…_other` catch-all only when the topic is clear and no specific subcategory fits.

**Subject tags.** Specific topics (paneer, acne, budget phones, weddings). Category-bound tags may be
used under any category. Cross-category tags (`arts_and_crafts`, `community_and_social_causes`,
`daily_life`, `family_and_relationships`, `festivals`, `nutrition`, `religion_and_devotion`,
`shopping`, `storytelling`) only when they say more than the subcategory already does, e.g.
`festivals` for a Diwali campaign whose subcategory is `skincare`. `health_claims` when the brief
asks creators to state a health effect ("boosts immunity"), so the claim can be reviewed.

**Editorial formats.** The kind of post asked for: "show how to use" → `tutorial_and_how_to`;
"honest review" → `review`; "unboxing" → `unboxing_and_setup`; "before and after" →
`transformation_before_after`; "day in the life" → `vlog_and_personal_experience`; a launch post →
`news_and_announcements`. A deliverable type alone (Reel, Story, YouTube video) is a placement, not
an editorial format; it supports an inference only together with the brief's words.

**Intent.** What the viewer gets: `teach` (can do something afterwards), `inform` (knows
something: product facts, launch news; a review is `inform` + `review`), `entertain`,
`share_experience` (the creator's own use or trip), `inspire`, `engage` (asks the audience to
respond: contests, polls, comment-to-win). The objective helps: AWARENESS / LAUNCH briefs that only
ask to "showcase" the product are `inform`; a brief that asks creators to show their own routine
with the product is `share_experience`. `unclear` is not selectable: use `not_stated`.

**Commercial intent.** A campaign is by construction a brand paying or gifting creators, so the
choice is between `brand_sponsored` (paid, gifted, PR, barter, a brand partnership) and
`affiliate_marketplace` (the creator earns per sale through a code or link, or the brief is about
pushing a marketplace listing with codes). Use the brief's words first ("discount code", "affiliate
link", "gifted"), then the deal type as an inference. `organic` and `self_promotion` do not apply to
a brand's campaign brief and are not used.

**Language groups.** The language the wanted posts should be in. Required languages and words in
the brief ("Hindi or Hinglish", "regional languages") come first; ISO codes map through each term's
`iso_codes` (`en` → `english`; `hi` → `hindi`, and `hinglish` when the brief asks for Hindi-English
mix or is itself written in Hinglish; regional codes → `other_indian_languages_and_dialects`). The
brief's own language is evidence too (a brief written in Hinglish suggests Hinglish posts, at lower
confidence). `unclear` is not selectable.

## 5. What is never done

- No campaign id, brand name, person name or brief text in any committed file; annotations live
  in the private run folder only.
- No label of any kind is read (no pair labels or ratings); gold / test campaigns are annotated from
  the brief only.
- Real or app-created campaigns (what `DataRouter` treats as real) are out of scope.
