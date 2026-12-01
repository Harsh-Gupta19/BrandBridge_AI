# Profiling guide (HPC Topic 2 · P7)

**Work outside-in.** First the step timer (P1–P4, `report.py`) says *which* step is slow. Then a
profiler says *why*: which functions inside that step take the time, or the memory. Start with
the cheapest tool that answers the question.

| Question | Tool | Command |
|---|---|---|
| Which step is slow, per request? | step timer | `HPC_STEP_PROFILING=1`, then `report.py` |
| Which functions inside one slow call? | **pyinstrument** | `hpc/t2/profile.sh pyinstrument` |
| What are *all* threads doing under load? | **py-spy** | `sudo hpc/t2/profile.sh pyspy` (macOS needs sudo) |
| Where does memory go, does it grow? | **memray** | `hpc/t2/profile.sh memray` |
| How many times is X called? | cProfile | `python -m cProfile -o out.prof script.py` + `snakeviz out.prof` |

Install the tools once (developer-only, not app requirements):
`backend/.venv/bin/pip install -r hpc/t2/requirements-profiling.txt`.
Everything runs on 127.0.0.1 against the mock LLM (no Gemini, no Supabase). Outputs go to
`hpc/t2/profiles/` (git-ignored except the `.txt` summaries).

---

## Sampling in one paragraph

A *sampling* profiler stops the program many times per second (pyinstrument: every 1 ms here;
py-spy: 200 times a second) and writes down the current call stack. A function that appears in
30 % of the samples was running, or waiting, for about 30 % of the time. It is cheap, because the
code itself is not changed, and statistical: very short functions may never be seen. That is
fine, since we are hunting for the big costs.

---

## pyinstrument: one request, as a call tree

`profile.sh pyinstrument` profiles five things in one fresh process:

1. the first explain call (cold);
2. a second explain call (warm);
3. the first RAG answer;
4. a second RAG answer;
5. one LangGraph start with 5 candidates.

Each gets `profiles/pyinstrument_<name>.html` (interactive) and `.txt` (the same tree as text).

**How to read the tree:**

```
4.975 run_chain  app/ai/chains/base.py:83          ← seconds spent in this call, incl. children
├─ 3.107 chain_fallback_model …                    ← 62 % of the time is here
│  ├─ 2.266 <module>  langchain/chat_models/…      ← importing a library
│  └─ 0.840 init_chat_model …
└─ 1.868 _once …
   └─ … 1.854 lock.acquire  <built-in>             ← waiting (another thread / the network)
```

- The number is **wall time** in seconds: the function and everything it called. Follow the
  biggest number down the tree to find the cost.
- `[67 frames hidden] langchain, …` folds library internals. Open the HTML and click to expand.
- **`lock.acquire`, `Condition.wait`, `Future.result`, `select`, `recv`** mean *waiting*, not
  computing. Compare the header's `Duration` with `CPU time`: 9.130 s vs 0.142 s means 98 %
  waiting.
- **Limit: pyinstrument only profiles the thread it was started in.** RAG runs its model call on
  the `rag-llm` pool thread, so the main thread just shows `Future.result → lock.acquire`. To see
  inside every thread, use py-spy with `--threads`.

## py-spy: the whole process under load, all threads

`sudo hpc/t2/profile.sh pyspy` records the in-process load (RAG + LangGraph against the mock) for
`DURATION` seconds (default 60). `sudo PID=… BENCH_URL=… hpc/t2/profile.sh pyspy api` attaches to
a running uvicorn while `bench.py` sends requests at concurrency 8. Outputs:

- `pyspy_*.svg`: a **flame graph**. Each box is a function. Its **width** is the share of samples
  it was on the stack; boxes stacked above it are what it called. The x-axis is *not* time; boxes
  are sorted by name. Look for wide plateaus. Open it in a browser and click a box to zoom.
- `pyspy_*.speedscope.json`: drop it on <https://www.speedscope.app>, which runs in your browser
  (nothing is uploaded). The **Time Order** view shows each thread on a timeline, and is the best
  view for "40 threads waiting on the network" or "the event loop is blocked".

Flags used:

- `--threads` keeps a separate stack per thread (the AnyIO pool, `rag-llm`, LangGraph);
- `--idle` keeps samples of threads that are waiting. Without it you only see CPU work, and for
  LLM code *waiting is the story*;
- `--rate 200` takes 200 samples per second;
- `--nonblocking` samples without pausing the program, so the timings stay realistic.

**macOS:** py-spy reads another process's memory, which macOS only allows to root. Run it with
`sudo` yourself. On Linux or Kaggle it usually works without sudo.

## memray: memory

`profile.sh memray` runs 50 explain-chain calls under memray and writes:

- `memray_explain50_flamegraph.html`: like the py-spy flame graph, but **width = memory still
  allocated at the peak**. Use it to find who holds memory.
- `memray_explain50_stats.txt`: the total allocated, the peak, the biggest allocators and the
  allocation sizes.
- `memray_explain50_summary.txt`: the functions that allocated the most, as a table. (Not
  `memray tree`: that is an interactive viewer that waits for the keyboard.)

What to look for:

- **The peak vs the total allocated.** Gigabytes allocated but a small peak = lots of short-lived
  temporary objects (CPU churn, not a leak).
- **Growth over the 50 calls.** If the memory still held grows with each call, something is kept
  per call (a cache with no limit, clients that are never closed). That is the question for O1:
  does rebuilding the chat client every call leave memory behind?
- memray is slow (it records every allocation), so keep these runs short.

## cProfile (exact call counts)

Sampling can miss very short functions. When you need *exact* counts ("how many times is the
client built per LangGraph start?"):

```bash
backend/.venv/bin/python -m cProfile -o /tmp/graph.prof hpc/t2/profile_targets.py explain50
backend/.venv/bin/python -c "import pstats; pstats.Stats('/tmp/graph.prof').sort_stats('cumulative').print_stats(25)"
```

`ncalls` is the exact number of calls. cProfile slows Python down a lot, so use it for counts,
not for timings.

---

## What P7 found (28 Nov, mock LLM at 300 ms TTFT + 25 ms/token)

See `LEARNING_REPORT.md` → Step P7 for the explanation. In short:

| Slow thing (from the step timer) | Why (from the profiler) |
|---|---|
| First chain call: `client_init` 2.5–3.1 s | `import langchain.chat_models` **2.27 s** + the first `init_chat_model` 0.84 s (it imports `langchain_openai` / `openai`). Paid while building the **fallback** client, which `run_chain` builds first. Warm calls: under 1 ms. |
| First RAG answer: `rag.log_write` about 22 ms of CPU | SQLAlchemy **configuring its mappers** on the first `AIExecutionLog(...)`: 48 ms, plus 0.29 s importing the models module. Not seen on warm calls. |
| LangGraph start 9.1 s | **CPU 0.14 s (1.6 %)**; 9.03 s is `lock.acquire`, waiting for 5 LLM replies in a row. No slow Python function: the fix is overlap (O2), not faster code. |
| How many clients does one LangGraph start build? (cProfile, exact) | `init_chat_model` **10 calls** (5 primary + 5 fallback) for 5 candidates, **3.0 ms in total** once warm, so O1 saves about 3 ms per start. `build_graph` 13.6 ms per request (LangGraph `compile` 9.0 ms). |
| Memory over 50 explain calls (memray + tracemalloc) | 1.83 GB allocated in total, almost all **imports at start-up** (`typing`, bytecode, the `transformers` import structure 158 MB). The most allocations (333 k) come from `ssl.create_default_context`, but **0 per warm call**: only the cached HTTP clients made at start-up create them. Memory held after warm calls grows **about 2.2 KB per call** (pydantic schema and LangChain runnable caches, rebuilt with the client every call). Small, not a leak to chase now. |
| Is a new TCP/TLS connection opened per chain call? | **No.** `langchain_openai` keeps an `lru_cache`d `httpx` client per (base URL, timeout), so rebuilt `ChatOpenAI` objects share one connection pool. |
| All threads under load: is anything busy? (py-spy, 60 s, `--idle --threads`) | **No.** 488 thread-seconds sampled, only 5.1 s real work (3.7 s start-up imports, about 1.5 s request code). The rest is waiting: idle pool threads 56 %, futures 16 %, socket reads 13 %, the mock's event loop 14 %. No hot function, no GIL contention. |
| Why so many `ThreadPoolExecutor-N` threads? | `with_structured_output(include_raw=True)` is a LangChain `RunnableParallel`, which makes a **new thread pool per call** and runs the HTTP request on it: each LLM call holds 2 threads (caller + worker). Cheap, but it doubles the thread count for O2's parallel calls. |
