"""Groq pacing and token budgets for the guideline pipeline (Prompt 3). Self-contained, so the
guideline work doesn't depend on the run 3 changes to scripts/_llm_budget.py.

Per minute (Groq's limits, read from the x-ratelimit headers on 27 Nov 2026):
- at most ``per_minute`` requests in any 60 s across all models (6 by default);
- per model at most ``tokens_per_minute`` tokens in any 60 s (8,000 for both models).

Per rolling 24 h, from OUR OWN call log (``log_path``, one JSON line per call: time, model, role,
prompt and completion tokens, outcome), not from response headers:
- the writer model (Qwen) at most ``token_budgets[writer]`` tokens (GUIDELINE_DAILY_TOKEN_BUDGET,
  default 120,000 of Groq's 200,000 TPD, which every other use of the key shares, e.g. the
  run 3 judge);
- the verifier model separately (GUIDELINE_VERIFIER_DAILY_TOKEN_BUDGET, default 120,000).
``fits(model, tokens)`` says whether a call or a brand fits now; ``resume_at(model, tokens)``
when it will, as old calls leave the 24 h window.

At most ``per_day`` successful calls per Groq quota day (US Pacific) in ``path``
({"days": {day: {"ok", "rate_limited", "failed"}}}); 429s are counted apart.

The judge reserve: GUIDELINE_RESERVE_FOR_JUDGE=1, or a file named RESERVE_FOR_JUDGE in the
guideline data folder, makes guideline runs use 0 tokens (``reserved()``).
"""

from __future__ import annotations

import json
import os
import re
import time
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

WINDOW_SECONDS = 24 * 3600
RESERVE_FILE = "RESERVE_FOR_JUDGE"


def retry_seconds(message: str) -> float | None:
    """Groq's "Please try again in 1h2m3.4s" (or "3m4.464s", "45.2s") as seconds."""
    m = re.search(r"try again in ((?:\d+h)?(?:\d+m)?(?:[\d.]+s)?)", message)
    if not m or not m.group(1):
        return None
    parts = {unit: value for value, unit in re.findall(r"([\d.]+)([hms])", m.group(1))}
    return (float(parts.get("h", 0)) * 3600 + float(parts.get("m", 0)) * 60
            + float(parts.get("s", 0)))


def groq_daily_limit(error: str | None) -> tuple[str, float | None] | None:
    """Groq's own daily token limit (TPD, 200,000 per model on this account, rolling 24 h, shared
    with every other use of the key) from the error text of the call that failed: (the limit
    numbers without the organisation id, seconds until this request fits), or None when the 429
    was something else. Groq checks the PROMPT tokens against it, not max_tokens, so only the
    real request can tell; it is not in the response headers."""
    if not error or "tokens per day" not in error.lower():
        return None
    detail = error.split("(TPD):", 1)[-1].split(". Need more")[0].strip()
    return f"TPD {detail}", retry_seconds(error)


def next_quota_day_start() -> float:
    """When the next Groq / Gemini quota day starts (midnight US Pacific), as an epoch."""
    try:
        from zoneinfo import ZoneInfo

        now = datetime.now(ZoneInfo("America/Los_Angeles"))
    except Exception:  # no tz database: UTC-8
        now = datetime.now(UTC) - timedelta(hours=8)
        start = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        return (start + timedelta(hours=8)).replace(tzinfo=UTC).timestamp()
    start = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return start.timestamp()


def gemini_rate_limit(error: str | None) -> tuple[str, float]:
    """From a Gemini 429's text: (what was hit, epoch to resume). A per-day quota resumes at the
    next Pacific midnight; otherwise after the retry delay Gemini gives (60 s when none)."""
    text = error or ""
    if re.search(r"(?i)per.?day|PerDay|RPD|daily", text):
        return "Gemini daily request quota", next_quota_day_start()
    m = re.search(r"retry(?:Delay)?['\"]?\s*(?:in|:)\s*['\"]?([\d.]+)s", text)
    wait = float(m.group(1)) if m else 60.0
    return "Gemini per-minute request limit (the RAG eval shares the key)", time.time() + wait


def quota_day() -> str:
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
    except Exception:  # no tz database: UTC-8
        return (datetime.now(UTC) - timedelta(hours=8)).date().isoformat()


def env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def reserved(base: Path, setting: bool = False) -> str | None:
    """Why guideline runs must use 0 tokens now (the run 3 judge has Groq), or None. ``setting``
    is GUIDELINE_RESERVE_FOR_JUDGE as read from the .env; the process environment and the file
    are checked on every call, so either can be set while a run is going."""
    if setting or env_flag("GUIDELINE_RESERVE_FOR_JUDGE"):
        return "GUIDELINE_RESERVE_FOR_JUDGE is set"
    if (base / RESERVE_FILE).exists():
        return f"{base / RESERVE_FILE} exists"
    return None


def when(epoch: float) -> str:
    if epoch == float("inf"):
        return "never at this budget (one call is larger than the whole 24 h budget; raise it)"
    return datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M (local time)")


class DailyCapReached(SystemExit):
    pass


class GroqBudget:
    def __init__(self, path: Path, *, per_minute: int = 6, per_day: int | None = 200,
                 tokens_per_minute: int = 8000, token_budgets: dict[str, int] | None = None,
                 request_caps: dict[str, int] | None = None,
                 model_tokens_per_minute: dict[str, int] | None = None,
                 log_path: Path | None = None, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep,
                 wall: Callable[[], float] = time.time) -> None:
        self.path, self.per_minute, self.per_day = path, per_minute, per_day
        self.tokens_per_minute = tokens_per_minute
        # per-model minute limits (the Groq verifiers: 7,000 of their 8,000); others use the default
        self.model_tokens_per_minute = dict(model_tokens_per_minute or {})
        # requests per model per quota day, every request sent (a 429 too): Gemini 150 for this
        # pipeline (the RAG eval shares the key), the verifier 200
        self.request_caps = dict(request_caps or {})
        self.requests_by_day: dict[str, dict[str, int]] = {}
        self.token_budgets = dict(token_budgets or {})
        self.log_path = log_path
        self.clock, self.sleep, self.wall = clock, sleep, wall
        self.requests: deque[float] = deque()
        self.tokens: dict[str, deque[tuple[float, int]]] = {}
        self.waited_seconds = 0.0
        self.days: dict[str, dict[str, int]] = {}
        if path.is_file():
            stored = json.loads(path.read_text(encoding="utf-8"))
            for day, value in (stored.get("days") or {}).items():
                # older files kept one number per day: all of it counted as successful calls
                self.days[day] = value if isinstance(value, dict) else {"ok": int(value)}
            self.requests_by_day = stored.get("requests") or {}

    # ---- the rolling 24 h log -------------------------------------------------------------------

    def _log(self) -> list[dict]:
        if self.log_path is None or not self.log_path.is_file():
            return []
        return [json.loads(x) for x in self.log_path.read_text(encoding="utf-8").splitlines()
                if x.strip()]

    def _window(self, model: str) -> list[tuple[float, int]]:
        cut = self.wall() - WINDOW_SECONDS
        return sorted((e["t"], e["in"] + e["out"]) for e in self._log()
                      if e["model"] == model and e["t"] > cut)

    def used_24h(self, model: str) -> int:
        return sum(n for _, n in self._window(model))

    def budget_for(self, model: str) -> int | None:
        return self.token_budgets.get(model)

    def fits(self, model: str, tokens: int) -> bool:
        limit = self.budget_for(model)
        return limit is None or self.used_24h(model) + tokens <= limit

    def resume_at(self, model: str, tokens: int) -> float:
        """When ``tokens`` more will fit, as the oldest calls leave the 24 h window."""
        limit = self.budget_for(model)
        if limit is None:
            return self.wall()
        if tokens > limit:
            return float("inf")
        used = self.used_24h(model)
        if used + tokens <= limit:
            return self.wall()
        for at, n in self._window(model):  # oldest first
            used -= n
            if used + tokens <= limit:
                return at + WINDOW_SECONDS
        return float("inf")  # unreachable: an empty window always fits

    def log(self, model: str, role: str, tokens_in: int, tokens_out: int, outcome: str,
            at: float | None = None, note: str | None = None) -> None:
        if self.log_path is None:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"t": round(self.wall() if at is None else at, 1), "model": model, "role": role,
                 "in": int(tokens_in), "out": int(tokens_out), "outcome": outcome}
        if note:
            entry["note"] = note
        with self.log_path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(entry) + "\n")

    # ---- per minute and per day -----------------------------------------------------------------

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"per_day": self.per_day, "per_minute": self.per_minute,
                                         "tokens_per_minute": self.tokens_per_minute,
                                         "days": self.days,
                                         "requests": self.requests_by_day}, indent=1),
                             encoding="utf-8")

    def today(self) -> dict[str, int]:
        return self.days.setdefault(quota_day(), {"ok": 0, "rate_limited": 0, "failed": 0})

    def ok_today(self) -> int:
        return self.today().get("ok", 0)

    def _wait(self, seconds: float) -> None:
        if seconds > 0:
            self.waited_seconds += seconds
            self.sleep(seconds)

    def requests_today(self, model: str) -> int:
        return self.requests_by_day.get(quota_day(), {}).get(model, 0)

    def before_call(self, model: str, estimated_tokens: int) -> None:
        cap = self.request_caps.get(model)
        if cap is not None and self.requests_today(model) >= cap:
            raise DailyCapReached(f"Daily request cap for {model} reached: "
                                  f"{self.requests_today(model)}/{cap} on {quota_day()}. Resume "
                                  f"after {when(next_quota_day_start())} with --resume.")
        if self.per_day is not None and self.ok_today() >= self.per_day:
            raise DailyCapReached(f"Daily cap reached: {self.ok_today()}/{self.per_day} "
                                  f"successful calls on {quota_day()}. Re-run with --resume.")
        window = self.tokens.setdefault(model, deque())
        while True:
            now = self.clock()
            while self.requests and now - self.requests[0] >= 60:
                self.requests.popleft()
            while window and now - window[0][0] >= 60:
                window.popleft()
            used = sum(n for _, n in window)
            if len(self.requests) >= self.per_minute:
                self._wait(60 - (now - self.requests[0]) + 0.2)
                continue
            limit = self.model_tokens_per_minute.get(model, self.tokens_per_minute)
            if window and used + estimated_tokens > limit:
                self._wait(60 - (now - window[0][0]) + 0.2)
                continue
            break
        now = self.clock()
        self.requests.append(now)
        window.append((now, estimated_tokens))

    def after_call(self, model: str, outcome: str, tokens: int | None = None, *,
                   role: str = "call", tokens_in: int = 0, tokens_out: int = 0) -> None:
        """``outcome``: ok | rate_limited | failed; ``tokens`` replaces the minute estimate;
        ``tokens_in`` / ``tokens_out`` go to the 24 h log."""
        window = self.tokens.setdefault(model, deque())
        if tokens is not None and window:
            at, _ = window.pop()
            window.append((at, tokens))
        day = self.today()
        day[outcome] = day.get(outcome, 0) + 1
        sent = self.requests_by_day.setdefault(quota_day(), {})
        sent[model] = sent.get(model, 0) + 1
        self._save()
        self.log(model, role, tokens_in, tokens_out, outcome)
