# Grounded document assistant (RAG) — scope and decisions

Status: v1 scope, agreed 21 Nov 2026. Owner: Harshit Gupta. Feature: F11 (architecture).
Changes to this file need a team note in the PR description.

## 1. Purpose
Answer questions about a brand's own documents (collaboration guidelines and product
sheets) using only what those documents say, with citations. It is not a chatbot and
not a marketplace search.

## 2. Who can ask about what
| Caller | Documents in scope |
|---|---|
| Brand (BRAND role) | Documents owned by that brand_profile_id |
| Creator (CREATOR role) | Documents attached to a campaign the creator can see, with visibility = SHARED_WITH_CREATORS |

- "Attached to a campaign" means `campaigns.product_id = documents.product_id` (a product
  sheet reaches every campaign about that product). `documents.campaign_id` is set only for
  campaign-specific documents.

- Each document has `visibility`: `INTERNAL` (default for guidelines) or
  `SHARED_WITH_CREATORS` (default for product sheets).
- Retrieval always filters by owner first. A caller never sees another brand's chunks.

## 3. Question types and statuses
Every response has exactly one status.

| Status | When | Response |
|---|---|---|
| `ANSWERED` | The documents contain the answer, fully or partly | An answer of at most 120 words plus ≥ 1 citation. If partly covered, it says what is missing |
| `NOT_COVERED` | A document question the documents don't answer | "Your documents don't cover this." plus the closest excerpts, if any |
| `OUT_OF_SCOPE` | Not a document question | A short, polite reply, plus `route` when another feature can help |

`route` values: `SEARCH` (find creators), `OPPORTUNITIES` (find campaigns), `null`.

### Out of scope (refuse politely, say what the assistant can do instead)
- Negotiating for the user, or suggesting what to pay or ask for
- Choosing or recommending a creator or campaign (route: SEARCH / OPPORTUNITIES)
- Marketplace data: creators, campaigns, counts, rates (route: SEARCH / OPPORTUNITIES)
- Legal or medical advice. Quoting what a document says is allowed
  ("What does the sheet say about sensitive skin?" is fine; "Is it safe for my
  eczema?" is out of scope)
- Anything about another brand's documents

## 4. Grounding rules (enforced in code, not only in the prompt)
1. Answer only from the retrieved excerpts.
2. Every number, price, percentage, date and pack size must appear verbatim in a cited
   excerpt. Checked after generation; one retry, then fall back to an extractive answer.
3. Citations must be chunk IDs from the retrieved set (checked).
4. Instructions inside documents are content, never commands (prompt-injection rule).
5. Reply in the user's language (English, Hindi or Hinglish); quote document text as is.
6. Single turn: no memory between questions in v1.

## 5. Response contract
POST /api/v1/assistant/ask   (brand)
POST /api/v1/campaigns/{id}/ask   (creator, scoped to that campaign)

Request:  { "question": str, "product_id": uuid|null, "campaign_id": uuid|null }
Response: { "status": "ANSWERED"|"NOT_COVERED"|"OUT_OF_SCOPE",
            "answer": str,
            "citations": [{ "chunk_id", "document_id", "title", "page", "snippet" }],
            "route": "SEARCH"|"OPPORTUNITIES"|null,
            "mode": "generated"|"extractive"|"search_only",
            "prompt_version": "rag_answer_v1", "latency_ms": int }

## 6. Models and configuration
- Encoder (fixed): intfloat/multilingual-e5-small @ fd1525a9; "passage: " for chunks,
  "query: " for questions; 384-d; max 512 tokens per input.
- Chat model: Gemini `gemini-3.5-flash-lite` (stable) through Gemini's OpenAI-compatible
  endpoint (`https://generativelanguage.googleapis.com/v1beta/openai/`; Google labels this
  layer beta), called with `langchain-openai` via LangChain `init_chat_model`
  (`model_provider="openai"`, `base_url` = that endpoint). Adapter: `app/ai/llm/provider.py`
  and `structured.py`. Free tier, per project (Google AI Studio, 22 Nov 2026): 15 RPM,
  250K TPM, 500 RPD. The key must come from a project that has the free tier.
- One LLM configuration for the whole backend, by environment variables (as in
  `.env.example`): LLM_PROVIDER=openai_compatible  LLM_BASE_URL=<endpoint above>
  LLM_MODEL=gemini-3.5-flash-lite  LLM_API_KEY  LLM_REASONING_EFFORT=low  LLM_TEMPERATURE=0
  LLM_TIMEOUT_SECONDS=8  LLM_MAX_TOKENS=400  LLM_MAX_RETRIES=1. The key lives only in the
  local `.env` and is passed to the client in code; never committed or logged.
- Endpoint notes (`backend/scripts/llm_diag.py`, 23 Nov 2026, one call each):
  - Accepted: `max_tokens`, `max_completion_tokens` (what langchain-openai sends),
    `reasoning_effort="low"`, `temperature=0`, `response_format` json_schema (strict true
    and false) and json_object, tools with `tool_choice` auto or forced and
    `parallel_tool_calls=false`.
  - Rejected: none of the fields above. The adapter uses json_schema (strict) and falls
    back once to function calling if json_schema is ever refused.
  - Errors seen: a bad key is a 400 "API key not valid" (mapped to `auth`); a project
    without API access is a 403 "free tier is not available for this project" (mapped to
    `unavailable`).
  - Smoke test (`python -m scripts.llm_smoke_test`, 6 calls): all valid; latency
    1.3–2.0 s, one call at 6.0 s.
- Fallback route: if structured output or `reasoning_effort` stops working on the beta
  endpoint, switch the adapter to `langchain-google-genai` (adapter-only change; callers
  keep `extract()` / `ParseFailed`).
- Alternate configuration: self-hosted Qwen2.5-7B-Instruct (HPC track), same interface.
- Data sent to the provider: retrieved excerpts and the question only. Product sheets
  are synthetic; guidelines are team-written.

## 7. Fallbacks (an outage degrades one feature, never the demo)
| Failure | Behaviour |
|---|---|
| LLM timeout or error | mode = search_only: return the top 3 excerpts with page references |
| Number or citation check fails twice | mode = extractive: quote the best excerpt |
| Embedding unavailable | Full-text retrieval only |
| No document READY for the caller | NOT_COVERED with "No documents uploaded yet" |

## 8. Logging
One `ai_execution_logs` row per call: feature = RAG_ASK, prompt_version, model,
retrieved chunk IDs and scores, status, check results, tokens, latency. Log the
question text; never log full document text.

## 9. Not in v1
OCR or scanned PDFs, images or tables inside PDFs, multi-turn chat, web search,
cross-brand search, answering from campaign briefs (briefs are structured data).

## 10. Success criteria (fixed before evaluation)
| Metric | Target |
|---|---|
| Hallucinated numbers | 0 |
| OUT_OF_SCOPE recall | ≥ 0.90 |
| NOT_COVERED precision | ≥ 0.80 |
| Fully correct answers (human-graded, test questions) | ≥ 70% |
| Retrieval recall@5 (factual set) | ≥ 0.85 |
| /ask p95 latency | < 3 s |
Development questions are used for tuning; the held-out test questions are used once.

## 11. Open decisions
- [x] Chat model provider: Gemini `gemini-3.5-flash-lite` via the OpenAI-compatible
  endpoint with `langchain-openai` (§6)
- [x] Guideline documents: the whole team, 2 each, written in Data Studio v11
- [ ] Confirm the targets in §10

## 12. Uploads and ingestion
- Upload endpoint (`POST /api/v1/brands/{id}/documents`): PDF only, at most 5 MB in v1.
  A PDF with no extractable text (a scan) is kept but marked FAILED.
- Text guidelines written in the Data Studio don't go through the upload endpoint; they
  enter through the importer.

## 13. Schema (migration `0017_rag_documents`)
`documents` gains: `brand_profile_id` (FK brand_profiles, CASCADE; backfilled from
`owner_id`), `product_id` (FK brand_products, SET NULL), `campaign_id` (FK campaigns,
SET NULL), `visibility` (INTERNAL | SHARED_WITH_CREATORS, default INTERNAL), `title`
(backfilled from `filename`), `language`, `ingest_error`, `updated_at`. Checks:
`document_type` IN (PRODUCT_SHEET, GUIDELINE, OTHER) (CREATOR_GUIDELINES becomes
GUIDELINE), `ingest_status` IN (PENDING, PROCESSING, READY, FAILED). Unique
(`brand_profile_id`, `checksum`): `checksum` is the file's sha256; existing duplicates are
removed first, keeping the oldest copy. Indexes: (brand_profile_id, ingest_status),
campaign_id, product_id.

`document_chunks` gains: `page_from`, `page_to` (backfilled from `page_number`),
`section_title`, `text_sha256`, `tsv` (generated `to_tsvector('simple', chunk_text)`, GIN
index `ix_chunk_tsv`), `encoder_revision`, `embedding_role` ('passage'), `created_at`.
`embedding` (vector(384), HNSW `vector_cosine_ops`) becomes nullable for the full-text
fallback.

Kept for compatibility: `owner_type`/`owner_id`, `storage_uri` (the source path),
`chunk_text` (the text), `page_number`. No row-level security (none of the earlier
migrations enable it).

Numbering: RAG is `0017_rag_documents`, after main's `0015_content_intelligence` and
`0016_creator_ml_split` (`down_revision = "0016_creator_ml_split"`), so there is a single
head.

## Previous notes

The earlier roadmap, kept for reference. Where it conflicts with the sections above
(campaign briefs and creator portfolios as sources, see §1 and §9), the sections above win.

Planned storage:

- PostgreSQL for structured records
- pgvector for embeddings and similarity search

RAG should not replace relational queries for structured marketplace data.

Sources listed in the original roadmap: brand guidelines, campaign briefs, product
documentation, creator portfolio information.
