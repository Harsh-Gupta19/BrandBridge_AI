# RAG baseline before AI-written guidelines (Supabase, read-only)

Taken 27 Nov 2026 with SELECT-only queries in a read-only transaction on the shared Supabase
database (alembic `0018_matching_inputs`). Counts only: no question, answer, chunk or
document text. Purpose: the "before" picture for adding AI-written sample collaboration
guidelines, so RAG stops answering NOT_COVERED for guideline questions.

## 1. RAG answers logged (last 7 days)

The logged workflow is `RAG_ASK` (there is no `RAG_QUERY`). It is the only AI workflow in
`ai_execution_logs`: **7 rows in total, all on 24–25 Nov 2026**, all in brand scope, from
**3 distinct brands**. Too few to measure an improvement on; see the plan's evaluation note.

| Status | Answer source | Fallback reason | Rows |
|---|---|---|---|
| ANSWERED | model | – | 3 |
| NOT_COVERED | model | – | 2 |
| NOT_COVERED | extractive fallback | timeout | 1 |
| NOT_COVERED | extractive fallback | unavailable (503 / dropped) | 1 |
| **Total** | | | **7** |

- Answer source: `details.fallback` (`none` = the model answered, 5; `extractive`, 2). The
  `decided_by` field is a run 3 addition that is not deployed, so it is not in these rows.
- Route: all 7 `DOCUMENT` (none refused by the router).
- Retrieval hits (`details.chunks`): 5 chunks in 5 rows, **0 chunks in 2 rows**.
- Cache: 5 misses, 2 not applicable (no chunks).

**By what the brand in scope has:**

| Status | Brand has documents | Brand has a GUIDELINE | Rows |
|---|---|---|---|
| ANSWERED | yes (product sheets) | no | 3 |
| NOT_COVERED | yes (product sheets) | no | 2 |
| NOT_COVERED | **no documents at all** | no | 2 |

Every NOT_COVERED came from a brand without a guideline; 2 of 4 from a brand with no
documents at all (the 2 rows with 0 retrieval hits).

## 2. Document model

- `documents`: `document_type` CHECK in (PRODUCT_SHEET, GUIDELINE, OTHER); `ingest_status`
  (PENDING / PROCESSING / READY / FAILED); `visibility` (INTERNAL, SHARED_WITH_CREATORS);
  `owner_type` / `owner_id`, `brand_profile_id`, `product_id`, `campaign_id`, `title`,
  `filename`, `storage_uri`, `mime_type`, `checksum` (unique per brand), `language`,
  `ingest_error`, `uploaded_by`, timestamps.
- **There is no provenance field on `documents`** (no `data_provenance`, no metadata JSON).
  `document_chunks.metadata` (JSONB) exists but is empty on every row. Marking AI-written
  documents would need a convention (title / filename / storage path, or chunk metadata) or a
  migration (not without approval).
- Contents today: **1,086 documents, all PRODUCT_SHEET, READY, SHARED_WITH_CREATORS, owner
  BRAND; 0 GUIDELINE, 0 OTHER.** 4,911 chunks, all `passage` role, all embedded with E5
  revision `fd1525a9…` (0 without a vector).
- Ingest path used for product sheets: `scripts/load_product_docs.py` (`--db supabase
  --confirm-supabase`, dry run first) → `KnowledgeService.ingest(document_id)`
  (`app/services/knowledge.py:121`: extract → spec-heading chunker ≤ 380 tokens → E5
  `passage:` embedding locally → `replace_chunks`), resumable; `embed_pending()` fills
  missing vectors. Text guidelines go in through `scripts/import_guidelines.py`
  (writes `<uploads_dir>/guidelines/<document_id>.txt`, creates a GUIDELINE document, then the
  same ingest), today used only for the evaluation guidelines in the local rag-work database.

## 3. Brands

| | Brands |
|---|---|
| All brand profiles | 339 |
| With ≥ 1 campaign | **269** |
| With ≥ 1 published campaign | 160 |
| With product sheets | 268 |
| With ≥ 1 campaign **and** product sheets | 268 |
| With ≥ 1 campaign and no documents | 1 |
| With a GUIDELINE | **0** |

By vertical (brands with ≥ 1 campaign): beauty 53, fashion 51, tech 49, fitness 37,
entertainment 23, travel 18, food 16, lifestyle 12, kids 9, none 1.

Audience language (there is no language field on brands; proxy = the languages required by
the brand's campaign requirements, 268 brands with requirements): **includes Hindi 259**,
regional without Hindi 9, English only 0. Language codes across requirements: en 584, hi 485,
mr 125, kn 74, ta 63, bn 54, te 50, gu 21, ml 10, pa 8, as 7, or 6.

**No evaluation data in Supabase:** 0 users with an `@eval.local` email, 0 brand profiles
described "[EVAL ONLY]", 0 GUIDELINE (or non-product-sheet) documents. The evaluation brands
and guidelines exist only in the local rag-work database.

## 4. Size

Supabase: **421 MB** (441,923,251 bytes). Largest 15 tables (total size incl. indexes and
TOAST; rows are planner estimates):

| Table | Size | ≈ rows |
|---|---|---|
| creator_content_items | 289 MB | 158,064 |
| social_metric_snapshots | 34 MB | 12,745 |
| document_chunks | 32 MB | 4,834 |
| creator_profiles | 8.6 MB | 1,660 |
| creator_representations | 8.3 MB | 1,289 |
| creator_availability | 7.0 MB | 48,911 |
| campaigns | 5.3 MB | 648 |
| social_connections | 2.8 MB | 72 |
| rate_card_items | 2.5 MB | 6,497 |
| brand_profiles | 2.4 MB | 339 |
| pair_labels | 2.2 MB | 3,549 |
| brand_representations | 1.6 MB | 305 |
| social_accounts | 1.6 MB | 2,988 |
| content_item_embeddings | 1.5 MB | 272 |
| campaign_representations | 1.4 MB | 216 |

`match_scores`, `match_evidence`, `eligibility_exclusions` on Supabase: **0 rows each**.

**Local copy where `generate-all` ran: not found on this machine.** The running local
databases are `freeze` (alembic `0013_brand_vertical`; `match_scores` 40 kB, `match_evidence`
8 kB, `eligibility_exclusions` 8 kB, **0 rows each**, exact `count(*)`; database 267 MB) and
the rag-work evaluation database (not inspected, as asked). The stopped containers
(`brandbridge-postgres`, last up 2 weeks ago; `bb-worker-testdb`) predate the discovery work
and were not started. The generate-all sizes need the machine where it ran.

## 5. Secrets

Non-empty `LLM_FALLBACK_API_KEY` in `.env.example` history: **no**. A key-shaped Groq value
anywhere in git history: **no** (the only `gsk_` mention is prose in a testing guide).
