"""HPC Topic 2 P9 O1: the first chain call in a fresh process, with and without the startup
warm-up (``app.ai.chains.base.warm_up``, what ``AI_CLIENT_CACHE=1`` starts at app startup).

    backend/.venv/bin/python hpc/t2/cold_start.py            # without warm-up
    backend/.venv/bin/python hpc/t2/cold_start.py --warm-up  # warm-up first, then the call
Prints JSON: warm_up_s (in the background at startup, before any request), first_call_s.
"""

from __future__ import annotations

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scenarios  # noqa: E402  (sets paths, Rule A DATABASE_URL)

from app.ai.chains import base  # noqa: E402
from app.ai.chains.explain_match import explain_match  # noqa: E402
from app.core.config import settings  # noqa: E402

warm = "--warm-up" in sys.argv
os.environ.update(MOCK_LLM_TTFT_MS="300", MOCK_LLM_TOKEN_MS="25")
scenarios.configure(scenarios.start_mock())
settings.ai_client_cache = warm
settings.ai_chain_max_retries = 0
warm_up_s = None
if warm:
    t = time.perf_counter()
    base.warm_up()
    warm_up_s = round(time.perf_counter() - t, 3)
t = time.perf_counter()
run = explain_match(scenarios.EVIDENCE)
print(json.dumps({"warm_up": warm, "warm_up_s": warm_up_s,
                  "first_call_s": round(time.perf_counter() - t, 3), "ok": run.ok}))
