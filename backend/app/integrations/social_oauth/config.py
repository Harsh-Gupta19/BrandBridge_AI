from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[4]


def load_env_files() -> None:
    """Load the root .env for the standalone social OAuth integration code."""
    for path in (PROJECT_ROOT / ".env",):
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            name, value = stripped.split("=", 1)
            os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))


load_env_files()


def env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return value


def required_env(name: str) -> str:
    value = env(name)
    if not value:
        raise RuntimeError(f"{name} is not configured")
    return value


YOUTUBE_API_KEY = env("YOUTUBE_API_KEY")
YOUTUBE_CLIENT_SECRET_FILE = Path(
    env(
        "YOUTUBE_CLIENT_SECRET_FILE",
        "backend/app/integrations/youtube/oauth/client_secret_web.json",
    )
)
if not YOUTUBE_CLIENT_SECRET_FILE.is_absolute():
    YOUTUBE_CLIENT_SECRET_FILE = PROJECT_ROOT / YOUTUBE_CLIENT_SECRET_FILE

YOUTUBE_OAUTH_REDIRECT_URI = env("YOUTUBE_OAUTH_REDIRECT_URI")
YOUTUBE_OAUTH_SCOPES = [
    item.strip()
    for item in env(
        "YOUTUBE_OAUTH_SCOPES",
        "https://www.googleapis.com/auth/youtube.readonly,"
        "https://www.googleapis.com/auth/yt-analytics.readonly,"
        "https://www.googleapis.com/auth/youtube.force-ssl",
    ).split(",")
    if item.strip()
]

# Requested but not required. Google lets people untick scopes on its consent screen, and
# youtube.force-ssl ("edit and delete your videos") is only needed to download captions, so
# signing in without it still connects the channel; transcripts are skipped.
YOUTUBE_OAUTH_OPTIONAL_SCOPES = [
    item.strip()
    for item in env(
        "YOUTUBE_OAUTH_OPTIONAL_SCOPES",
        "https://www.googleapis.com/auth/youtube.force-ssl",
    ).split(",")
    if item.strip()
]
YOUTUBE_CAPTIONS_SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"

INSTAGRAM_APP_ID = env("INSTAGRAM_APP_ID")
INSTAGRAM_APP_SECRET = env("INSTAGRAM_APP_SECRET")
INSTAGRAM_OAUTH_REDIRECT_URI = env("INSTAGRAM_OAUTH_REDIRECT_URI")
INSTAGRAM_API_VERSION = env("INSTAGRAM_API_VERSION", "vXX.X")
INSTAGRAM_OAUTH_SCOPES = [
    item.strip()
    for item in env(
        "INSTAGRAM_OAUTH_SCOPES",
        "instagram_business_basic",
    ).split(",")
    if item.strip()
]

# Platforms whose sign-in always returns to their *_OAUTH_REDIRECT_URI above, ignoring the
# frontend's own address. For local development where the platform rejects
# http://localhost (Meta does): e.g. OAUTH_REDIRECT_FROM_ENV=INSTAGRAM with
# INSTAGRAM_OAUTH_REDIRECT_URI=https://<your-tunnel>/api/v1/integrations/instagram/callback.
# Leave it empty on the published app.
OAUTH_REDIRECT_FROM_ENV = frozenset(
    item.strip().upper()
    for item in (env("OAUTH_REDIRECT_FROM_ENV", "") or "").split(",")
    if item.strip()
)

INSTAGRAM_AUTHORIZE_URL = "https://www.instagram.com/oauth/authorize"
INSTAGRAM_TOKEN_URL = "https://api.instagram.com/oauth/access_token"
INSTAGRAM_GRAPH_BASE = "https://graph.instagram.com"

BLUESKY_PUBLIC_API = env(
    "BLUESKY_PUBLIC_API",
    "https://public.api.bsky.app/xrpc",
)

STATE_TTL_SECONDS = int(env("SOCIAL_OAUTH_STATE_TTL_SECONDS", "600") or "600")

RAW_SOCIAL_ROOT = PROJECT_ROOT / "data" / "raw" / "social_connections"
YOUTUBE_RAW_DIR = RAW_SOCIAL_ROOT / "youtube" / "combined"
INSTAGRAM_RAW_DIR = RAW_SOCIAL_ROOT / "instagram" / "combined"

YOUTUBE_RAW_DIR.mkdir(parents=True, exist_ok=True)
INSTAGRAM_RAW_DIR.mkdir(parents=True, exist_ok=True)
