# Taxonomy v2.0 backlog (STRUCTURAL changes)

None of these is in v1.1. Each adds, removes, merges or splits something a model predicts, or
changes what a model can emit, so it needs new labels and retraining. Label estimates assume the
current rule of at least 20 validation positives per label and roughly a 10:1 train:validation
ratio (so ~200+ labelled positives per new label).

| # | Change | Why | Models to retrain | New labels (rough) |
|---|---|---|---|---|
| 1 | Promote `gaming` from `other__gaming` to a category (optionally `sports`, `auto`) | Main's B04 list and brief reader offer gaming; `other` F1 0.51 | Output01 category + subcategory heads (and tag hierarchy) | ~300–500 per promoted category; gaming has 393 source posts |
| 2 | Split `other__other_other` into `sports`, `pets_and_animals`, `sustainability` subcategories | No home for three legacy categories; other_other F1 0.17, 98 examples | Output01 subcategory head | ~200 each (sports 60, pets 14, sustainability 28 source posts today: need collection) |
| 3 | Resolve the religion overlap: one home for devotion (category vs devotional music vs festivals vs tag) | spirituality F1 0.51, religion tag 0.14, devotional music 0.29 | Output01 category, subcategory, tags | relabel ~1,500 affected posts |
| 4 | Resolve the story overlap: `story_narration` format vs `film_and_tv__horror_and_story_narration` vs tag `storytelling` | storytelling tag F1 0.07; poetry/story mapping issues | Output01 format, subcategory, tags | relabel ~1,000 posts |
| 5 | Marathi (and Devanagari dialect) detection in Output03 | 125 campaign requirements ask for `mr`; Devanagari → `und` today | Output03 (new ISO-level head or detail classes) | ~500+ Marathi captions plus dialect examples |
| 6 | A `foreign_language` group (non-Indian languages) | 23 foreign ISO codes on profiles; guide files them under English | Output03 language-group head | ~300 |
| 7 | Data for the 47 suppressed tags (or remove them) | < 20 validation positives each; unavailable in the deployed model | Output01 tag head | ~200 per tag (~9,000 total) or delete |

Not structural (handled in v1.1 or by decisions): definitions, ISO lists, `selectable`,
`source_categories`, display names, id renames of stored values, and mapping main's legacy
values (gaming, auto, art, health, entertainment) through the crosswalk.
