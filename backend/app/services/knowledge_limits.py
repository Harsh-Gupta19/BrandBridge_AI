"""In-process protection for POST /knowledge/ask (docs/rag/README.md §16).

These limits live in the memory of ONE API process. With several instances each keeps its own
counts (the real limits multiply); a shared store (e.g. the database or Redis) would be
needed then.

- ``UserRateLimiter``: requests per user per minute (sliding window) and per day → 429.
- ``LLMGate``: at most ``concurrency`` model calls at once (no free slot within
  ``wait_seconds`` → "busy"), and at most ``daily_limit`` model calls per day for the whole
  instance (→ "daily_limit"). Both make the answer extractive instead of failing.

Days roll over at midnight America/Los_Angeles, when Gemini's daily quota resets.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import date, datetime
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")


def pacific_today() -> date:
    return datetime.now(PACIFIC).date()


class RateLimited(Exception):
    def __init__(self, window: str) -> None:  # "minute" | "day"
        super().__init__(window)
        self.window = window


class UserRateLimiter:
    def __init__(self, per_minute: int, per_day: int, *,
                 clock: Callable[[], float] = time.monotonic,
                 today: Callable[[], date] = pacific_today) -> None:
        self.per_minute, self.per_day = per_minute, per_day
        self._clock, self._today = clock, today
        self._minute: dict[str, deque[float]] = {}
        self._day: dict[str, tuple[date, int]] = {}
        self._lock = threading.Lock()

    def check(self, user_key: str) -> None:
        """Count one request for ``user_key``; raise RateLimited when over a limit."""
        with self._lock:
            now, today = self._clock(), self._today()
            day, count = self._day.get(user_key, (today, 0))
            if day != today:
                count = 0
            if count >= self.per_day:
                raise RateLimited("day")
            window = self._minute.setdefault(user_key, deque())
            while window and now - window[0] >= 60:
                window.popleft()
            if len(window) >= self.per_minute:
                raise RateLimited("minute")
            window.append(now)
            self._day[user_key] = (today, count + 1)


class LLMGate:
    def __init__(self, concurrency: int, daily_limit: int, *, wait_seconds: float = 0.1,
                 today: Callable[[], date] = pacific_today) -> None:
        self._slots = threading.BoundedSemaphore(max(1, concurrency))
        self.daily_limit, self.wait_seconds = daily_limit, wait_seconds
        self._today = today
        self._day, self._used = today(), 0
        self._lock = threading.Lock()

    @property
    def used_today(self) -> int:
        with self._lock:
            return 0 if self._day != self._today() else self._used

    def acquire(self) -> str | None:
        """None when a model call may go ahead (call ``release`` after it); otherwise the
        reason it may not: "daily_limit" or "busy"."""
        with self._lock:
            today = self._today()
            if today != self._day:
                self._day, self._used = today, 0
            if self._used >= self.daily_limit:
                return "daily_limit"
        if not self._slots.acquire(timeout=self.wait_seconds):
            return "busy"
        with self._lock:
            self._used += 1
        return None

    def release(self) -> None:
        self._slots.release()
