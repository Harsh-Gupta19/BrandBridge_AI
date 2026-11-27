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
