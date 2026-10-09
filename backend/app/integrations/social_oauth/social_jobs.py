from __future__ import annotations

import json
import logging
import os
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.integrations.social_oauth.token_crypto import decrypt_token

logger = logging.getLogger(__name__)

# Project root: BrandBridge_AI/
PROJECT_ROOT = Path(__file__).resolve().parents[4]
JOBS_DIR = PROJECT_ROOT / "data" / "raw" / "social_connections" / "jobs"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _job_path(job_id: str) -> Path:
    # Prevent path traversal through caller-supplied IDs.
    if not job_id or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for ch in job_id):
        raise ValueError("Invalid job ID")
    return JOBS_DIR / f"{job_id}.json"


def _read(job_id: str) -> dict[str, Any]:
    path = _job_path(job_id)
    if not path.exists():
        raise FileNotFoundError(job_id)
    return json.loads(path.read_text(encoding="utf-8"))


def _write(job: dict[str, Any]) -> None:
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    path = _job_path(job["job_id"])
    fd, temp_name = tempfile.mkstemp(prefix=f".{job['job_id']}-", suffix=".tmp", dir=JOBS_DIR)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(job, handle, indent=2, ensure_ascii=False, default=str)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def create_job(provider: str, label: str | None, payload: dict[str, Any]) -> dict[str, Any]:
    job_id = str(uuid.uuid4())
    now = _now()
    job = {
        "job_id": job_id,
        "provider": provider,
        "label": label,
        "status": "queued",
        "progress": 0,
        "current_step": "Queued for background processing",
        "error": None,
        "created_at": now,
        "updated_at": now,
        "started_at": None,
        "completed_at": None,
        "retry_count": 0,
        # Secrets must already be encrypted by the caller before this is persisted.
        "payload": payload,
    }
    _write(job)
    return public_job(job)


def get_job(job_id: str) -> dict[str, Any]:
    return public_job(_read(job_id))


def public_job(job: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in job.items() if key != "payload"}


def update_job(job_id: str, *, status: str | None = None, progress: int | None = None,
               current_step: str | None = None, error: str | None = None,
               clear_error: bool = False, completed: bool = False) -> None:
    job = _read(job_id)
    if status is not None:
        job["status"] = status
    if progress is not None:
        job["progress"] = max(0, min(100, int(progress)))
    if current_step is not None:
        job["current_step"] = current_step
    if error is not None:
        # Avoid returning raw exception dumps or token-bearing URLs to the browser.
        job["error"] = str(error)[:1200]
    elif clear_error:
        job["error"] = None
    if status == "processing" and not job.get("started_at"):
        job["started_at"] = _now()
    if completed:
        job["completed_at"] = _now()
    job["updated_at"] = _now()
    _write(job)


def retry_job(job_id: str) -> dict[str, Any]:
    job = _read(job_id)
    if job["status"] == "processing":
        raise ValueError("This job is already processing.")
    if job["status"] == "completed":
        raise ValueError("This job has already completed.")
    job["status"] = "queued"
    job["progress"] = 0
    job["current_step"] = "Retry queued"
    job["error"] = None
    job["started_at"] = None
    job["completed_at"] = None
    job["retry_count"] = int(job.get("retry_count", 0)) + 1
    job["updated_at"] = _now()
    _write(job)
    return public_job(job)


def run_job(job_id: str) -> None:
    """Run one job after the OAuth callback has already returned its response."""
    try:
        job = _read(job_id)
        if job["status"] == "completed":
            return
        update_job(job_id, status="processing", progress=5, current_step="Preparing secure credentials", clear_error=True)
        job = _read(job_id)
        payload = job["payload"]
        provider = job["provider"]

        if provider == "youtube":
            from datetime import datetime
            from uuid import UUID

            from google.oauth2.credentials import Credentials

            from app.adapters.youtube.social_data_adapter import persist_youtube_combined
            from app.database.session import SessionLocal
            from app.integrations.social_oauth.youtube import (
                collect_youtube_analytics_for_videos,
                collect_youtube_data,
                collect_youtube_transcripts,
                save_youtube_combined,
            )

            credentials_json = decrypt_token(payload["credentials_encrypted"])
            credentials = Credentials.from_authorized_user_info(json.loads(credentials_json))
            channel_id = payload["channel_id"]
            handle = payload.get("handle")
            authorized = payload["authorized_channel"]

            update_job(job_id, progress=15, current_step="Collecting channel and video data")
            data_api = collect_youtube_data(credentials, channel_id)

            video_ids = [
                video["id"]
                for video in data_api.get("videos", [])
                if isinstance(video, dict) and video.get("id")
            ]
            update_job(job_id, progress=38, current_step="Collecting YouTube Analytics")
            analytics = collect_youtube_analytics_for_videos(credentials, video_ids)

            update_job(job_id, progress=55, current_step="Transcribing top videos (up to 10)")
            transcripts = collect_youtube_transcripts(
                credentials, data_api.get("videos", []), limit=10
            )

            update_job(job_id, progress=82, current_step="Saving combined YouTube JSON")
            output_path = save_youtube_combined(
                channel_id,
                handle=handle,
                authorized_channel=authorized,
                data_api=data_api,
                analytics=analytics,
                transcripts=transcripts,
                credentials=credentials,
            )

            # Preserve the current main-branch database import, but give it its own
            # session because the OAuth request's DbSession is closed after callback.
            creator_id_value = payload.get("creator_id")
            if creator_id_value:
                update_job(job_id, progress=90, current_step="Saving YouTube data to database")
                saved_payload = json.loads(output_path.read_text(encoding="utf-8"))
                db = SessionLocal()
                try:
                    persist_youtube_combined(
                        db,
                        creator_id=UUID(str(creator_id_value)),
                        payload=saved_payload,
                        verified_by_oauth=True,
                        token_expires_at=credentials.expiry,
                    )
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
                finally:
                    db.close()

        elif provider == "instagram":
            from app.integrations.social_oauth.instagram import (
                collect_instagram_data,
                save_instagram_combined,
                transcribe_top_instagram_media,
            )

            access_token = decrypt_token(payload["access_token_encrypted"])
            submitted_handle = payload.get("handle")
            token_exchange = payload.get("token_exchange_metadata") or {}
            long_lived = payload.get("long_lived_metadata") or {}
            instagram_user_id = str(payload["instagram_user_id"])

            update_job(job_id, progress=15, current_step="Collecting Instagram profile, media and insights")
            data = collect_instagram_data(access_token, submitted_handle=submitted_handle)

            update_job(job_id, progress=55, current_step="Selecting and transcribing top Instagram videos/Reels")
            media = data.get("media") or []
            if isinstance(media, dict):
                media = media.get("data") or []
            transcripts = transcribe_top_instagram_media(access_token, media, limit=10)
            data["transcripts"] = transcripts

            update_job(job_id, progress=88, current_step="Saving combined Instagram data and encrypted token")
            # Reconstitute token values in memory only; the integration's save function encrypts
            # the token before writing the combined JSON.
            token_exchange = dict(token_exchange)
            token_exchange["access_token"] = payload.get("short_token_encrypted") and decrypt_token(payload["short_token_encrypted"]) or access_token
            long_lived = dict(long_lived)
            long_lived["access_token"] = access_token
            save_instagram_combined(
                instagram_user_id,
                handle=submitted_handle,
                token_exchange=token_exchange,
                long_lived_exchange=long_lived,
                data=data,
            )
        else:
            raise ValueError(f"Unsupported provider: {provider}")

        update_job(job_id, status="completed", progress=100, current_step="All data collected and saved", clear_error=True, completed=True)

    except Exception as exc:
        logger.exception("Social data job %s failed", job_id)
        # Do not send tracebacks or secrets to the browser.
        safe_message = str(exc) or exc.__class__.__name__
        update_job(
            job_id,
            status="failed",
            current_step="Processing failed",
            error=f"{exc.__class__.__name__}: {safe_message}",
            completed=True,
        )
