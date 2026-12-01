"""Topic 8 E4: PERF_THREADPOOL_LIMIT sets how many sync handlers run at once (AnyIO's thread
limiter) when the app starts; unset, AnyIO's default (40) is kept.
"""

from __future__ import annotations

import anyio
from anyio.to_thread import current_default_thread_limiter

from app.core.config import Settings, settings
from app.main import app, lifespan


async def _limit_inside_lifespan() -> float:
    async with lifespan(app):
        return current_default_thread_limiter().total_tokens


def test_the_limit_is_applied_at_startup(monkeypatch):
    monkeypatch.setattr(settings, "rag_enabled", False)
    monkeypatch.setattr(settings, "perf_threadpool_limit", 16)
    assert anyio.run(_limit_inside_lifespan) == 16


def test_unset_keeps_anyio_default(monkeypatch):
    monkeypatch.setattr(settings, "rag_enabled", False)
    monkeypatch.setattr(settings, "perf_threadpool_limit", None)
    assert anyio.run(_limit_inside_lifespan) == 40


def test_the_setting_is_unset_by_default():
    assert Settings.model_fields["perf_threadpool_limit"].default is None
