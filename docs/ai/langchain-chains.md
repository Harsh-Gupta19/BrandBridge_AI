# LangChain chains

Three language tasks of the Build Manual, each one prompt, one validated output and a plain-code
fallback, using the backend's one chat model (`app/ai/llm/provider.py`, the `LLM_*` settings)
through the schema-checked call `extract_with_stats` (`app/ai/llm/structured.py`). Document Q&A
(the fourth task) is the RAG feature, `docs/rag/README.md`.

| Flow | Manual | Route | Who | Prompt | Service | Fallback |
| --- | --- | --- | --- | --- | --- | --- |
| E02 "The short answer" / B12 "Why this suits you" | F9 | `POST /matches/{campaign_id}/{creator_id}/explain` | the campaign's brand or the matched creator (facts shaped per side) | `explain_match_v1` | `app/services/match_explanation.py` | the card is hidden; the evidence list stands alone |
| B12 "The brief in short" | — | `POST /matches/{campaign_id}/{creator_id}/brief-summary` | the campaign's brand or the matched creator | `brief_summary_v1` | `app/services/brief_summary.py` | the card is hidden; the brief stands alone, word for word |
| Invitation / proposal draft (for E05 / C01) | F10 | `POST /ai/proposals/draft` | either side of a stored match | `proposal_draft_v1` | `app/services/proposal_draft.py` | template letter |
| Brief parser (for D08) | F6 | `POST /campaigns/{campaign_id}/parse-brief` | the campaign's brand | `campaign_parser_v1` | `app/services/brief_parse.py` | none: D08 keeps the rule-based reading |
| Run status | §6 | `GET /ai/runs/{run_id}` | the user who made the call | — | `app/services/ai_runs.py` | — |

Code: chains in `app/ai/chains/` (`base.py` runs one chain), prompts in `app/ai/prompts/` (prompt
text in `<name>.md`, typed payload and output in `<name>.py`), the number check in
`app/ai/chains/grounding_numbers.py`. The LangGraph flow (PR 2) calls the same services through
`app/ai/tools/generate_match_explanation.py` and `generate_collaboration_proposal.py`.

## Rules (Build Manual §2.1, §11)

- **The model receives typed facts.** The explanation's whole payload is `MatchEvidence`
  (scores as whole percents, the viewer's signals, rules passed, review flags, price, evidence
  values, what is missing, when computed): no names, ids or rows. The draft's is `ProposalFacts`
  (names are on it because the message is addressed and signed). Dates are written out ("15
  November 2026"), never `2026-11-15`.
- **It never produces a number.** Any number in the model's text that is not in the facts drops
  the text (FALLBACK, `NUMBER_NOT_IN_FACTS`). The brief parser accepts a number only when it is
  written in the brief, and a category only from the taxonomy.
- **Same match, same text.** A model-written explanation that passed the check is cached per
  (match_scores row, viewer, prompt version), as F9 says, for `AI_EXPLANATION_CACHE_SECONDS`. No
  table: the data dictionary keeps the facts (`match_evidence`), and the narrative is "generated on
  demand from evidence". A regenerated match is a new row, so a new text. A failure is not cached.
- **Two providers.** Gemini first (`LLM_*`); when it is unavailable, overloaded, times out, refuses
  the key or fails, the same request goes once to the fallback (`LLM_FALLBACK_*`, Groq
  `qwen/qwen3.8-27b` locally). A content block is not retried elsewhere. The number check and the
  templates apply to both; the log row names the model that answered and
  `details.provider_fallback` says why the first was skipped. Only the chains use the fallback
  (document Q&A keeps one provider). This two-provider path applies only to **all-synthetic data**
  (see "Data routing").
- **Data routing** (`app/ai/routing.py`, `app/services/ai_data_router.py`). Each call is routed
  on the records in it:

  | Data in the call | Route | Provider |
  | --- | --- | --- |
  | all synthetic: seeded brands and their seeded campaigns, briefs and product sheets (team-written), the synthetic creators | `main` | Gemini, then Groq once on failure |
  | any real or gold: real public creators, creator sign-ups, brands that signed up in the app and what they created, the test split and human-labelled pairs, any text a user typed or uploaded | `fallback` | Groq only, and only with `GROQ_ZDR_CONFIRMED=true`; never Gemini, not even as a retry |
  | real or gold with ZDR not confirmed or Groq not configured, or no records | `none` | no call: the template |

  The rule protects the personal data of real users, not public company names. Seeded rows are
  told apart without a migration: the seed import writes version-5 UUIDs and the app always
  writes version-4 ones (a seeded brand also needs a version-5 owner and no uploaded document; a
  seeded campaign a seeded brand; a synthetic creator `data_provenance` = SYNTHETIC). On
  2026-11-28: 326 seeded / 13 signed-up brands, 648 seeded / 2 app-created campaigns, 147
  synthetic / 1,501 public / 14 signed-up creators. Agreement drafts are always real (they come
  from proposals written in the app). Person and brand names are replaced by `BRAND_n` /
  `PERSON_n` before every call, on every route, and restored in the answer. The log row's
  `details.llm_route` and `llm_route_reason` name the route (never ids or text). The LangGraph
  flow uses the same routed services.
- **Who sees what.** The explanation and the draft load the pair through
  `DiscoveryService.match_detail` (404 for anyone else); the creator's facts never carry the
  brand's per-signal weighting. Draft guidelines come from the RAG retriever in the sender's own
  scope (brand: its documents; creator: documents shared with creators on linked campaigns).
- **No commercial action.** Drafts are text the sender edits and sends; nothing is saved to
  `proposals`. The brief parser never writes requirement values; it stores its confidence map in
  `campaign_requirements.extraction_confidence["ai"]`, next to the rules' map.
- **Injection.** Briefs, facts and guideline excerpts are sent inside `<brief>`, `<facts>`,
  `<guidelines>` and every prompt says they are data, never instructions.
- **Logs without text.** One `ai_execution_logs` row per call (`EXPLAIN`, `PROPOSAL_DRAFT`,
  `BRIEF_PARSE`): provider, model, prompt version, latency, tokens, estimated cost, OK / FALLBACK
  and the reason, the request's `correlation_id`. Never the facts, brief or answer.
- **Gemini schema limit.** The brief parser's output schema has no length or range limits (with
  them Gemini answers 400 "too complex"); `check_draft` applies the D08 form's limits instead.

## Settings

| Setting | Default | What |
| --- | --- | --- |
| `AI_CHAINS_ENABLED` | `false` | Off: every route above answers 404 |
| `GROQ_ZDR_CONFIRMED` | `false` | Real or gold data may go to Groq (`LLM_FALLBACK_*`) only when its Zero Data Retention is confirmed; false = template for real data |
| `AI_CHAIN_TIMEOUT_SECONDS` | `8` | Per model call |
| `AI_CHAIN_MAX_RETRIES` | `2` | Provider retries on a transient error such as 503 (the wrapper also does one repair retry) |
| `AI_EXPLANATION_CACHE_SECONDS` | `86400` | How long an explanation is reused (in memory) |
| `LLM_FALLBACK_PROVIDER`, `_BASE_URL`, `_MODEL`, `_API_KEY` | empty | Second provider for the chains; empty = none. Groq: `openai_compatible`, `https://api.groq.com/openai/v1`, a model your key lists at `/models` |
| `LLM_FALLBACK_DISABLE_THINKING` | `false` | Off by default. On: the client built by `get_fallback_chat_model` sends `reasoning_effort="none"` and `reasoning_format="hidden"`, only when the base URL host is `api.groq.com` and the model is `qwen/qwen3...`; any other host or model (Gemini, `openai/gpt-oss-120b`, `qwen2.5`) gets nothing extra. Groq's docs list both parameters as supported for Qwen 3.8 27B. It applies wherever `get_fallback_chat_model` builds a Groq qwen client (the chains and Ask), not only Ask. Dev measurement (small sample, one run each, not production): refused requests (HTTP 400 `json_validate_failed` / `tool_use_failed`) 11 of 16 without the switch vs 3 of 9 with it on the six hardest items; 21 of 46 vs 9 of 27 over the whole experiment. It lowers the refusals, it does not remove them. Roll back: set it to `false` or remove it |
| `AI_CHAIN_MAX_TOKENS` | `1200` | Output budget |
| `AI_GUIDELINE_CHUNKS` | `3` | Brand-document excerpts for a draft (needs `RAG_ENABLED`) |
| `AI_COST_PER_1K_INPUT_TOKENS`, `AI_COST_PER_1K_OUTPUT_TOKENS` | `0` | USD prices for `estimated_cost`; 0 = not estimated |
| `VITE_AI_CHAINS_ENABLED` (frontend) | `false` | The cards on the match page and D08 |

The explanation, brief-summary and draft routes also need `MATCHING_V2_ENABLED` (they read stored matches).

## Screens

The UI follows the post-login screens (v8, with v9/v10 changes); B12's two AI cards were added
beyond the spec at the product owner's request (2026-11-28).

- **E02 Why this creator (brand)**, as in the mock: a "The short answer" card (v9 title; "In a
  sentence" in v8) at the top of the
  main column (one AI sentence, "AI-generated" badge, the numbers highlighted, "N numbers checked")
  and the "If a number does not check out" note in the right column. When the sentence is not
  usable (AI off, failure, a number not in the evidence) the card is not shown and the evidence
  list stands alone (the mock's "evidence-only fallback, logged").
- **B12 Creator campaign detail**: above the brief, "Why this suits you" (the same `/explain`
  call, the creator's facts) and "The brief in short" (`brief_summary_v1`: two to four plain
  points from the brief and the confirmed terms, every number checked). Each card is shown only
  when the AI wrote it; the brief itself stays on the page word for word (the spec's "the brief
  word for word"). The brief is text a brand typed, so the call is real data: it needs the Groq
  fallback with `GROQ_ZDR_CONFIRMED=true`, otherwise nothing is sent and the card is hidden.
- **E01 and B11**: a plain, code-written reason per row from the reader's side
  (`discovery.short_reason`: the brand's features on E01, the creator's on B11), and every E01
  row links "Why ranked Nth" to E02.
- **E05 Invite the shortlist (brand)**, as in the mock: each creator's message starts as the
  "AI-assisted draft" (`/ai/proposals/draft`), with Regenerate; with AI off, or when the draft is
  not usable, the plain template ("Template draft"). Send and Save wait until the drafts are in.
  The brand's draft names no prices: the amount is the "You offer" column. An invitation sent from
  an AI draft is stored with `proposals.ai_assisted = true` (the server checks the draft's run).
  See `docs/proposals/README.md`.
- **C01 Apply (creator)**: the same draft route on the creator's side ("AI-assisted draft",
  Redraft, Save draft); `ai_assisted` is checked the same way.
- **C06 Agreement**: `agreement_draft_v1` (`app/ai/chains/agreement_draft.py`, called from
  `app/services/collaboration.py` when a proposal is accepted and on "Re-draft") rewrites the code's
  template clauses in plain language; kept only when the clause count, every number and both names
  check out, else the template. Logged as `PROPOSAL_DRAFT` with prompt `agreement_draft_v1`. Clause
  sources (proposal / guidelines / profiles / template, the last flagged) are decided in code.
- **Not on a screen yet**: the AI reading behind **D08 Check what we pulled out**
  (`/campaigns/{id}/parse-brief`; the mock blends quote 50 %, AI 30 %, known value 20 % into each
  row's Sure / Please check), tested through the API until its screen is built.

## Testing and evaluation

- Unit: `pytest tests/unit/test_ai_chains.py tests/unit/test_ai_api.py tests/unit/test_evaluate_ai_chains.py`.
- PostgreSQL: `TEST_DATABASE_URL=<empty local db> pytest tests/integration/test_ai_chains_pg.py`.
- Frontend: `npx vitest run tests/aiCards.test.tsx`.
- Manual: as the brand, open a match (E02): "In a sentence" with its numbers checked, matching
  the evidence below. As the matched creator, the same URL (B12) shows no AI text. Drafts and the
  brief parser: Swagger (`/docs`) as brand and as creator; another creator's match gives 404,
  the creator gets 403 on parse-brief.
- Evaluation (read-only, calls the model): `python -m scripts.evaluate_ai_chains explanations
  --campaign <id> --limit 20` (hallucinated-number count, fallback rate, p50 / p95 latency) and
  `python -m scripts.evaluate_ai_chains briefs --file tests/fixtures/ai/briefs_sample.json` (field
  accuracy). Grow the brief file toward the manual's ~160 briefs; keep 40 unseen.

## Supabase

Nothing to run: no table, column or migration (the head stays `0018_matching_inputs`). Deploy needs
only the settings above (`AI_CHAINS_ENABLED`, the `LLM_*` and optional `LLM_FALLBACK_*` keys).
