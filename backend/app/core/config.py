import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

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

    # E5 marketplace search uses an explicitly downloaded, pinned local snapshot.
    search_model_path: Path = Path(__file__).resolve().parents[3] / ".local/search/model"
    search_semantic_floor: float = Field(default=0.75, ge=-1, le=1)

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

    cors_origins: str | list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    # Files people upload (brand guideline PDFs). Local disk for now; git-ignored.
    uploads_dir: Path = Path(__file__).resolve().parents[3] / "data" / "uploads"

    # Where uploaded brand documents are stored for RAG ingestion (Build Manual).
    document_storage_path: Path = Path("./storage/documents")

    # Sentence-transformers model behind creator_representations (384 dimensions, see
    # app/ai/embeddings/encoder.py). Multilingual: creator captions are in English, Hindi,
    # Hinglish and other Indian languages. Changing it changes representation_version.
    embedding_model_name: str = "intfloat/multilingual-e5-small"
    embedding_dim: int = 384
    embedding_batch_size: int = 64
    # Dev-only probe endpoints (POST /ml/category-probe) that run the encoder inside the API.
    # Off by default so the base API never needs PyTorch; the ML container turns it on.
    enable_ml_probes: bool = False

    llm_provider: str = "anthropic"
    llm_model: str = "claude-sonnet-5-5"
    llm_api_key: SecretStr | None = None
    # For OpenAI-compatible providers (LLM_PROVIDER=openai_compatible): Groq, OpenRouter, Ollama.
    llm_base_url: str | None = None
    # Rupees per million tokens (input, output), for the estimated_cost column; 0 = free tier.
    llm_cost_per_mtok_in: float = 0.0
    llm_cost_per_mtok_out: float = 0.0
    llm_timeout_seconds: float = 30
    llm_max_retries: int = 1

    # Recommendation pipeline: retrieve TOP_N candidates, return TOP_K after reranking.
    recommendation_top_n: int = 75
    hnsw_ef_search: int = 200  # SET LOCAL for stage 2 retrieval (pgvector HNSW)
    recommendation_top_k: int = 10
    creator_side_gate: float = 0.5
    min_transferable_fit: float = 0.62
    # Publishing writes the campaign vector in the same transaction. When the ML stack is
    # not installed (the base API image) the publish still succeeds and the backfill script
    # fills the vector later, unless this is true, in which case publishing fails with 503.
    require_campaign_vector: bool = False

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

    @field_validator("llm_provider", "llm_model", mode="before")
    @classmethod
    def blank_llm_setting_uses_default(cls, value: object, info: ValidationInfo) -> object:
        """An empty ``LLM_PROVIDER=`` line in .env keeps the default instead of blanking it."""
        if isinstance(value, str) and not value.strip():
            return cls.model_fields[info.field_name].default
        return value

    @field_validator("llm_api_key", mode="before")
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
