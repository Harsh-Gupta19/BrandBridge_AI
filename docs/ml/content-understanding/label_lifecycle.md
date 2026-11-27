# Label lifecycle and taxonomy versioning (Phase 8, design)

How a new label enters the BrandBridge taxonomy, from first sighting to use in matching. Design
only: nothing here changes production, the frozen `dataset_v1` or taxonomy v1.1-draft (D155).
Evidence for each step comes from Phase 8 (`phase8_report.md`).

## 1. Stages

| Stage | What happens | Who / what | Exit criterion |
|---|---|---|---|
| **Discover** | Cluster posts the models do not cover confidently (low confidence, abstained, `*_other`); keywords per cluster (Phase 8 B) | automatic, monthly | a cluster with ≥ 15 posts from ≥ 5 creators and coherent keywords |
| **Define** | Name, definition, keyword cues, parent (subcategory) or kind (tag / format), 3–5 positive and 3 near-miss examples | taxonomy owner | definition reviewed by a second person |
| **Provisional** | The label is added with `status: provisional` in a new MINOR taxonomy version (e.g. 1.2.0); models may score it (zero-shot / prototype), but nothing downstream uses it | release | — |
| **Annotate (active learning)** | Annotators label the most informative posts: highest new-label score near the decision boundary, plus cluster members; **blind** to model output, double-annotated with adjudication (D147–D148) | annotators | ≥ the support policy: ≥ 50 train posts from ≥ 10 creators, ≥ 20 posts / 5 creators in validation |
| **Retrain / update** | Head update on stored vectors first (cheapest, Phase 8 A; for a new single-label class use the balanced weighting, D167, or it is rarely predicted); full retrain at the next scheduled model release | ML | new-label AP and old-label macro-F1 reported against the previous release (no regression on old labels beyond the paired CI) |
| **Promote → active** | `status: active` in a PATCH or MINOR release | taxonomy owner | precision ≥ 0.90 on a blind audit sample of ≥ 50 predicted posts, support met, no regression on its parent |
| **Retire** | `status: deprecated`, then removed in the next MAJOR with a crosswalk | taxonomy owner | — |

**Provisional labels are never used by matching**: not in `content_areas`, creator profiles,
eligibility or ranking, and not shown to brands, until promoted. They may be shown to internal
reviewers with a "provisional" badge.

## 2. Versioning (semantic)

`MAJOR.MINOR.PATCH` for the taxonomy, pinned by SHA-256 like v1.1-draft:

| Change | Version step | Needs a crosswalk |
|---|---|---|
| Definition wording or cues only | PATCH | no |
| New label (provisional or active), promotion of a provisional label | MINOR | no |
| Rename, merge, split, move to another parent, removal | MAJOR | **yes** |

Every model bundle, run config and creator summary records the taxonomy version it used
(`taxonomy_version` + SHA-256); a summary computed under another version is marked stale.

## 3. Crosswalk (MAJOR changes)

A versioned file `crosswalk_<from>_<to>.json`: for every old id, the new id(s) and a rule.

| Rule | Meaning | Example |
|---|---|---|
| `same` | unchanged | — |
| `rename` | one-to-one, new id | `food_and_cooking_other` → `food_and_cooking__misc` |
| `merge` | several old ids → one new id | two near-identical tags → one |
| `split` | one old id → several new ids; old labels need re-annotation or a model to choose | `restaurants_and_eating_out` → `restaurants`, `street_food_stalls` |
| `remove` | no new id; posts become unlabelled for that field | — |

Stored predictions and annotations are migrated through the crosswalk; `split` never guesses —
affected posts are queued for annotation. Metrics are only compared across releases on labels
whose crosswalk rule is `same` or `rename`.

## 4. What Phase 8 measured for this design

- Adding a label back with k examples: zero-shot (k = 0), prototype and head update vs the full
  retrain upper bound (new-label AP, interference on old labels, time / cost).
- Discovery: whether hidden labels form a cluster (purity / recall), and candidate topics for
  taxonomy v1.2 (counts and keywords only in git).
