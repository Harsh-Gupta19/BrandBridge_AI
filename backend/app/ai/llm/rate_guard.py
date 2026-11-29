"""Per-model cooldowns and a tokens-per-minute window for the chains' providers (Task C).

Groq's free tier allows ~8k tokens/min and 30 requests/min per model. Instead of waiting on a
rate-limited model, the chains move to the next provider; this guard remembers, in this process:

- a cooldown after a 429: the model is skipped until its Retry-After (else
  AI_PROVIDER_COOLDOWN_SECONDS) has passed;
- the tokens sent to each guarded model over the last 60 s (an estimate before the call, the
  reported usage after), so a call that would pass AI_GROQ_TOKENS_PER_MINUTE skips that model.

In memory and per process: several API workers each keep their own window (the cap is a guard,
not an exact quota). Never holds prompts or keys, only model keys and numbers.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable, Iterable

WINDOW_SECONDS = 60.0
MAX_COOLDOWN_SECONDS = 600.0
CHARS_PER_TOKEN = 4


def estimate_tokens(messages: Iterable, max_output_tokens: int) -> int:
    """Rough prompt size (characters / 4) plus the output budget."""
    chars = sum(len(str(getattr(m, "content", m) or "")) for m in messages)
    return chars // CHARS_PER_TOKEN + max(0, int(max_output_tokens))


class RateGuard:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._cool_until: dict[str, float] = {}
        self._spent: dict[str, deque[tuple[float, int]]] = {}

    def cooling(self, key: str) -> bool:
        with self._lock:
            return self._cool_until.get(key, 0.0) > self._clock()

    def cool(self, key: str, seconds: float) -> None:
        seconds = min(max(0.0, float(seconds)), MAX_COOLDOWN_SECONDS)
        with self._lock:
            until = self._clock() + seconds
            self._cool_until[key] = max(self._cool_until.get(key, 0.0), until)

    def _window(self, key: str) -> deque[tuple[float, int]]:
        window = self._spent.setdefault(key, deque())
        cutoff = self._clock() - WINDOW_SECONDS
        while window and window[0][0] <= cutoff:
            window.popleft()
        return window

    def used(self, key: str) -> int:
        with self._lock:
            return sum(n for _, n in self._window(key))

    def reserve(self, key: str, tokens: int, limit: int) -> bool:
        """Record ``tokens`` for ``key`` if the last minute stays within ``limit`` (0 = no cap)
        and return True; otherwise record nothing and return False."""
        with self._lock:
            window = self._window(key)
            if limit and sum(n for _, n in window) + tokens > limit:
                return False
            window.append((self._clock(), max(0, int(tokens))))
            return True

    def settle(self, key: str, estimated: int, actual: int) -> None:
        """Replace the last estimate with the reported usage (when the provider reported it)."""
        if actual <= 0:
            return
        with self._lock:
            window = self._window(key)
            for i in range(len(window) - 1, -1, -1):
                if window[i][1] == estimated:
                    window[i] = (window[i][0], int(actual))
                    break

    def reset(self) -> None:
        with self._lock:
            self._cool_until.clear()
            self._spent.clear()


GUARD = RateGuard()
