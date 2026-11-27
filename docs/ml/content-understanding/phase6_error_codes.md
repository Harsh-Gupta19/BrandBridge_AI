# Phase 6 — coded error sheet: counts

250 validation errors coded by the project owner (one coder; the 25-item self-recheck is reported separately). Counts only — the sheet stays local / on the private Drive. A row can carry several codes.

## Rows mentioning each code

| Code | Meaning | commercial_intent | intent | language | subcategory | subject_tags | Total |
|---|---|---|---|---|---|---|---|
| G1 | gold label wrong | 37 | 26 | 33 | 12 | 16 | 124 |
| G2 | gold ambiguous (two labels defensible) | 2 | 11 | 4 | 12 | 20 | 49 |
| T1 | taxonomy overlap (labels too close) | 0 | 0 | 0 | 15 | 0 | 15 |
| C1 | missing context (caption too short / visual-only) | 0 | 3 | 0 | 4 | 2 | 9 |
| C2 | information past the 256-token cut | 0 | 0 | 0 | 0 | 0 | 0 |
| P1 | boilerplate / template text dominates | 0 | 0 | 0 | 0 | 0 | 0 |
| P2 | misleading hashtags | 0 | 0 | 0 | 0 | 0 | 0 |
| L1 | code-mixed language | 0 | 0 | 0 | 0 | 0 | 0 |
| M1 | clear model error (clear caption, clear label) | 11 | 12 | 25 | 10 | 6 | 64 |
| R1 | rule misfire | 0 | 0 | 0 | 0 | 0 | 0 |
| O | other (explain in notes) | 0 | 0 | 0 | 2 | 9 | 11 |

## One bucket per row

"both wrong" = gold wrong and the model also wrong (G1 + M1); "O: below / low threshold" = tag decisions explained by the per-label thresholds (D141).

| Bucket | commercial_intent | intent | language | subcategory | subject_tags | Total |
|---|---|---|---|---|---|---|
| C1 | 0 | 3 | 0 | 1 | 1 | 5 |
| C1;M1 | 0 | 0 | 0 | 0 | 1 | 1 |
| G1 | 37 | 24 | 21 | 10 | 15 | 107 |
| G1;O | 0 | 0 | 0 | 1 | 0 | 1 |
| G2 | 2 | 11 | 4 | 10 | 19 | 46 |
| G2;C1 | 0 | 0 | 0 | 2 | 0 | 2 |
| M1 | 11 | 10 | 13 | 9 | 4 | 47 |
| O | 0 | 0 | 0 | 1 | 1 | 2 |
| O: below threshold | 0 | 0 | 0 | 0 | 6 | 6 |
| O: low threshold | 0 | 0 | 0 | 0 | 2 | 2 |
| T1 | 0 | 0 | 0 | 14 | 0 | 14 |
| T1;C1 | 0 | 0 | 0 | 1 | 0 | 1 |
| both wrong (G1 + M1) | 0 | 2 | 12 | 1 | 1 | 16 |

## Caveats and limitations

- **Single coder.** Every code comes from one person (the project owner).
- **Anchoring.** The coder saw the model's prediction next to the gold label, which can inflate G1 ("gold wrong") — the noise-adjusted estimates below are therefore optimistic upper bounds for the model, not corrected scores.
- **The 25-item self-recheck measures consistency, not this bias:** a coder can be consistently anchored.
- **Future gold set: blind double annotation** — two annotators, model output hidden, adjudicated disagreements (commercial intent first, D148).
- **Every test result carries the label-noise note** (D147): on the weak heads, about half of the sampled validation errors were coded as label problems.
- **No relabelling in this experiment** (D155): the gold labels have known errors, but dataset_v1 stays frozen until this experiment's results are reported. Relabelling, guideline fixes and a blind double-annotated gold set are a separate follow-up experiment planned from these results (priority: commercial intent, then language, then subcategory).

## Where the G1 rows come from (label source before the freeze, platform, provenance)

G1 rate = share of the head's 50 sampled errors coded G1, by label source; Fisher exact test AI-finalised vs imported. Error population = all validation errors of the sampled system for that head.

| Head (system) | G1 rows | G1 by source (ai / imported) | G1 rate ai / imported | Fisher OR, p | Error population ai / imported | G1 by platform (IG / YT) | G1 by provenance (public / synthetic) |
|---|---|---|---|---|---|---|---|
| commercial_intent (A) | 37 | 27 / 10 | 0.75 / 0.71 | 0.83, 1.00 | 63% / 37% | 17 / 20 | 24 / 13 |
| intent (C1) | 26 | 13 / 13 | 0.48 / 0.57 | 1.40, 0.58 | 37% / 63% | 11 / 15 | 15 / 11 |
| language (A) | 33 | 10 / 23 | 0.56 / 0.72 | 2.04, 0.35 | 27% / 73% | 24 / 9 | 31 / 2 |
| subcategory (C2) | 12 | 8 / 4 | 0.31 / 0.17 | 0.45, 0.33 | 30% / 70% | 4 / 8 | 10 / 2 |
| subject_tags (C2) | 16 | 8 / 8 | 0.29 / 0.36 | 1.43, 0.76 | 38% / 62% | 7 / 9 | 10 / 6 |

## Noise-adjusted post accuracy (single-coder estimates, upper bounds)

Post accuracy = share of the head's validation posts with no error (unweighted; for tags and formats the whole label set must match). Each of the 50 sampled errors is credited back as model-correct: G1 alone = 1, G2 (without G1 / M1) = 0.5, everything else (including G1 + M1 "both wrong" and threshold rows) = 0. The sample is re-weighted to the error population by stratum (platform; for commercial intent and language also the quota confusion pair), then extrapolated to all errors of that system; 95% intervals from 2,000 stratified bootstrap resamples of the sample. Not a substitute for a blind gold set.

| Head (system) | Validation posts | Errors | Observed accuracy | Credited share of errors | Adjusted accuracy [95% CI] |
|---|---|---|---|---|---|
| commercial_intent (A) | 16,215 | 886 | 0.945 | 0.80 | 0.989 [0.976, 0.997] |
| intent (C1) | 14,493 | 2,105 | 0.855 | 0.60 | 0.943 [0.922, 0.961] |
| language (A) | 16,310 | 2,031 | 0.875 | 0.43 | 0.929 [0.908, 0.950] |
| subcategory (C2) | 16,082 | 3,128 | 0.805 | 0.47 | 0.896 [0.871, 0.922] |
| subject_tags (C2) | 8,052 | 3,891 | 0.517 | 0.54 | 0.777 [0.720, 0.835] |
