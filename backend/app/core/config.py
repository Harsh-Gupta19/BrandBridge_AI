import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationInfo, field_validator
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

    jwt_secret: str = "change-me-in-development"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 14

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

    # Sentence-transformers model behind creator_representations (384 dimensions, see
    # app/ai/embeddings/encoder.py). Changing it changes representation_version.
    embedding_model_name: str = "BAAI/bge-small-en-v1.5"
    embedding_batch_size: int = 64

    llm_provider: str | None = None
    llm_api_key: str | None = None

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
    def secret_is_not_the_default(cls, value: str, info: ValidationInfo) -> str:
        """Stop a deployment going out on the placeholder secret."""
        if info.data.get("app_env", "local") != "local":
            if value == "change-me-in-development" or len(value) < 32:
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
