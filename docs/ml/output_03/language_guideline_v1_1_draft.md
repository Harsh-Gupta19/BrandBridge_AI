# Language annotation guideline v1.1 — DRAFT

Drafted 20 November 2026. Taxonomy stays **v1.0**. These are annotation
clarifications, not a new category vocabulary or an approved expansion of scope.
The explicit routing/features change was approved separately for one experiment.

## What is being labelled

Label the caption's natural-language text, not the video's spoken language,
the creator's nationality or the script alone. For this model the evidence is
`lang_text`: original-script caption words after complete hashtags, emoji,
URLs, handles and digits are removed. No translation or transliteration occurs.
Retained titles, descriptions, unprefixed search queries and disclaimer paragraphs
are currently part of this text. Do not silently exclude them during annotation.

## Hindi

Use Hindi for primarily Hindi prose in Devanagari without substantive English
code-mixing. Borrowed vocabulary, a brand name, product name, abbreviation or
one quoted interface term does not by itself settle the Hindi/Hinglish boundary.
If that is the only non-Hindi evidence and the decision is unclear, record the
case for boundary review; do not force a label to agree with the model.

Example: `आज हम घर पर आलू पराठा बनाना सीखेंगे।` → Hindi.

Devanagari is not uniquely Hindi: regional-language and dialect content must
still be distinguished from Hindi where supported by the text.

## Hinglish

The governing v1.0 definition is **romanised Hindi and/or Hindi–English
code-mixed, in any script**. A Devanagari-majority caption may therefore be
Hinglish. The majority-script threshold does not define the language label.

- Romanised Hindi clauses count as Hinglish under the product definition,
  even when no genuine English clause occurs.
- Substantive Hindi and English phrases/sentences count as Hinglish, whether
  Hindi appears in Devanagari or Latin script.
- A full English description plus a meaningful Hindi disclaimer paragraph is
  Hinglish under the present whole-caption policy, even if English is longer.
- English food names or Hindi names used inside English prose do not on their
  own prove code-mixing. Titles of songs/works and quoted UI labels need care.

Examples:

- `Aaj ka workout bahut tough tha.` → Hinglish.
- `आज हम घर पर अभ्यास करेंगे। Welcome to this complete morning workout.` → Hinglish.
- An English recipe followed by a complete Hindi disclaimer → Hinglish.

This is not a newly invented percentage rule. A different product objective
such as “dominant language ignoring boilerplate” would require a separate policy
and relabelling decision; it must not be mixed into this experiment.

## English and unresolved cases

Use English when the natural-language text is English. Ordinary borrowed dish
names, person names and named works should not alone determine another language.
When only ambiguous names/borrowings distinguish English from Hinglish, retain
source labels pending review rather than inventing a certainty threshold.

Other Indian languages & dialects and Unclear retain their existing definitions.
Unclear remains rule-only in this classifier. Model uncertainty is a review flag,
not a reason to relabel a meaningful caption Unclear.

## Approved routing change, separate from annotation truth

For `script=Devanagari`, suppress **English only**, allowing Hinglish, Hindi and
Other Indian languages & dialects. Keep all other routing rules unchanged. Save
raw probabilities, constrain and renormalise allowed probabilities. Script rules
remain operational policies rather than guarantees of linguistic truth.

The old bundle retains its versioned historical Hindi/Other-only routing so its
saved results remain reproducible. New runs use `devanagari_allow_hinglish_v2`.

## Review corrections and provenance

`label_corrections_v1.csv` now has `approved`, default `false` on all 24 rows.
Only literal `true` applies a correction. The original target and raw source
record remain intact. An approved correction is a separate local overlay, not a
DB update and not automatically independent human gold. Each run snapshots the
approval file and records its SHA-256 and applied row IDs.

No source label is changed just because the current model predicted differently.
The error-targeted 111-post AI review is useful development evidence, not an
unbiased estimate of whole-dataset annotation quality.
