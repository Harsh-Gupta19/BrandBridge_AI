# Creators can ask about a product before applying

Until now a creator could only ask about campaigns they were linked to (a proposal, an invitation,
a collaboration or a PASS match), so "Ask about their rules" on an Opportunities campaign was
disabled until they applied.

## Rule
A **published, discoverable campaign with a product** (the campaign and its brand both discoverable)
is *open*: any creator can ask about it, **for its shared product sheet only**.

| Document | Linked creator | Not linked (open campaign) |
|---|---|---|
| Shared product sheet of the campaign's product | yes | **yes** |
| Documents attached to the campaign | yes | no |
| AI sample guideline (RAG_SAMPLE_GUIDELINES_ENABLED) | yes | no |
| `INTERNAL` documents | no | no |

- The creator must name the campaign (`campaign_id`) or its product. A question with no campaign
  still searches only the campaigns they are linked to, so answers never mix brands.
- An unpublished or non-discoverable campaign stays a plain 404, like a missing one.
- `GET /knowledge/campaigns?brand_id=` lists that brand's open campaigns (`link = "open"`,
  `askable = true`) for the brand page's "Their rules" card; `GET /knowledge/campaigns/{id}`
  returns an open campaign with only the product sheet in `shared_documents`. The creator's own
  unfiltered list is unchanged.
- No migration, no new flag. Code: `OPEN_CAMPAIGNS` in `chunk_search_repo.py`,
  `CreatorScope.open_campaign_id`, `KnowledgeApiService._open_campaign`.
