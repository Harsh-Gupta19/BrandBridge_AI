# Content models: Output01, Output02, Output03

Three models built and trained by Mohit read each connected post's caption and hashtags. This
repository runs them unchanged (inference only; they are never retrained here) and stores their
outputs; see [../content_intelligence/README.md](../content_intelligence/README.md). Runtimes:
`backend/app/ml/inference/output01*.py` and `output02_03*.py`, with the frozen code in
`experiments/output_01/portable*/`, `experiments/output_02/brandbridge_output02/` and
`experiments/output_03/brandbridge_output03/` (all ported from Mohit's branch).

| | Output01 — caption labels | Output02 — commercial intent | Output03 — language |
|---|---|---|---|
| Purpose | What a post is about and why it was posted | Whether a post looks sponsored, affiliate, self-promotion or organic | Which language group a caption is in |
| Outputs (stored) | category (+ top 3), subcategory, subject tags, up to 2 editorial formats, intent, review flags; `GATED` → `unclear` when the caption has no letters after cleanup | class (`brand_sponsored`, `affiliate_marketplace`, `self_promotion`, `organic`), confidence band, sponsored candidate, class probabilities | language group (`english`, `hindi`, `hinglish`, `other_indian_languages_and_dialects`, `unclear`), script, ISO codes, script shares |
| Method | Frozen E5 encoder + one MLP per head; each head uses its selected epoch (category 18, subcategory 5, subject tags 15, editorial format 9, intent 5) | Rules first (e.g. a paid-partnership disclosure); otherwise a logistic-regression classifier (`lr_full`) over 397 features: the 384-value Output01 vector plus 13 caption features (hashtag counts, links, discount codes, prices, mentions, …) | Script rules + character TF-IDF logistic regression (`output_03_method_01_SCRIPT_CHAR_TFIDF_LR`) |
| Encoder | `intfloat/multilingual-e5-small@fd1525a9…`, `query:` prefix, 128 tokens | none of its own; uses Output01's query vector of the same caption revision | none |
| Runs in | the worker process (`.local/venvs/output01`, torch 2.6.0) | its own interpreter (`OUTPUT02_PYTHON`, Python 3.12.16) | its own interpreter (`OUTPUT03_PYTHON`, Python 3.12.16) |
| Taxonomy | v1.0 ids (unchanged in `1.1-draft`); 47 rare subject tags suppressed (`unavailable_label_ids`) | ids from `1.1-draft` | ids from `1.1-draft` |
| Pinned by | `output01_ac_selection.json` (bundle and encoder manifest SHA-256, source hashes) | `output02_03_selection.json` | `output02_03_selection.json` |

Validation figures for the selected Output01 heads, measured by Mohit on the public-observable
validation split. Source A: the staged bundle's `manifest.json`, `metadata.heads.<head>.selection_score`,
with the metric named in `bundle.json` `protocol.head_metric`. Source B: Mohit's audit
[`docs/taxonomy_audit/TAXONOMY_AUDIT.md`](../taxonomy_audit/TAXONOMY_AUDIT.md), Step 4,
"Output01 (deployed A+C, public validation, head level)", column "F1".

| Head | Metric (source A) | Source A: bundle manifest | Source B: taxonomy audit |
|---|---|---:|---:|
| category | macro-F1, fixed 14 classes | 0.752 | 0.752 |
| subcategory | macro-F1, fixed 74 classes | 0.419 | 0.419 |
| intent | macro-F1, fixed 7 classes | 0.608 | 0.608 |
| editorial format | macro-F1, fixed 16 classes | 0.378 | 0.378 |
| subject tags | micro-F1 | **0.501** | **0.550** (the audit notes 47 of 90 tags suppressed: < 20 validation positives) |

The two sources agree except for subject tags; which tag set each figure covers is for Mohit to
confirm (open item). For Output03, the validation F1 for Hinglish is 0.53.

## Behaviour to know

- **Output01 input length:** captions are cut at 128 tokens. For posts the app syncs, the YouTube
  caption is the title followed by the description (`backend/app/adapters/youtube/social_data_adapter.py`),
  so the title is in the input; freeze v2 posts store no title, so their input is the description only.
  In the freeze run all YouTube descriptions and most Instagram captions were truncated.
- **Output02 band rule (Mohit's):** an Organic top class always gives band `low` (the band measures
  confidence in a commercial label); another class is `high` / `medium` only above its fitted
  threshold (precision targets 0.90 / 0.60). In the staged bundle Brand-sponsored (high and medium)
  and Affiliate (high) are unattainable, so `SPONSORED` comes only from rules and `sponsored_share`
  is an under-count.
- **Output03:** a romanised Hinglish caption can come out as `hindi`.
- **Platforms:** Output01 and Output02 read Instagram and YouTube posts only; other platforms get
  Output03 only.

## Status and activation

All three are registered as **candidate** (`scripts/content_intelligence.py register-models`).
Matching reads **active** models only. Activation needs a human check of a review sample, a
validation report and approval (`approved_at`, `validation_report_uri`); Output02 also needs a
human-reviewed reference (`metrics.validation_status` other than `not_human_reviewed`). The order
is in [../content_intelligence/RUNBOOK.md](../content_intelligence/RUNBOOK.md); open model items
(parity with Mohit's stored predictions, the Output01 training date, input length, Hinglish) are in
[../content_intelligence/ARCHITECTURE.md](../content_intelligence/ARCHITECTURE.md#open-items).
