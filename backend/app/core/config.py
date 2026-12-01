import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.database_url import normalize_database_url

STRUCTURED_METHODS = ("json_schema", "function_calling")


def parse_structured_mode(value: str) -> tuple[str | None, dict[str, str | None]]:
    """O4: ``AI_STRUCTURED_MODE`` as (method for every endpoint or ``None`` for "auto",
    {endpoint host or provider: method}). Raises ``ValueError`` on an unknown method."""
    default: str | None = None
    per_endpoint: dict[str, str | None] = {}
    for part in (p.strip() for p in (value or "").split(",")):
        if not part:
            continue
        key, _, method = part.rpartition("=")
        key, method = key.strip().lower(), method.strip().lower()
        if method not in (*STRUCTURED_METHODS, "auto"):
            raise ValueError(f"AI_STRUCTURED_MODE: unknown method {method!r} "
                             f"(use auto, {', '.join(STRUCTURED_METHODS)})")
        chosen = None if method == "auto" else method
        if key:
            per_endpoint[key] = chosen  # None: this endpoint stays "auto"
        else:
            default = chosen
    return default, per_endpoint


def parse_max_tokens_by_prompt(value: str) -> dict[str, int]:
    """O5: ``AI_MAX_TOKENS_BY_PROMPT`` ("explain_match_v1=128,…") as {prompt version: cap}.
    Raises ``ValueError`` on a malformed entry or a cap below 16."""
    caps: dict[str, int] = {}
    for part in (p.strip() for p in (value or "").split(",")):
        if not part:
            continue
        name, sep, number = part.partition("=")
        if not sep or not name.strip() or not number.strip().isdigit() or int(number) < 16:
            raise ValueError(f"AI_MAX_TOKENS_BY_PROMPT: bad entry {part!r} "
                             "(use prompt_version=tokens, tokens >= 16)")
        caps[name.strip()] = int(number)
    return caps


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        enable_decoding=False,
    )

    app_env: str = "local"
    app_name: str = "BrandBridge AI API"
    app_version: str = "0.1.0"
    api_v1_prefix: str = "/api/v1"

    supabase_url: str | None = None
    supabase_key: str | None = None

    database_url: str = "postgresql+psycopg://brandbridge:brandbridge@localhost:5432/brandbridge"
    # The API's connection pool (app/database/engine_options.py). The defaults are SQLAlchemy's
    # own (5 kept + 10 extra, wait 30 s), i.e. the behaviour before these settings existed.
    # Supabase's pooler has a fixed number of server connections shared by every client (API,
    # jobs, scripts): keep pool_size + max_overflow, times the API processes, well under it.
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=10, ge=0)
    db_pool_timeout_seconds: float = Field(default=30, gt=0)
    # Transaction-mode poolers (Supabase/Supavisor port 6543, PgBouncer) hand each transaction
    # to any server connection, so psycopg's prepared statements must be off there. "auto" turns
    # them off when DATABASE_URL uses port 6543; "on" / "off" force it. Only the API may use the
    # transaction pooler: the content worker, watcher and shadow job take session advisory locks.
    db_prepared_statements: Literal["auto", "on", "off"] = "auto"

    # E5 marketplace search uses an explicitly downloaded, pinned local snapshot.
    search_model_path: Path = Path(__file__).resolve().parents[3] / ".local/search/model"
    # Re-encode a brand's / campaign's search vectors after it is saved (search_refresh.py).
    search_refresh_on_save: bool = True
    # Torch CPU threads for the E5 encoder. EMBED_THREADS=auto (or empty) uses
    # os.cpu_count() - 1, leaving one core for the API.
    embed_threads: int | None = None
    # RAG retrieval (docs/rag/README.md, Retrieval): chunks returned, candidates per list
    # before fusion, the reciprocal-rank-fusion constant, and adjacent-chunk expansion.
    rag_top_k: int = 5
    rag_candidates: int = 20
    rag_rrf_k: int = 30
    rag_neighbours: bool = False
    # Heading rule used when ingesting PDFs: False = Title Case / ALL CAPS / ':' / '2.' only
    # (bigger sections; best dev recall@5 in the F3 chunking experiment), True = also
    # sentence-case headings (smaller sections).
    rag_sentence_case_headings: bool = False
    # RAG answering (docs/rag/README.md §15): generation on/off (off = search_only), the
    # in-process answer cache lifetime, and the answer length limit.
    rag_llm_enabled: bool = True
    rag_cache_ttl_seconds: int = 86400
    rag_max_answer_words: int = 120
    # Interactive answers (the app): one model request with a total deadline; on expiry
    # the answer falls back to extractive. Batch scripts keep LLM_TIMEOUT_SECONDS and
    # LLM_MAX_RETRIES.
    rag_llm_timeout_seconds: float = 5
    rag_llm_max_retries: int = 0
    # Run 3 (docs/rag/README.md §17). The defaults are the frozen run 3 configuration (dev
    # decisions of 27 Nov); run 2 is answer prompt v1, rules / fallback "f61", no total
    # deadline and no prompt trim.
    # - answer prompt: v1 (run 2) or v2 (scope + evidence quotes, FIX 1b / FIX 2);
    # - total deadline for the whole answer (FIX 3): None = run 2's per-call deadline
    #   (RAG_LLM_TIMEOUT_SECONDS); a number = the model gets what is left after retrieval
    #   (run 3: 5 s, the §17 latency decision rule);
    # - prompt trim (FIX 3): excerpts sent to the model and words kept per excerpt
    #   (None = all RAG_TOP_K excerpts, whole; run 3: all 5, 150 words each).
    rag_answer_prompt: Literal["v1", "v2"] = "v2"
    # Router rule set (FIX 1a): "f61" = run 2's rules, "run3" = plus the new groups.
    rag_router_rules: Literal["f61", "run3"] = "run3"
    # Extractive fallback (FIX 4): "f61" = run 2, "run3" = weighted overlap + list headings.
    rag_extractive: Literal["f61", "run3"] = "run3"
    rag_total_deadline_seconds: float | None = Field(default=5, gt=0)
    rag_prompt_top_k: int | None = Field(default=None, ge=1)
    rag_max_excerpt_words: int | None = Field(default=150, ge=20)
    # POST /knowledge/ask (docs/rag/README.md §16). Off by default: the endpoint is a 404.
    # Limits are in-process (one API instance): model-call slots (no slot within 100 ms ->
    # extractive "busy"), per-user requests per minute / per day (-> 429), and model calls per
    # day for the whole instance (resets at midnight Pacific, like Gemini's quota; past it ->
    # extractive).
    rag_enabled: bool = False
    # R8: AI sample guidelines (app/ai/rag/samples.py). Off: retrieval leaves out every chunk
    # marked provenance AI_SAMPLE, so loading them changes nothing for any user. On: they can be
    # cited, and an answer that cites one carries the "sample guideline" disclaimer.
    rag_sample_guidelines_enabled: bool = False
    rag_llm_concurrency: int = 4
    rag_user_per_minute: int = 10
    rag_user_per_day: int = 100
    rag_daily_llm_limit: int = 400
    search_semantic_floor: float = Field(default=0.75, ge=-1, le=1)

    # Content intelligence worker: also store each post's Output01 query vector
    # (content_item_embeddings, about 1.5 KB per post). On locally; decided per environment.
    content_store_post_vectors: bool = True
    # worker --watch rebuilds a creator's content clusters after each completed run, from the
    # stored Output01 vectors of this role ("query": the worker's own; see content_clusters.py).
    content_cluster_role: Literal["query", "passage"] = "query"
    # GET /creators/{id}/content-analysis answers status "disabled" when this is false.
    content_analysis_enabled: bool = True
    # Content bundles v1.1 in shadow mode (D203): the candidate catch-up job scores posts with the
    # new models under their CANDIDATE versions only; nothing is activated and nothing a user sees
    # changes. Off by default. The bundle folder holds output01/, commercial_intent/, language/;
    # the base e5 folder is the pinned intfloat/multilingual-e5-small snapshot (hash-checked).
    content_shadow_enabled: bool = False
    content_shadow_bundles_dir: Path | None = None
    content_shadow_encoder_dir: Path | None = None
    content_shadow_batch_size: int = Field(default=64, ge=1, le=512)
    # Comma-separated emails whose posts the shadow job leaves alone (their creator and brand
    # profiles are never scored, revised or counted), e.g. accounts kept for manual checks.
    content_shadow_excluded_emails: str = ""
    # Comma-separated ml_split groups (creator or brand profiles) the shadow job leaves alone,
    # e.g. "test" so the held-out test creators stay untouched until the comparison.
    content_shadow_excluded_splits: str = ""
    # Comma-separated creator emails whose profile screen shows the v1.1 candidates' summary
    # (marked Preview) instead of the active models'. Matching and every other creator
    # are unaffected; nothing is stored. For testing v1.1 in the app (D206).
    content_shadow_preview_emails: str = ""
    # Creators in an ml_split group (the imported evaluation creators) keep their stated
    # categories and topics as imported, except these comma-separated emails (test accounts),
    # which the posts fill like any real creator (app/services/profile_autofill.py).
    content_autofill_split_emails: str = ""
    # Matching v3.1 (Phase 7): DiscoveryService, the recommendations / exclusions / matches /
    # shortlist / public-brand endpoints, Opportunities from stored scores, search keyword fallback
    # and generate on D08 confirm. Off: everything behaves as before.
    matching_v2_enabled: bool = False
    # Generate on D08 confirm runs in the request; past this many seconds it stops, the
    # confirmation stands and the campaign's set is cleared ("not_generated").
    matching_generate_timeout_seconds: float = 10.0
    # Topic 5 (HPC) speed-ups, off by default; every result is identical either way (checked by
    # the same_* correctness checks, hpc/t5/reports/M1_brief_facts.md).
    # T5_BRIEF_ONCE: read the campaign brief's intents once per campaign, not once per pair.
    t5_brief_once: bool = False
    # T5_FACTS_ONCE: generate-all loads the creators' campaign-independent facts once per run
    # (eligibility_v4.CreatorFactsCache); never used by a request.
    t5_facts_once: bool = False
    # T5_KEYWORD_ONCE: R6's blocked-keyword search once per campaign (per request in confirm).
    t5_keyword_once: bool = False
    # T5_EVIDENCE_LAZY: generate-all builds components/evidence only for pairs it may store.
    t5_evidence_lazy: bool = False
    # T5_INPUTS_ONCE: campaign-independent scoring inputs once per generate-all run.
    t5_inputs_once: bool = False
    # T5_RULES_VEC: creator table as arrays once per run; array decisions for seven rules.
    t5_rules_vec: bool = False
    # T5_WORKERS: generate-all scores campaigns in this many worker processes (needs
    # T5_FACTS_ONCE and T5_INPUTS_ONCE); 1 = the serial path. The confirm request never does.
    t5_workers: int = 1
    # T5_WORKER_FETCH: how a worker gets each campaign's own rows: "prefetch" (the main process
    # reads them and sends them with the task; workers have no database) or "engine" (each
    # worker has its own read-only engine).
    t5_worker_fetch: str = "prefetch"
    # T5_ORDER_HINT: optional JSON file {campaign_id: seconds} to schedule the slowest campaigns
    # first (longest processing time first); without it, campaigns go in their usual order.
    t5_order_hint: str = ""
    # T5_SEARCH_BATCH: a search-index rebuild encodes each group's documents together: their
    # 400-token pieces are flattened, sorted by token length and encoded T5_SEARCH_BATCH_SIZE at a
    # time; each document's vector is the mean of its own pieces in their original order. The
    # vectors are equal to the per-document ones within cosine 0.9999 but not bit-identical (the
    # batch shape changes the float summation order), so the P2 gate for a rebuilt index uses
    # tolerances (hpc/t5/reports/P2_search.md section 5). Batch 16 won the sweep.
    t5_search_batch: bool = False
    t5_search_batch_size: int = 16
    # T5_SEARCH_BULKWRITE: a search-index rebuild writes the changed documents' vectors a group
    # at a time (T5_SEARCH_GROUP documents of one kind) with set-based statements and one commit
    # per group, instead of one save and one commit per document. Without T5_SEARCH_BATCH the
    # encoding is unchanged (one encoder call per document, bit-identical vectors). Mode "insert"
    # (multi-row INSERT) or "copy" (COPY into a temporary staging table, then INSERT ... SELECT).
    t5_search_bulkwrite: bool = False
    t5_search_group: int = 200
    t5_search_write_mode: str = "insert"
    # T5_INGEST_LINEAR_CHUNK: the RAG chunker tokenises each sentence once and checks the exact
    # count only near the limit (app/ai/rag/chunk.py); the chunks are identical.
    t5_ingest_linear_chunk: bool = False
    # T5_INGEST_BATCH: a batch ingest (scripts/load_product_docs.py) embeds a group's new chunks
    # together: length-sorted, T5_INGEST_BATCH_SIZE per encoder call, vectors put back in order.
    # Vectors equal the per-document ones within cosine 0.9999 (not bit-identical).
    t5_ingest_batch: bool = False
    t5_ingest_batch_size: int = 16  # P13 sweep: 16 beat 32 and 64
    t5_ingest_group: int = 50  # documents per group (and per commit with T5_INGEST_BULKWRITE)
    # T5_INGEST_BULKWRITE: one commit per group instead of one per document; mode "copy" (COPY
    # into a temporary staging table, one INSERT; faster in the P13 smoke) or "commit" (the same
    # per-document writes, one commit per group). The stored rows are identical either way.
    t5_ingest_bulkwrite: bool = False
    t5_ingest_write_mode: str = "copy"
    # T5_WORKER_WARM: after a watch tick, the same (long-lived) worker process refreshes each
    # analysed creator's search vector (what the operator step search_index does), with the
    # encoder loaded once per process; the content clusters are rebuilt after every run anyway
    # (the queue's after_run). Run the
    # watch without --once (e.g. --interval 300) to keep models and child runtimes warm.
    t5_worker_warm: bool = False
    # What a run stores (0020_match_storage_slim, app/services/match_storage.py): per campaign
    # its top ELIGIBLE creators (E01), per creator her top campaigns (B11). Other pairs are
    # scored live when a screen asks (E02 / E04), never listed on E01.
    matching_store_per_campaign: int = 200
    matching_store_per_creator: int = 3
    # generate-all removes the stored rows of campaigns that ended more than this many days ago
    # (0 = keep them for ever, the default).
    matching_keep_ended_days: int = 0
    # How long a live "why not eligible" / unstored-pair answer is reused (in the process).
    matching_live_cache_seconds: int = 120
    # E03 recovery suggestions are computed once per stored run and kept this long (A3; 0 = off).
    # A pair scored on request (E02 / E04) is kept this long per stored run (A3; 0 = off).
    matching_pair_cache_seconds: int = 3600
    matching_suggestions_cache_seconds: int = 21600

    # LangChain chains (docs/ai/langchain-chains.md): "Why this match?", the proposal draft and
    # the brief parser. Off: their routes answer 404. Each chain falls back to plain code (a
    # template, or the rule-based reading already on D08) when the model is off or fails.
    ai_chains_enabled: bool = False
    ai_chain_timeout_seconds: float = 8
    ai_chain_max_retries: int = 2  # retries for a transient provider error (503 UNAVAILABLE)
    ai_chain_max_tokens: int = 1200
    # Data routing for the chains (app/ai/routing.py): real or gold data may go only to the
    # LLM_FALLBACK_* provider (Groq), and only when its Zero Data Retention is confirmed on the
    # provider's console. False: real-data calls use the template and nothing is sent.
    groq_zdr_confirmed: bool = False
    # Task C (30 Nov 2026), app/ai/chains/base.py. Provider order for the chains:
    #   groq_first (default): real data   -> LLM_FALLBACK_* (Groq) -> LLM_FALLBACK2_* (Groq) ->
    #                                         template; never Gemini.
    #                         synthetic   -> LLM_FALLBACK_* -> LLM_FALLBACK2_* -> LLM_* (Gemini)
    #                                         -> template.
    #   gemini_first: the order before (synthetic: LLM_* then LLM_FALLBACK_* once; real data:
    #                 LLM_FALLBACK_* only). Rollback without a redeploy.
    # groq_first moves to the next provider at once on a rate limit, 5xx or timeout (no SDK
    # retries): AI_CHAIN_TIMEOUT_SECONDS is per attempt, AI_CHAIN_TOTAL_BUDGET_SECONDS caps the
    # whole call. A 429 puts that model in a cooldown (its Retry-After, else
    # AI_PROVIDER_COOLDOWN_SECONDS); each Groq model is kept under AI_GROQ_TOKENS_PER_MINUTE
    # (estimated, in this process; 0 = no cap).
    ai_provider_order: Literal["groq_first", "gemini_first"] = "groq_first"
    ai_chain_total_budget_seconds: float = Field(default=12, gt=0)
    ai_provider_cooldown_seconds: float = Field(default=30, ge=0)
    ai_groq_tokens_per_minute: int = Field(default=7000, ge=0)
    # How long a "Why this match?" text is reused per (match row, viewer, prompt version), in the
    # process (Build Manual F9 cache; no table: the narrative is generated on demand).
    ai_explanation_cache_seconds: int = 86400
    # Brand-document excerpts a proposal draft may draw on (needs RAG documents; 0 = none).
    ai_guideline_chunks: int = 3
    # Cost estimate written to ai_execution_logs.estimated_cost (provider price per 1,000
    # tokens, in USD); 0 leaves it empty.
    ai_cost_per_1k_input_tokens: float = 0
    ai_cost_per_1k_output_tokens: float = 0

    # LangGraph campaign-match flow (Build Manual F12; docs/architecture/langgraph-workflow.md):
    # /ai/campaign-match routes. Off: 404. Needs AI_CHAINS_ENABLED and MATCHING_V2_ENABLED too.
    ai_workflow_enabled: bool = False
    # How many top matches the flow explains before the approval stop.
    ai_workflow_top_n: int = 5

    # HPC Topic 8 test bed (app/core/perf.py, hpc/t8/): Server-Timing header and one JSON log
    # line per request (SQL count and ms, stages, threads busy, loop lag). Off in every real
    # environment. PERF_DB_DELAY_MS sleeps before each SQL statement so a local database
    # behaves like a remote one; it applies only with instrumentation on, and never when
    # APP_ENV is production.
    perf_instrumentation: bool = False
    perf_db_delay_ms: float = Field(default=0.0, ge=0, le=1000)
    # Topic 8 E1 (app/services/search_cache.py): keep each search corpus (documents, vector
    # matrix, keyword tokens) in process memory instead of reading it from the database on every
    # search. A save in this process (search_refresh) invalidates it at once; changes made by
    # another process show up within PERF_SEARCH_CORPUS_TTL_S seconds.
    perf_search_corpus_cache: bool = False
    perf_search_corpus_ttl_s: float = Field(default=60.0, ge=1, le=3600)
    # Topic 8 E2: one encoder instance per process for search, search refresh and RAG (instead
    # of one each), with an LRU of query vectors (PERF_QUERY_CACHE_SIZE entries).
    perf_shared_encoder: bool = False
    perf_query_cache_size: int = Field(default=512, ge=0, le=100_000)
    # Topic 8 E5: the creator's Opportunities page loads every live campaign's requirements and
    # brand in one query each, instead of one query per campaign (an N+1 of ~2 x 34 statements).
    perf_opportunities_batch: bool = False
    # Topic 8 E4: how many sync handlers run at once per API process (AnyIO's thread limiter).
    # None keeps AnyIO's default of 40. Measured (E4b): a limit equal to DB_POOL_SIZE +
    # DB_MAX_OVERFLOW deadlocks under load, because the sign-in dependency keeps its connection
    # while the endpoint waits for a second thread; keep it above the pool, or see the next flag.
    perf_threadpool_limit: int | None = Field(default=None, ge=1, le=1000)
    # Topic 8 E4c: get_current_user ends its read-only transaction once the user is loaded, so
    # the connection goes back to the pool before the endpoint waits for its own thread (no
    # request then holds a connection without a thread). The user stays loaded and attached.
    perf_release_auth_connection: bool = False
    # Topic 8 E8: the E03 recovery suggestions score every relaxable rule's creators in one
    # score_campaign call (each creator fails exactly one rule, so the result is the same)
    # instead of one call per rule, which reloaded the campaign and creator facts each time.
    perf_excl_once: bool = False

    # HPC Topic 2 step profiler (app/observability/steps.py): off by default. When on, every
    # request writes one JSON line of step timings to HPC_STEP_TRACE_DIR (default
    # hpc/t2/traces at the repository root) and answers with an X-Step-Trace-Id header.
    hpc_step_profiling: bool = False
    hpc_step_trace_dir: str | None = None
    # While profiling, stream json_schema LLM calls (same result) to split TTFT from decode.
    hpc_llm_streaming: bool = True

    # HPC Topic 2 P9 optimisations (hpc/t2/LEARNING_REPORT.md, Part 3). All off by default;
    # each is measured before / after against the mock LLM.
    # O1: reuse chat clients per (provider, model, endpoint, timeout, tokens, retries, key),
    # build the chains' fallback client only when it is needed, and warm the chain libraries up
    # in the background at startup (the first call paid 3 s of imports, P7).
    ai_client_cache: bool = False
    # O2: the LangGraph explain step runs its N explain calls on up to this many threads (the
    # database work stays on the request thread, in order). 0 or 1: one after another.
    ai_parallel_explain_workers: int = 0
    # O3: one deadline for a whole chain run, across SDK retries, the repair retry and the
    # fallback provider: AI_CHAIN_TOTAL_BUDGET_SECONDS, defined once above with the groq_first
    # routing (default 12 s, which that routing needs).
    # O7: broken JSON gets the repair retry in both structured modes (P5 findings G1 / G2:
    # json_schema raised ValidationError → "error"; function_calling looked "blocked").
    ai_repair_invalid_json: bool = False
    # O4: the structured-output method, fixed instead of discovered. "auto" (default): try
    # json_schema, switch to function_calling once if the endpoint rejects it (one wasted call
    # per process). Otherwise one method for every endpoint ("json_schema") or a list per
    # endpoint host or provider, e.g. "127.0.0.1=json_schema,api.groq.com=function_calling"
    # (the rest stay "auto"). A fixed method has no fallback: a rejection is an error.
    ai_structured_mode: str = "auto"
    # O5: a max_tokens cap per prompt version, from the measured p99 reply length + 20 %
    # (hpc/t2/prompt_tokens.py), e.g. "explain_match_v1=128,campaign_parser_v1=512". A prompt
    # not listed keeps its default (AI_CHAIN_MAX_TOKENS for the chains, LLM_MAX_TOKENS for RAG).
    # Bounds a runaway reply; a normal reply is shorter than the cap and does not change.
    ai_max_tokens_by_prompt: str = ""
    # O6: hybrid retrieval in one SQL statement (vector + keyword candidates + the top
    # chunks' text) instead of five round trips, and a retrieval cache keyed on (question,
    # scope, corpus version) that skips the question encoder and the SQL on a repeat.
    rag_fused_sql: bool = False
    rag_retrieval_cache: bool = False
    rag_retrieval_cache_ttl_seconds: int = 600

    # Model development (BrandBridge freeze v1). Read-only trainer connection to the frozen image
    # (127.0.0.1:5433) and the writable local work database (brandbridge-work, 127.0.0.1:5435).
    # Neither is Supabase; both are optional and only used locally.
    bb_data: Path = Path.home() / "brandbridge_data"
    freeze_database_url: SecretStr | None = None
    work_database_url: SecretStr | None = None

    jwt_secret: SecretStr = SecretStr("change-me-in-development")
    jwt_algorithm: str = "HS256"
    # Build Manual names (JWT_*_TTL_*) first; the older names still work.
    access_token_expire_minutes: int = Field(
        default=30,
        validation_alias=AliasChoices("JWT_ACCESS_TTL_MINUTES", "ACCESS_TOKEN_EXPIRE_MINUTES"),
    )
    refresh_token_expire_days: int = Field(
        default=7,
        validation_alias=AliasChoices("JWT_REFRESH_TTL_DAYS", "REFRESH_TOKEN_EXPIRE_DAYS"),
    )

    # The refresh token travels only in an httpOnly cookie scoped to the auth routes,
    # so page scripts cannot read it. SameSite=strict holds while the frontend and API
    # share a site (localhost:5173 and localhost:8000 do); a cross-site deployment
    # needs "none" plus CSRF protection.
    refresh_cookie_name: str = "bb_refresh"
    refresh_cookie_samesite: Literal["lax", "strict", "none"] = "strict"
    # Unset means secure everywhere except local development, which runs on plain http.
    refresh_cookie_secure: bool | None = None

    cors_origins: str | list[str] = Field(
        default_factory=lambda: ["http://localhost:5173"]
    )

    # Files people upload (brand guideline PDFs). Local disk for now; git-ignored.
    uploads_dir: Path = Path(__file__).resolve().parents[3] / "data" / "uploads"

    # Where uploaded brand documents are stored for RAG ingestion (Build Manual).
    document_storage_path: Path = Path("./storage/documents")

    # The one encoder for search, RAG and content intelligence. Its revision is pinned in
    # app.core.content_policy.ENCODER_REVISION; E5SearchEncoder refuses any other snapshot.
    embedding_model: str = "intfloat/multilingual-e5-small"
    embedding_dim: int = 384

    # One chat-model configuration for the backend (docs/rag/README.md §6): Gemini through
    # its OpenAI-compatible endpoint. The key is passed to the client in code
    # (app/ai/llm/provider.py); it is never logged or returned.
    llm_provider: str = "openai_compatible"
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    llm_model: str = "gemini-3.5-flash-lite"
    llm_api_key: SecretStr | None = None
    llm_reasoning_effort: Literal["none", "minimal", "low", "medium", "high"] = "low"
    # A second OpenAI-compatible provider the LangChain chains switch to when the first one is
    # unavailable, overloaded, times out or fails (e.g. Groq: https://api.groq.com/openai/v1,
    # llama-3.3-70b-versatile). Empty: no fallback. Same temperature, timeout and token budget;
    # no reasoning_effort. Its key is never logged or returned either.
    llm_fallback_provider: str | None = None
    llm_fallback_base_url: str | None = None
    llm_fallback_model: str | None = None
    llm_fallback_api_key: SecretStr | None = None
    # Task C: a second fallback (e.g. Groq openai/gpt-oss-120b, same key and base URL), tried
    # after LLM_FALLBACK_* when AI_PROVIDER_ORDER=groq_first. Empty: skipped.
    llm_fallback2_provider: str | None = None
    llm_fallback2_base_url: str | None = None
    llm_fallback2_model: str | None = None
    llm_fallback2_api_key: SecretStr | None = None
    llm_temperature: float = 0
    llm_timeout_seconds: float = 8
    llm_max_tokens: int = 400
    llm_max_retries: int = 1

    # Recommendation pipeline: retrieve TOP_N candidates, return TOP_K after reranking.
    recommendation_top_n: int = 75
    recommendation_top_k: int = 10
    creator_side_gate: float = 0.5
    min_transferable_fit: float = 0.62

    google_client_id: str | None = None
    google_client_secret: str | None = None
    youtube_api_key: str | None = None
    youtube_region_code: str = "IN"
    youtube_language_code: str = "en"
    youtube_max_creators: int = 100
    youtube_max_videos_per_creator: int = 20
    youtube_search_pages_per_query: int = 1
    youtube_request_delay_seconds: float = 0.1
    youtube_search_queries: str | list[str] = Field(
        default_factory=lambda: [
            "fitness India",
            "nutrition India",
            "gym India",
            "beauty India",
            "skincare India",
            "makeup India",
            "technology India",
            "smartphone India",
            "gaming India",
            "food India",
            "cooking India",
            "travel India",
            "fashion India",
            "finance India",
            "education India",
        ]
    )

    meta_app_id: str | None = None
    meta_app_secret: str | None = None

    @field_validator("jwt_secret")
    @classmethod
    def secret_is_not_the_default(cls, value: SecretStr, info: ValidationInfo) -> SecretStr:
        """Stop a deployment going out on the placeholder secret."""
        if info.data.get("app_env", "local") != "local":
            secret = value.get_secret_value()
            if secret == "change-me-in-development" or len(secret) < 32:
                raise ValueError(
                    "JWT_SECRET must be set to a value of at least 32 characters "
                    "outside local development"
                )
        return value

    @property
    def refresh_cookie_path(self) -> str:
        return f"{self.api_v1_prefix}/auth"

    @property
    def refresh_cookie_is_secure(self) -> bool:
        if self.refresh_cookie_secure is not None:
            return self.refresh_cookie_secure
        return self.app_env != "local"

    @field_validator("database_url", mode="before")
    @classmethod
    def parse_database_url(cls, value: str) -> str:
        return normalize_database_url(value)

    @field_validator(
        "llm_provider", "llm_base_url", "llm_model", "llm_reasoning_effort", "llm_temperature",
        "llm_timeout_seconds", "llm_max_tokens", "llm_max_retries", mode="before",
    )
    @classmethod
    def blank_llm_setting_uses_default(cls, value: object, info: ValidationInfo) -> object:
        """An empty ``LLM_PROVIDER=`` line in .env keeps the default instead of blanking it."""
        if isinstance(value, str) and not value.strip():
            return cls.model_fields[info.field_name].default
        return value

    @field_validator("ai_structured_mode")
    @classmethod
    def valid_structured_mode(cls, value: str) -> str:
        parse_structured_mode(value)  # fail at startup, not on the first AI call
        return value

    @field_validator("ai_max_tokens_by_prompt")
    @classmethod
    def valid_max_tokens_by_prompt(cls, value: str) -> str:
        parse_max_tokens_by_prompt(value)
        return value

    def max_tokens_for(self, prompt: str | None, default: int) -> int:
        """O5: the cap for this prompt version, or ``default`` when none is set."""
        if not prompt or not self.ai_max_tokens_by_prompt:
            return default
        return parse_max_tokens_by_prompt(self.ai_max_tokens_by_prompt).get(prompt, default)

    @field_validator("embed_threads", mode="before")
    @classmethod
    def auto_embed_threads(cls, value: object) -> object:
        if isinstance(value, str) and value.strip().lower() in ("", "auto"):
            return None
        return value

    @field_validator("llm_api_key", "llm_fallback_api_key", "llm_fallback_provider",
                     "llm_fallback_base_url", "llm_fallback_model", mode="before")
    @classmethod
    def blank_llm_key_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("freeze_database_url", "work_database_url", mode="before")
    @classmethod
    def parse_optional_database_url(cls, value: object) -> object:
        if isinstance(value, SecretStr):
            value = value.get_secret_value()
        if isinstance(value, str):
            value = value.strip()
            return normalize_database_url(value) if value else None
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return []
            if value.startswith("["):
                parsed = json.loads(value)
                if not isinstance(parsed, list):
                    raise ValueError("CORS_ORIGINS JSON value must be a list")
                return [str(origin) for origin in parsed]
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        raise ValueError("CORS_ORIGINS must be a comma-separated string or list")

    @field_validator("youtube_search_queries", mode="before")
    @classmethod
    def parse_youtube_search_queries(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, list):
            return [str(query).strip() for query in value if str(query).strip()]
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return []
            if value.startswith("["):
                parsed = json.loads(value)
                if not isinstance(parsed, list):
                    raise ValueError("YOUTUBE_SEARCH_QUERIES JSON value must be a list")
                return [str(query).strip() for query in parsed if str(query).strip()]
            return [query.strip() for query in value.split(",") if query.strip()]
        raise ValueError("YOUTUBE_SEARCH_QUERIES must be a comma-separated string or list")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
