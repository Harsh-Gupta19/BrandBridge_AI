# Caption annotation guide

Annotation-policy version: ____________________
Reviewer: ____________________

Fill `blind_annotations.csv` first, before opening model-assisted files when possible.
Read the caption text alone. Label its main subject when reasonably clear, rather
than the creator's usual niche. Do not infer content from unseen images or videos.
A short caption can contain insufficient information. Flag ambiguity rather than
forcing certainty. AI-generated examples and reviewer labels are exploratory and
are not independently validated ground truth.

Keep row_id, post_id, caption and provenance unchanged. Fill reviewer and annotation
fields only. Use exact lowercase original_23 identifiers, never reduced/merged IDs.
Use `|` between alternative categories, without spaces (for example `food|nutrition`).
Do not repeat the primary label among alternatives.

- `clear`: require exactly one primary category, no alternatives, and reviewer.
- `ambiguous`: optional primary and alternatives; explain ambiguity in notes.
- `insufficient_information`: the text does not support a category; labels may be blank.
- `outside_original_taxonomy`: the caption's subject lies outside all 23 original
  categories; labels may be blank. This is different from an original category such
  as art, pets or parenting that is merely excluded by reduced_12.

Blank review_status means unreviewed. Missing annotation rows stay unreviewed.
Completed statuses require reviewer attribution. Notes can contain your exact text.
The tools never silently correct invalid labels or count disagreement as model error.

After blind annotation, optional assisted findings may be entered in findings.csv:
`plausible_prediction`, `likely_model_error`, `taxonomy_ambiguity`,
`insufficient_context`, `reviewer_label_needs_revision` or `unresolved`.
Choose review_mode `blind` or `model_assisted`; do not retroactively describe
prediction-assisted judgements as blind. Model predictions remain immutable.

CSV exports escape formula-like text with an apostrophe for spreadsheet safety;
exact source captions/annotation text are preserved in the JSON exports. Keep the
original annotation file as your source of record. This workflow is not formal
Test evaluation and does not calculate accuracy/F1 or select a winning model.
