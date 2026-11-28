"""LLM call budget, throttle and a file-backed answer cache for the RAG scripts.

- ``LLMBudget``: at most ``per_minute`` calls in any 60 s (sleeps when needed) and at most
  ``limit`` calls in total, counted across runs in ``<BB_DATA>/rag_eval/llm_calls.json``.
  A structured call may use 2 model calls (one repair retry), so a call is allowed only
  when 2 remain.
- ``FileAnswerCache``: the answer cache (same keys as the in-process cache) kept in
  ``<BB_DATA>/rag_eval/answer_cache.json``, so re-runs don't call the model again.
Both files hold counts and cached answers to synthetic questions only; no secrets.
"""

from __future__ import annotations

import json
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


class BudgetExceeded(SystemExit):
    pass


def quota_day() -> str:
    """Gemini's quota day: the date in US Pacific time (resets at midnight Pacific)."""
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
    except Exception:  # no tz database on this machine: UTC-8
        return (datetime.now(UTC) - timedelta(hours=8)).date().isoformat()


class LLMBudget:
    """``per_day`` (run 3): at most this many requests per quota day, counted in the same
    file under ``days``; None = no daily cap (the F6 runs before run 3)."""

    def __init__(self, path: Path, *, limit: int = 120, per_minute: int = 12,
                 initial: int = 0, per_day: int | None = None) -> None:
        self.path, self.limit, self.per_minute, self.per_day = path, limit, per_minute, per_day
        self._recent: deque[float] = deque()
        self.used = initial
        self.days: dict[str, int] = {}
        self.waited_seconds = 0.0
        if path.is_file():
            stored = json.loads(path.read_text(encoding="utf-8"))
            self.used = stored.get("used", initial)
            self.days = stored.get("days", {})
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"used": self.used, "limit": self.limit,
                                         "per_day": self.per_day, "days": self.days}),
                             encoding="utf-8")

    def used_today(self) -> int:
        return self.days.get(quota_day(), 0)

    def left_today(self) -> int | None:
        return None if self.per_day is None else self.per_day - self.used_today()

    def fits(self, requests: int) -> bool:
        """Whether ``requests`` more would stay within the total and today's cap."""
        if self.used + requests > self.limit:
            return False
        return self.per_day is None or self.used_today() + requests <= self.per_day

    def before_call(self) -> None:
        if self.used + 2 > self.limit:
            raise BudgetExceeded(f"LLM budget reached: {self.used}/{self.limit} calls used")
        if self.per_day is not None and self.used_today() + 2 > self.per_day:
            raise BudgetExceeded(f"Today's LLM cap reached: {self.used_today()}/"
                                 f"{self.per_day} calls (quota day {quota_day()})")
        now = time.monotonic()
        while self._recent and now - self._recent[0] >= 60:
            self._recent.popleft()
        if len(self._recent) >= self.per_minute:
            pause = 60 - (now - self._recent[0]) + 0.5
            self.waited_seconds += pause
            time.sleep(pause)
        self._recent.append(time.monotonic())

    def count_request(self, _request=None) -> None:
        """httpx request hook: count every HTTP request to the model, SDK retries included."""
        self.used += 1
        day = quota_day()
        self.days[day] = self.days.get(day, 0) + 1
        self._recent.append(time.monotonic())
        self._save()

    def log_response(self, response) -> None:
        """httpx response hook: one line per model request (time, HTTP status, elapsed
        until the headers) in ``<budget file>.requests.jsonl``. No URL query, body or key."""
        started = getattr(response.request, "extensions", {}).get("bb_started")
        line = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "status": response.status_code,
                "ms": round((time.monotonic() - started) * 1000) if started else None}
        with self.path.with_suffix(".requests.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")

    def _stamp(self, request) -> None:
        request.extensions["bb_started"] = time.monotonic()
        self.count_request(request)

    def http_client(self):
        import httpx

        return httpx.Client(event_hooks={"request": [self._stamp],
                                         "response": [self.log_response]})

    def record(self, calls: int) -> None:
        if calls:
            self.used += calls
            day = quota_day()
            self.days[day] = self.days.get(day, 0) + calls
            for _ in range(calls - 1):  # a repair retry is a second call in the window
                self._recent.append(time.monotonic())
            self._save()


class FileAnswerCache:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._items: dict[str, dict[str, Any]] = (
            json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {})

    def get(self, key: str) -> dict[str, Any] | None:
        return self._items.get(key)

    def set(self, key: str, value: dict[str, Any]) -> None:
        self._items[key] = value
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self._items, ensure_ascii=False, indent=1),
                             encoding="utf-8")
