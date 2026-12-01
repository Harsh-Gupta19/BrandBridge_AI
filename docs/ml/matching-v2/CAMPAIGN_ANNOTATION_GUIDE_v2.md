# Campaign brief annotation guide v2

How to read a campaign brief into "content the brand wants", in the content taxonomy the creator
models (A + C1) use, so campaign and creator sides can be compared per dimension in Matching v2.
**v2 supersedes v1** (`CAMPAIGN_ANNOTATION_GUIDE_v1.md` and its 20-campaign pilot are kept as
superseded). Changes from v1 are listed at the end.

- **Taxonomy:** `backend/app/ml/training/content_understanding/config/brandbridge_taxonomy_v1_1_draft_defs_d1.json`,
  SHA-256 `ae44cc730dda29dfe602f54d92ad3f7f431f95ffb457a42b290edc99915f831b` (v1.1-draft, definitions d1).
  Every id must be a term of the right `kind` with `selectable: true`. Never invent an id.
- **Record format:** `campaign_annotation_v2.schema.json` (same folder). The validator
  (`app.ml.training.campaign_annotation.validate`) enforces everything marked **[checked]**.
- **Changes:** this file is versioned; a change is a new file and a new hash in the manifest.

## 1. What is annotated

One record per campaign whose brief is confirmed. The input is the brief text (`raw_brief`, or
`brief` when that is empty) and, as context for inferences only, the campaign's objective,
platforms, deliverables, deal type, required languages and declared categories.

Annotate **the content the brand wants creators to post for this campaign**: what the posts are
about and how they promote. Not the brand, its catalogue or its audience.

**Declared categories vs subcategories.** `declared_categories` (the stored `preferred_categories`)
say **whom the brand targets**: which creators. `subcategories` say **what the content is about**.
They can legitimately differ: a shirt brand may target travel creators for outfit posts (a discovery
direction). A subcategory outside the declared categories is kept and flagged `outside_declared`;
the flag is information, not an error. Stored categories are often older words (`fitness`, `tech`);
"declared" means their taxonomy categories as production reads them
(`app.core.taxonomy.normalise.normalise_categories`: `fitness` → `health_and_wellness`, `art` → `other`).

## 2. Fields

| Field | Count | Rule |
|---|---|---|
| `declared_categories` | as stored | Copy of `preferred_categories`; reference only, never edited **[checked]** |
| `subcategories` | 1–3, or `not_stated` | `subcategory` ids, most central first; `outside_declared` flag on exactly those outside the declared categories **[checked]** |
| `subject_tags` | 1–5, or `not_stated` | `subject_tag` ids for specific topics the brief names or clearly implies |
| `editorial_formats` | 1–3, or `not_stated` | `editorial_format` ids in priority order |
| `intent` | 1–2, or `not_stated` | `intent` ids: what the wanted post should do for the viewer |
| `commercial_intent` | 1–2, or `not_stated` | `commercial_intent` ids: the promotion style wanted in the post (section 4) |
| `language_groups` | 1–4, or `not_stated` | `language` ids (section 4) |
| `conflicts` | list, may be empty | Contradictions between the brief and the stored campaign fields, flagged and never resolved **[checked: strings ≤ 200 characters]** |
| `unmapped_terms` | list, may be empty | Phrases the taxonomy does not cover (section 3) **[checked]** |
| `notes` | optional | Up to 300 characters |

Counts, kinds, selectability and repeats are **[checked]**.

## 3. Values, confidence, evidence and unmapped terms

Each value is `{"id", "confidence", "evidence"}` (subcategories may add `"flags"`).

- **confidence** (0–1) **[checked]**: 0.9+ said in so many words; 0.7–0.9 clearly implied; 0.5–0.7 a
  reasonable reading or the closest taxonomy value for an uncovered phrase; below 0.5 do not output,
  except the deal-type inference below.
- **evidence** **[checked]**, one of:
  - a **verbatim quote** from the brief, at most 100 characters, exact characters including typos;
  - `inferred: <short reason>` (reason at most 120 characters), from the campaign context
    (objective, deliverables, required languages, declared categories) or the brief's own style;
  - `inferred_from_deal_type`: **only** for `commercial_intent`, when the stored deal type is the only
    basis; confidence **at most 0.5** **[checked]**.
- **not_stated**: the brief and its context give nothing for the dimension. Do not guess.
- **unmapped_terms** **[checked]**: when the brief asks for something the taxonomy has no term for,
  map it to the closest taxonomy value at lower confidence (or to nothing) and record
  `{"term", "dimension", "mapped_to"}`: `term` is the brief's phrase (at most 60 characters, found in
  the brief ignoring case), `dimension` the field it belongs to, `mapped_to` the id used in that field
  of this record, or `null`. Typical cases: formats such as outfit of the day, look-book, giveaway,
  countdown, unboxing of a service; product words such as coffee, hoodies, course, membership.

## 4. How to apply each taxonomy kind

Follow each term's definition and its "Not … (→ …)" exclusions exactly.

**Subcategories.** The topic of the wanted posts. A product name supports a subcategory through how
the product is used or shown ("Pickles" → food). Use a `…_other` catch-all only when the topic is
clear and no specific subcategory fits.

**Subject tags.** Specific topics (paneer, acne, budget phones, weddings). Cross-category tags
(`arts_and_crafts`, `community_and_social_causes`, `daily_life`, `family_and_relationships`,
`festivals`, `nutrition`, `religion_and_devotion`, `shopping`, `storytelling`) only when they say
more than the subcategory already does. `health_claims` when the brief asks creators to state a
health effect. **Product words with no tag of their own go to `unmapped_terms`**, not to a loose tag.

**Editorial formats.** The kind of post asked for ("show how to use" → `tutorial_and_how_to`,
"honest review" → `review`, "before and after" → `transformation_before_after`, a launch post →
`news_and_announcements`). A format with no term (outfit of the day, look-book, giveaway) is mapped to
the closest term at lower confidence, or left out, and recorded in `unmapped_terms`. A deliverable type
(Reel, Story, video) is a placement, not a format.

**Intent.** What the viewer gets: `teach`, `inform` (a review is `inform` + `review`), `entertain`,
`share_experience`, `inspire`, `engage` (contests, polls, comment-to-win, giveaways). `unclear` is not
selectable: use `not_stated`.

**Minimal briefs.** When a brief names only a product (with numbers, platforms, places and dates),
`editorial_formats` and `intent` are `not_stated`: no format or intent from a product name alone.

**Commercial intent: the promotion style the brand wants in the creator's post**, which will be
matched against the commercial intent of creators' posts. The deal type is a separate campaign field.
- Follow the brief's words: links or codes that drive purchases (discount code, link sticker,
  tracking link, affiliate link) → `affiliate_marketplace`; a paid partnership, gifted product,
  barter, sponsored post or #ad disclosure → `brand_sponsored`.
- Up to 2 values when the brief clearly asks for both (e.g. a paid post that must also carry a code).
- When the brief says nothing about promotion, the stored deal type may be used with evidence
  `inferred_from_deal_type` and confidence at most 0.5 (PAID, BARTER, GIFTING → `brand_sponsored`;
  AFFILIATE → `affiliate_marketplace`).
- `organic` and `self_promotion` do not describe a brand's campaign and are not used.
- When the brief contradicts the stored deal type (brief says paid, deal is BARTER), add a line to
  `conflicts`; annotate the brief's words and never resolve the conflict.

**Language groups.**
- Every required language code is mapped by the approved M36 mapping, without its hinglish part:
  `en` → `english`, `hi` → `hindi`, `mr kn ta bn te gu ml pa as or` →
  `other_indian_languages_and_dialects`. Each required code's group must be present **[checked]**;
  its evidence is a quote of the brief's language line, or `inferred: required languages …`.
- `hinglish` only when the brief asks for Hinglish, or is itself written in Hinglish **and** Hindi is
  among the required or named languages, with a verbatim quote as evidence (the request, or a Hinglish
  sentence of the brief) **[checked: no inferred evidence]**. A Hinglish brief that asks only for
  English and a regional language (e.g. English, Kannada) gets no `hinglish`.
- A language the brief names but the stored list lacks may be added with its quote (and a conflict
  line if the two disagree).

## 5. What is never done

- No campaign id, brand name, person name or brief text in any committed file; annotations live in
  the private run folder only.
- No label of any kind is read; gold / test campaigns are annotated from the brief only.
- Real or app-created campaigns (what `DataRouter` treats as real) are out of scope.

## Changes from v1

1. `commercial_intent` is the promotion style wanted in the post; up to 2 values;
   `inferred_from_deal_type` evidence at confidence ≤ 0.5; new `conflicts` list.
2. New `unmapped_terms` list; closest value at lower confidence, never an invented id.
3. Declared categories (whom) vs subcategories (what) written down; `outside_declared` is a flag.
4. Minimal briefs: no format or intent from a product name alone.
5. Languages: required codes mapped per M36 without hinglish; `hinglish` only with a quote;
   limit raised from 3 to 4 groups (English, Hindi, a regional group and Hinglish can all apply).
6. Product words with no tag go to `unmapped_terms`.
