import json
from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import AliasChoices, Field, SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.database_url import normalize_database_url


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
    # Name this client shows in pg_stat_activity (bb-api, bb-worker, bb-shadow, bb-nightly), so a
    # full pooler can be traced to its holder. Empty: the API's "bb-api", a job's own default.
    db_application_name: str | None = None
    # Calls slower than this are logged (app/core/timing.py). 0 turns the log off.
    slow_request_ms: int = Field(default=500, ge=0)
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
    # B4: saved Ask conversations (rag_messages, migration 0023). Off (default): nothing is stored,
    # the conversation endpoints answer 404 and `ask` ignores `conversation_id`.
    rag_conversations_enabled: bool = False
    # Retention (scripts/ops/rag_conversations_retention.py, a dry run unless --apply).
    rag_conversation_retention_days: int = Field(default=90, ge=1)
    rag_conversation_max_threads: int = Field(default=50, ge=1)
    rag_llm_concurrency: int = 4
    rag_user_per_minute: int = 10
    rag_user_per_day: int = 100
    rag_daily_llm_limit: int = 400

    # Public project assistant (docs/project_assistant/README.md). Off by default.
    project_assistant_enabled: bool = False
    # Comma-separated documents.id of the project report and FAQ (printed by
    # scripts/load_project_docs.py). Empty = the assistant is off.
    project_doc_ids: str = ""
    project_faq_title: str = "BrandBridge AI — Project FAQ"
    project_report_url: str = ""
    project_top_k: int = 12
    project_wide_top_k: int = 16
    project_max_answer_words: int = 1000
    project_total_timeout_seconds: float = 40
    project_llm_timeout_seconds: float = 35
    project_llm_max_tokens: int = 3000
    project_llm_concurrency: int = 4
    project_daily_llm_limit: int = 600
    project_ip_per_minute: int = 8
    project_ip_per_day: int = 80
    project_cache_ttl_seconds: int = 86400
    # Optional separate model for the assistant (e.g. Groq through its OpenAI-compatible
    # endpoint). Empty PROJECT_LLM_MODEL = use the LLM_* settings.
    project_llm_provider: str = "openai_compatible"
    project_llm_base_url: str = "https://api.groq.com/openai/v1"
    project_llm_model: str = ""
    project_llm_api_key: SecretStr | None = None
    project_llm_reasoning_effort: Literal["none", "minimal", "low", "medium", "high"] = "low"

    @property
    def project_doc_id_list(self) -> list[UUID]:
        ids: list[UUID] = []
        for part in self.project_doc_ids.split(","):
            part = part.strip()
            if part:
                try:
                    ids.append(UUID(part))
                except ValueError:
                    continue
        return ids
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
    # True: EVERY creator's profile screen shows the v1.1 summary (marked Preview), not only the
    # emails above. The same safeguards: matching and everything else keep using the active models,
    # nothing is stored, and a creator with no v1.1 rows yet sees the active models' summary as before.
    # A flag in App Service (CONTENT_SHADOW_PREVIEW_ALL), no deploy; false (default) turns it off.
    content_shadow_preview_all: bool = False
    # Creators in an ml_split group (the imported evaluation creators) keep their stated
    # categories and topics as imported, except these comma-separated emails (test accounts),
    # which the posts fill like any real creator (app/services/profile_autofill.py).
    content_autofill_split_emails: str = ""
    # Matching v3.1 (Phase 7): DiscoveryService, the recommendations / exclusions / matches /
    # shortlist / public-brand endpoints, Opportunities from stored scores, search keyword fallback
    # and generate on D08 confirm. On by default; MATCHING_V2_ENABLED=false restores the earlier behaviour.
    matching_v2_enabled: bool = True
    # HY matching (docs/matching/hy_matching.md): with scoring-v2 active, score AWARENESS campaigns
    # with scoring-v3 = 0.65 x B0's brand side (content models off) + 0.35 x content alignment.
    # Off by default; needs the campaign content requirements and the v1.1 content models.
    matching_hy_enabled: bool = False
    # Campaign content requirements (migration 0024): on D08 confirmation, read the brief with
    # campaign_parser_v2 (needs the AI chains) and store the seven content fields and the
    # requirement vector HY matching reads. Off by default; never blocks a confirmation.
    campaign_content_requirements_enabled: bool = False
    # Seconds the D08 confirmation waits for that read and the vector; past it the work finishes
    # in the background and the confirmation's match generation scores as scoring-v2.
    campaign_content_requirements_timeout_seconds: float = Field(default=8.0, gt=0)
    # Generate on D08 confirm runs in the request; past this many seconds it stops, the
    # confirmation stands and the campaign's set is cleared ("not_generated").
    matching_generate_timeout_seconds: float = 10.0
    # What a run stores (0020_match_storage_slim, app/services/match_storage.py): per campaign
    # its top ELIGIBLE creators (E01), per creator her top campaigns (B11). Other pairs are
    # scored live when a screen asks (E02 / E04), never listed on E01.
    matching_store_per_campaign: int = 200
    matching_store_per_creator: int = 3
    # Also store the top creators who need a human check (REVIEW), so E01 lists them with their
    # flags. Counted separately: they never take an eligible creator's place. 0 = not stored.
    matching_store_review_per_campaign: int = 0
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
    # Groq + Qwen 3.x only (ignored for every other host or model): send reasoning_effort="none"
    # and reasoning_format="hidden" so the model does not think before answering. Off by default.
    llm_fallback_disable_thinking: bool = False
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

    @field_validator("embed_threads", mode="before")
    @classmethod
    def auto_embed_threads(cls, value: object) -> object:
        if isinstance(value, str) and value.strip().lower() in ("", "auto"):
            return None
        return value

    @field_validator("db_application_name", mode="before")
    @classmethod
    def blank_application_name_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("llm_api_key", "llm_fallback_api_key", "project_llm_api_key",
                     "llm_fallback_provider",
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
