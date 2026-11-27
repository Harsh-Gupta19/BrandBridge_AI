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

## Affiliate wording and links on organic posts (guideline question)

Phase 5 found that affiliate wording ("affiliate link(s)", "commission(s) earned") and affiliate
links / parameters appear mostly on posts labelled `organic`: on train, only ~24% of posts with
affiliate wording (685 / 2,842) and ~21% with an affiliate link or parameter (637 / 2,972) are
labelled `affiliate_marketplace` (validation precision of the affiliate rule: 0.345). Most of
these are YouTube descriptions with a standing "some links are affiliate links" line or gear
links under content that is not about the product.

Guideline question for v1.2: when is a post `affiliate_marketplace` rather than `organic` with
boilerplate affiliate links? Options: (a) `affiliate_marketplace` only when the caption promotes
the linked product (the post is about buying it); (b) any affiliate link makes the post
`affiliate_marketplace`; (c) a separate flag `has_affiliate_links` beside an organic label.
Whatever is chosen, the definition and two or three examples should go into the commercial-intent
definitions before any re-annotation.
