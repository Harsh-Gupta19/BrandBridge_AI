# Model C — findings (validation)

## Structured-features trial: commercial intent gains per platform but not pooled (diagnostic)

The structured trial (C2 best + A's structured features before the category and
commercial-intent heads) was **not kept** under the pre-registered pooled rule (D111); the verdict
stands. Commercial macro-F1 rose +0.043 on Instagram and +0.046 on YouTube but only +0.008 pooled.

| Class | Weighted mix Instagram / YouTube | F1 Instagram base → structured | F1 YouTube | F1 pooled |
|---|---|---|---|---|
| brand_sponsored | 13.7% / 0.5% | 0.983 → 0.996 | 0.586 → 0.776 (+0.190) | 0.948 → 0.981 (+0.033) |
| affiliate_marketplace | 0.3% / 4.9% | 0.632 → 0.786 (+0.154) | 0.488 → 0.504 | 0.492 → 0.511 (+0.019) |
| self_promotion | 1.4% / 4.3% | 0.923 → 0.925 | 0.454 → 0.430 | 0.502 → 0.480 (−0.022) |
| organic | 84.7% / 90.4% | 0.996 → 0.999 | 0.938 → 0.939 | 0.955 → 0.957 |

Why: macro-F1 gives each class equal weight within the subset it is computed on. The features
mainly help the class that is **rare on each platform** (brand_sponsored on YouTube, affiliate on
Instagram); within a platform such a gain is a quarter of the macro, pooled it is diluted by the
platform where that class is common, and self_promotion's −0.022 offsets the rest. 454 of the 482
changed predictions are on YouTube (mostly affiliate → organic 145, organic → self_promotion 106).

## Top-3 Phase 6 ablations confirmed on C2's best (D140)

**These ran on C2's best configuration, before C1 was chosen (D158):** they show input effects
on a fine-tuned encoder, not on the final C1 model. Not rerun on C1.

Paired creator bootstrap vs the base run (1,000; \* = interval excludes 0). Validation mean primary:
base 0.7715; Tags off 0.7608; boilerplate off 0.7730; 512 tokens 0.7715.

| Head | Tags off | Boilerplate off | 512 tokens |
|---|---|---|---|
| category | −0.019 [−0.029, −0.012] \* | +0.001 [−0.004, +0.007] | −0.002 [−0.006, +0.002] |
| subcategory | −0.019 [−0.028, −0.010] \* | −0.009 [−0.015, −0.002] \* | −0.009 [−0.014, −0.003] \* |
| subject_tags | −0.009 [−0.016, −0.001] \* | +0.008 [+0.003, +0.013] \* | +0.005 [−0.003, +0.012] |
| editorial_format | −0.001 [−0.006, +0.004] | −0.002 [−0.006, +0.003] | +0.000 [−0.004, +0.005] |
| intent | +0.001 [−0.006, +0.009] | +0.007 [+0.000, +0.013] \* | +0.005 [−0.001, +0.012] |
| commercial_intent | −0.018 [−0.033, −0.004] \* (YouTube −0.073 \*) | +0.005 [−0.003, +0.014] | +0.000 [−0.020, +0.017] |

Confirmed on C: the Tags section matters (4 heads); 512 tokens does not help; boilerplate
cleaning is a wash. 18 comparisons: single small effects are exploratory.

## Multi-task design (not tested here)

Model C is one multi-task model (a shared encoder, one head per dimension). That is a **design
choice** in this experiment: the multi-task vs single-task comparison planned in protocol
section 7 was moved to the follow-up experiment (D154), so no claim is made that multi-task beats
single-task heads.

