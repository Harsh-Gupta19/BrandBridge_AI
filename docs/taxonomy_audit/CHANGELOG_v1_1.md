# Taxonomy v1.1 (draft) changelog

Base: `experiments/output_01/taxonomies/user_taxonomy_v1_0.json` (`user_taxonomy_zip_v1_0_20261118`).
Draft: `docs/taxonomy_audit/brandbridge_taxonomy_v1_1.draft.json`. Status: **draft, not adopted.**

All changes are NON-STRUCTURAL. Verified by script: the 211 terms keep the same kind, id,
parent and order, and every `label_indexes` list keeps the same ids in the same order. No model
needs retraining; the Output01 runtime catalog and stored Output01 predictions are unaffected.

## Top level

- `taxonomy_id`: `brandbridge_taxonomy_v1_1_draft`.
- `display_version`: `v1.1-draft (non-structural; derived from user_taxonomy_zip_v1_0_20261118)`.
- `source_sha256` and `source_taxonomy_json_sha256` are kept as they were (they identify the v1.0 source).

## Definitions

| Kind | Terms | Change | Source |
|---|---|---|---|
| editorial_format | all 16 | empty definition filled with the guide's gloss; `performance` adds instrument practice | guide g1; addendum 03 §6 |
| category | comedy | adds relatable memes | addendum 03 §5 |
| category | music_and_dance | adds instrument practice and lessons | addendum 03 §6 |
| category | other | adds "use Other only when the topic is clear; use Unclear when the text is too thin" | guide g1 ground rule 3 |
| category | unclear | marked rule-only, not learned or selectable; "missing work is never Unclear" | guide g1; Output01 runtime |
| intent | teach, inform | "can do afterwards" vs "knows afterwards"; review is Inform only with the review format | guide g1; addendum 03 §2 |
| intent | engage | adds invitations to comment | guide g1 |
| commercial_intent | brand_sponsored | adds #hosted / "Hosted by" | addendum 01 §4 |
| commercial_intent | affiliate_marketplace | adds shop links, discount codes, "link in bio to buy" | guide g1 |
| commercial_intent | self_promotion | adds "our …" own brand, own release with #ad, own-link teasers | addenda 01–03 |
| commercial_intent | organic | adds "absence of disclosure does not prove organic"; unnamed recommendations | guide g1; addendum 03 §3 |
| language | english | adds Indian names and single foreign words stay English | guide g1; addendum 01 §1 |
| language | hinglish | adds "in any script" and the Devanagari-line rule | language guideline draft; addendum 03 §1 |
| language | hindi | replaces "script not known" with "primarily Hindi prose in Devanagari without substantive English code-mixing" | language guideline draft |
| language | other_indian_languages_and_dialects | adds Marathi, Odia, Bhojpuri and code-mix with English | guide g1; addendum 03 §1 |
| language | unclear | adds "a name only"; rule-only | guide g1 |

Subcategory and subject-tag definitions stay empty (no guideline text exists; see audit decision 7).

## New rule fields (inside each term's existing `rules` object)

- `selectable`: `true` for all terms except `unclear` in category, intent and language.
- `iso_codes` (language groups only): english `[en]`, hinglish `[hi, en]`, hindi `[hi]`,
  other_indian_languages_and_dialects `[bn, te, ta, ml, kn, pa, ur, gu, mr, or]`, unclear `[]`.
- `iso_codes_note` on other_indian_languages_and_dialects: Output03 can emit only
  script-detectable codes (bn, pa, gu, or, ta, te, kn, ml, ur) or `und`; `mr` and Hindi-belt
  dialects are listed, not detectable.

## Mappings

- `health_and_wellness.rules.source_categories` adds `health` (main's B04 category).
- `label_indexes[*].requested` display text normalised to each term's name (subject tags had
  padded column text). Ids and indexes unchanged.

## Id renames (stored values and code, not taxonomy ids)

See `id_renames.csv`. Output02 and Output03 store display names; v1.1 makes the taxonomy ids
canonical:

| Kind | Old | New |
|---|---|---|
| commercial_intent | Brand-sponsored | brand_sponsored |
| commercial_intent | Affiliate-marketplace, Affiliate / marketplace | affiliate_marketplace |
| commercial_intent | Self-promotion | self_promotion |
| commercial_intent | Organic | organic |
| language | English, Hinglish, Hindi, Unclear | english, hinglish, hindi, unclear |
| language | Other Indian languages & dialects (Output03 `DETAIL` key `other`) | other_indian_languages_and_dialects |

Applying the renames is an implementation step (storage proposal migration 0023), not part of
this draft.
