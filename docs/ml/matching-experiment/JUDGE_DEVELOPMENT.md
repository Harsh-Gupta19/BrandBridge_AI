# Pair judge: development (Stage 3)

Development of the judge that writes the v5 pair labels (Claude Sonnet 5.5, through Claude Code
subagents; decisions M07–M13). Only train-split pairs from `pairs-v4-ai-train` were used. No
validation or test labels were read. Aggregates only.

## Set-up

- **Rubric** pair-rubric-v1, unchanged (M07). Clarifications go only in the prompt's NOTES block.
- **Card:** the v4 card, `pair_cards.compact()` over `PairCardRepository` facts (M08). A blind
  check refuses any build in which an id or a hidden field name appears on a card.
- **Samples:** stratified by campaign objective (3) × v4 class (the lower v4 side rating, 0–3),
  with proportional allocation and fixed seeds. dev2 never draws dev1 pairs.
- **Batches:** shuffled batches of 25 with one fresh subagent per batch. Each subagent reads only
  its own batch file. 10% of cards are repeated, each repeat in a later batch than its original.
  Every returned file passed `validate_batch` and the check that no card is missing.

## Results (judge vs v4, original cards only)

| | dev1 · prompt v1 | dev2 · prompt v2 |
|---|---|---|
| Pairs (+ repeats) | 200 (+20) | 100 (+10) |
| Brand: exact / within-1 / QWK | 43.5% / 91.5% / 0.554 | 48.0% / 92.0% / 0.563 |
| Creator: exact / within-1 / QWK | 44.0% / 94.0% / 0.600 | 69.0% / 96.0% / 0.814 |
| Same side of positive (brand / creator) | 63.0% / 78.0% | 66.0% / 80.0% |
| mutually_relevant agreement | 78.0% | 80.0% |
| mutually_relevant positives (judge / v4 / both) | 48 / 58 / 31 | 28 / 28 / 18 |
| Unsure (judge / v4) | 15.0% / 5.0% | 4.0% / 3.0% |
| Skips | 3 | 0 |
| Self-agreement on repeats, within-1 (brand / creator) | 100% / 100% | 100% / 90% |
| Self-agreement on repeats, exact (brand / creator) | 75% / 85% | 80% / 70% |

Confusion matrices (rows = judge 0–3, columns = v4 0–3):

| | Brand | Creator |
|---|---|---|
| dev1 v1 | `[35,8,1,0] [11,24,13,11] [0,44,21,17] [0,5,3,7]` | `[32,9,2,0] [38,37,20,3] [7,12,9,20] [0,0,1,10]` |
| dev2 v2 | `[16,3,0,0] [9,11,6,3] [0,20,18,4] [0,5,2,3]` | `[31,1,1,0] [2,21,8,1] [2,8,5,5] [0,0,3,12]` |

**Pooling rule (M11):** within-1 is at least 85% on both sides in both rounds, so the new train
labels may be pooled with v4 for training.

## Disagreements read (dev1, the 20 with the largest gap; reasons in aggregate)

- **Hard creator refusals (about 9 of 20).** When the deal type is not among the creator's deals,
  or the pay is below their minimum rate, v4 rated the creator side 0. Prompt v1 noted the same
  facts but rated 1–2. Prompt v2 makes these cases 0, which follows the rubric's "would this
  creator take this campaign".
- **Brand side (about 8 of 20).** v4 sometimes rated 3 although city, language, in-person
  location or product did not match. It sometimes rated 1 when the fit was strong but the creator
  would refuse, which mixes the two sides. The judge's brand ratings follow the rubric more
  closely, so no change was made to move them toward v4. v2 states that creator preferences never
  lower the brand side.
- **Calibration.** v1 rarely used 3 and ticked unsure often. v2 says when to use 3 and allows
  unsure only when a missing fact could move a rating by more than one step.

## Frozen

Prompt v2 `2d57dfd7ec1e016d59ac7c567ee6c9470bb8a97e03e293856eeeedfdcd3d448b`, rubric
`f12144d0…ad03c`, card renderer `3e462c80…75c32`, card facts `f935a00a…6494e`, judge code
`84639056…e36d5`, rater wrapper `9f91aa7f…76601`. Full hashes are in M13.

## Known limits

- The v4 labelling instructions (`AI_LABELLING.md`) and the v4 card files are not available (M12),
  so the v4 prompt could not be compared directly.
- Cards are rendered from today's local data, so a card can differ from the one v4 rated where
  data changed since then (for example M02 / M03).
- dev1 and dev2 are different samples, so the v1 vs v2 difference includes sampling noise
  (100–200 pairs).

## Judge ratings used

330 (Stage 3: 220 + 110), out of a budget of about 2,000 (hard cap 2,100).
