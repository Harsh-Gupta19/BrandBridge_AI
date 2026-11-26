# Taxonomy v1.2 — notes

Candidate changes found while freezing `dataset_v1`. Nothing here changes taxonomy v1.1-draft
or the frozen labels; these are inputs for a later taxonomy revision.

## Subject tags that repeat a subcategory

A post with the subcategory already says what the tag says, so the tag adds no information and
counts the same fact twice in tag metrics.

| Subject tag | Subcategory it repeats | Posts with both (dataset_v1) |
|---|---|---:|
| `family_and_relationships` | `lifestyle_and_daily_life__family_and_relationships` | see the [dataset card](dataset_v1_card.md#label-noise-notes-not-fixed-annotation-is-closed) |
| `religion_and_devotion` | `spirituality_and_motivation__religion_and_devotion` | see the dataset card |

Options for v1.2: drop or rename the tag, or make it a cross-category tag with a narrower
definition.
