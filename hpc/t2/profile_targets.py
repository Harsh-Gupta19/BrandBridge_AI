"""In-process targets for the sampling profilers (HPC Topic 2, P7). Used by ``profile.sh``.

    python hpc/t2/profile_targets.py pyinstrument   # HTML + text call trees in hpc/t2/profiles/
    python hpc/t2/profile_targets.py explain50      # 50 explain-chain calls (run under memray)
    python hpc/t2/profile_targets.py load           # a steady mix for py-spy (rag + graph)

The step timer (P1–P4) says *which* step is slow; these profilers say *why*: which functions
inside the step take the time. All runs use the mock LLM on 127.0.0.1 (``scenarios.py``), the
app's real code and no database.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scenarios  # noqa: E402  (sets the import paths and Rule A's DATABASE_URL)

OUT = scenarios.ROOT / "hpc" / "t2" / "profiles"


def setup() -> None:
    import os

    os.environ.update(MOCK_LLM_TTFT_MS="300", MOCK_LLM_TOKEN_MS="25")
    scenarios.configure(scenarios.start_mock())
    scenarios.settings.ai_chain_max_retries = 0


def pyinstrument_run() -> None:
    from pyinstrument import Profiler

    OUT.mkdir(parents=True, exist_ok=True)
    setup()

    def profile(name: str, fn, note: str) -> None:
        profiler = Profiler(interval=0.001, async_mode="enabled")
        started = time.perf_counter()
        profiler.start()
        fn()
        profiler.stop()
        took = time.perf_counter() - started
        (OUT / f"pyinstrument_{name}.html").write_text(profiler.output_html(), encoding="utf-8")
        text = profiler.output_text(unicode=True, color=False, show_all=False)
        (OUT / f"pyinstrument_{name}.txt").write_text(text, encoding="utf-8")
        print(f"{name:14} {took * 1000:8.0f} ms  {note}")

    # 1. the very first explain call in a fresh process: library imports and client set-up
    profile("explain_cold", lambda: scenarios.explain_match(scenarios.EVIDENCE),
            "first call after start (P3: 2.5 s client_init)")
    # 2. the same call warm
    profile("explain_warm", lambda: scenarios.explain_match(scenarios.EVIDENCE),
            "second call")
    # 3. the first RAG answer (P2: rag.log_write 21.6 ms of CPU), then a warm one
    profile("rag_first", lambda: scenarios.rag(1), "first RAG answer")
    profile("rag_warm", lambda: scenarios.rag(1), "second RAG answer")
    # 4. one LangGraph start with 5 candidates (P4: 9.3 s, serial explains)
    profile("graph_start", lambda: scenarios.graph_start(1, 5), "5 candidates")
    print(f"HTML and text call trees in {OUT}")


def explain50() -> None:
    setup()
    for i in range(50):
        run = scenarios.explain_match(scenarios.EVIDENCE)
        if not run.ok:
            raise SystemExit(f"call {i} failed: {run.failure}")
    print("50 explain calls done")


def load(seconds: float = 60) -> None:
    setup()
    deadline = time.time() + seconds
    while time.time() < deadline:
        scenarios.rag(1)
        scenarios.graph_start(1, 5)


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "pyinstrument"
    {"pyinstrument": pyinstrument_run, "explain50": explain50,
     "load": lambda: load(float(sys.argv[2]) if len(sys.argv) > 2 else 60)}[command]()
