from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.integrations.social_oauth.token_crypto import decrypt_token

logger = logging.getLogger(__name__)

# Job state is held in memory while processing and embedded in the provider's
# combined JSON once that file exists. No standalone jobs/*.json files are written.
PROJECT_ROOT = Path(__file__).resolve().parents[4]
JOBS: dict[str, dict[str, Any]] = {}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _combined_path(job: dict[str, Any]) -> Path | None:
    provider = job.get("provider")
    payload = job.get("payload") or {}
    if provider == "instagram" and payload.get("instagram_user_id"):
        return (
            PROJECT_ROOT
            / "data"
            / "raw"
            / "social_connections"
            / "instagram"
            / "combined"
            / f"{payload['instagram_user_id']}.json"
        )
    if provider == "youtube" and payload.get("channel_id"):
        return (
            PROJECT_ROOT
            / "data"
            / "raw"
            / "social_connections"
            / "youtube"
            / "combined"
            / f"{payload['channel_id']}.json"
        )
    return None


def _sync_job_into_combined(job: dict[str, Any]) -> None:
    path = _combined_path(job)
    if path is None or not path.exists():
        return
    try:
        combined = json.loads(path.read_text(encoding="utf-8"))
        combined["processing"] = {
            key: job.get(key)
            for key in (
                "job_id",
                "provider",
                "label",
                "status",
                "progress",
                "current_step",
                "error",
                "created_at",
                "updated_at",
                "started_at",
                "completed_at",
                "retry_count",
            )
        }
        if job.get("database_import"):
            combined["processing"]["database_import"] = job["database_import"]
        temp_path = path.with_suffix(path.suffix + ".tmp")
        temp_path.write_text(
            json.dumps(combined, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
        )
        os.replace(temp_path, path)
    except (OSError, ValueError, TypeError):
        logger.exception(
            "Could not embed processing status in combined JSON for job %s", job.get("job_id")
        )


def _read(job_id: str) -> dict[str, Any]:
    job = JOBS.get(job_id)
    if job is None:
        raise FileNotFoundError(job_id)
    return job


def _write(job: dict[str, Any]) -> None:
    JOBS[job["job_id"]] = job
    _sync_job_into_combined(job)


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
        # Credentials remain encrypted in this in-memory payload; it is not persisted separately.
        "payload": payload,
    }
    _write(job)
    return public_job(job)


def get_job(job_id: str) -> dict[str, Any]:
    return public_job(_read(job_id))


def public_job(job: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in job.items() if key != "payload"}


def update_job(
    job_id: str,
    *,
    status: str | None = None,
    progress: int | None = None,
    current_step: str | None = None,
    error: str | None = None,
    clear_error: bool = False,
    completed: bool = False,
) -> None:
    job = _read(job_id)
    if status is not None:
        job["status"] = status
    if progress is not None:
        job["progress"] = max(0, min(100, int(progress)))
    if current_step is not None:
        job["current_step"] = current_step
    if error is not None:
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
        update_job(
            job_id,
            status="processing",
            progress=5,
            current_step="Preparing secure credentials",
            clear_error=True,
        )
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
            from dataclasses import asdict
            from datetime import datetime, timedelta
            from uuid import UUID

            from app.adapters.instagram.social_data_adapter import persist_instagram_combined
            from app.database.session import SessionLocal
            from app.integrations.social_oauth.instagram import (
                collect_instagram_data,
                save_instagram_combined,
            )

            access_token = decrypt_token(payload["access_token_encrypted"])
            submitted_handle = payload.get("handle")
            token_exchange = payload.get("token_exchange_metadata") or {}
            long_lived = payload.get("long_lived_metadata") or {}
            instagram_user_id = str(payload["instagram_user_id"])

            update_job(
                job_id, progress=15, current_step="Collecting Instagram profile, media and insights"
            )
            data = collect_instagram_data(access_token, submitted_handle=submitted_handle)
            if str((data.get("profile") or {}).get("id")) != instagram_user_id:
                raise ValueError(
                    "Collected Instagram profile does not match the authorized account."
                )

            update_job(job_id, progress=75, current_step="Preparing combined Instagram JSON")

            update_job(
                job_id,
                progress=88,
                current_step="Saving combined Instagram data and encrypted token",
            )
            # Reconstitute token values in memory only; the integration's save function encrypts
            # the token before writing the combined JSON.
            token_exchange = dict(token_exchange)
            token_exchange["access_token"] = (
                payload.get("short_token_encrypted")
                and decrypt_token(payload["short_token_encrypted"])
                or access_token
            )
            long_lived = dict(long_lived)
            long_lived["access_token"] = access_token
            output_path = save_instagram_combined(
                instagram_user_id,
                handle=submitted_handle,
                token_exchange=token_exchange,
                long_lived_exchange=long_lived,
                data=data,
            )
            if payload.get("creator_id"):
                update_job(job_id, progress=94, current_step="Saving Instagram data to database")
                saved_payload = json.loads(output_path.read_text(encoding="utf-8"))
                expires_in = long_lived.get("expires_in")
                token_received = (saved_payload.get("authorization") or {}).get("token_received_at")
                received_at = (
                    datetime.fromisoformat(token_received) if token_received else datetime.now(UTC)
                )
                expiry = received_at + timedelta(seconds=int(expires_in)) if expires_in else None
                with SessionLocal() as db:
                    try:
                        imported = persist_instagram_combined(
                            db,
                            creator_id=UUID(payload["creator_id"]),
                            payload=saved_payload,
                            verified_by_oauth=True,
                            token_expires_at=expiry,
                        )
                    except Exception:
                        db.rollback()
                        raise
                job["database_import"] = asdict(imported)
        else:
            raise ValueError(f"Unsupported provider: {provider}")

        completion = "All data collected and saved"
        if provider == "instagram":
            completion = (
                "Saved to database successfully."
                if job.get("database_import")
                else "Combined JSON saved successfully; no database import requested."
            )
        update_job(
            job_id,
            status="completed",
            progress=100,
            current_step=completion,
            clear_error=True,
            completed=True,
        )

    except Exception as exc:
        logger.exception("Social data job %s failed", job_id)
        # Do not send tracebacks or secrets to the browser.
        safe_message = str(exc) or exc.__class__.__name__
        if JOBS.get(job_id, {}).get("provider") == "instagram":
            safe_message = "Instagram processing or database save failed. Check backend logs."
        update_job(
            job_id,
            status="failed",
            current_step="Processing failed",
            error=f"{exc.__class__.__name__}: {safe_message}",
            completed=True,
        )
