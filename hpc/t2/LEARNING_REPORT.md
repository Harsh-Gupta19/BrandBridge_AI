# Topic 2 · LLM Serving & Profiling — Learning Report

A running diary of the HPC Topic 2 work: what we built, why, what made things faster, and where
the time still goes. Written in simple language, updated after every step (P0 → P9).

- **Branch:** `feature/hpc-topic2-profiling` (in the normal `BrandBridge_AI` folder)
- **Plan:** `HPC/V3/Topic2_v4_LLM_Serving_Profiling.pdf` and `Topic2_v4_ClaudeCode_Prompts.md`
- **Started:** 27 Nov 2026

---

## Progress

| Step | What | Status |
|---|---|---|
| P0 | Map every LLM call path (read only) | ✅ done 27 Nov → [call_map.md](call_map.md) |
| P1 | Step timer (our own profiler) | ✅ done 27 Nov → `backend/app/observability/steps.py` |
| P2 | Instrument the RAG path | ✅ done 27 Nov → RAG steps + `observability/llm.py`, `db.py` |
| P3 | Instrument chains / `run_chain` | ✅ done 28 Nov → chain steps + totals + `trace_id` in logs |
| P4 | Instrument LangGraph | ✅ done 28 Nov → `graph.<node>` + explain / draft items |
| P5 | Mock LLM with realistic timing | ✅ done 27 Nov → `hpc/t2/mock_llm/` |
| P6 | Load test client + waterfall report | ✅ tools + mock baseline 28 Nov → `bench.py`, `report.py`, `scenarios.py`, `plots/` · ⏳ real API + local Postgres run |
| P7 | Sampling profilers (py-spy, pyinstrument, memray) | ✅ done 28 Nov → `profile.sh`, `PROFILING.md`; py-spy run (sudo) done too: 1.5 s of request work in 60 s, the rest waiting |
| P8 | Own inference with vLLM on Kaggle T4 | ✅ done 1 Dec (runs 3 + 4): A1, A2 RAG + chain, A3, A5, A7 measured (3B: 19 → 102 tok/s, USL peak ≈ 30; A7 guided 29/30 vs free 30/30); A4 prefix caching not possible on the T4 (crash) · TP2 not run |
| P9 | Optimisations O1–O7, each measured | ✅ done 1 Dec: O1, O2, O3, O7 (LangGraph 9.3 → 1.9 s); O6 (RAG search at 20 ms RTT 184 → 110 ms); O4 (−315 ms per fresh process); O5 (runaway reply p95 41.9 → 23.5 s) |

---

## Part 1 · The basic ideas (read this once)

**The big question of Topic 2:** when a user clicks "Why this match?" or asks the knowledge
assistant, the answer takes several seconds. *Where do those seconds go, and which ones can we cut?*

### 1.1 What happens in one LLM request

Think of ordering food in a restaurant:

| Restaurant | LLM request | Our name |
|---|---|---|
| Waiter takes your order and checks your table | login, permissions, rate limit | `auth`, `scope` |
| Waiter fetches the menu details from the back | database reads, search | `build_facts`, `sql_vector` |
| Writing the order slip | building the prompt | `render_prompt` |
| Hiring a new waiter for every order (!) | building a new chat client every call | `client_init` |
| Walking to the kitchen, waiting in the queue | network + provider queue | part of TTFT |
| Chef reads the whole order | **prefill**: the model reads all input tokens at once | part of TTFT |
| Chef cooks dish by dish | **decode**: the model writes one token at a time | `decode_ms` |
| Wrong dish, send it back | invalid JSON, so a retry | `attempt[2]` |
| Checking the bill | validation, grounding check | `parse_validate` |
| Writing it in the register | logging to `ai_execution_logs` | `log_write` |

### 1.2 Words you will see everywhere

- **Latency**: how long one request takes, start to finish (also called E2E, "end to end").
- **p50 / p95 / p99**: sort 100 requests by time. p50 is the middle one (a typical user). p95 is
  the 95th: only 5 in 100 users wait longer. We care about **p95** because slow outliers are what
  users remember.
- **Token**: a piece of a word (~¾ of an English word). Models read and write tokens.
- **TTFT** (Time To First Token): how long until the *first* word of the answer arrives.
  TTFT ≈ network + queue + prefill.
- **Prefill**: the model reads the whole prompt in one parallel pass. It is fast and grows with
  input length.
- **Decode**: the model writes the answer *one token at a time*. It is slow and grows with
  output length. **Rule of thumb: a shorter answer saves more time than a shorter prompt.**
- **TPOT** (Time Per Output Token): decode time ÷ output tokens, e.g. 30 ms/token. Writing 160
  tokens then takes 4.8 s.
- **Throughput**: how many requests (or tokens) per second the system handles in total, when
  many users ask at once.
- **Wall time vs CPU time**:
  - *Wall time* is the clock on the wall: what the user waits.
  - *CPU time* is how long our processor was actually busy.
  - If wall ≫ CPU, we were **waiting** (for the network, the DB or a GPU somewhere else). Making
    our Python faster won't help; we need to wait less, or wait for several things at once.
  - If wall ≈ CPU, we are **computing** (e.g. the E5 encoder). Faster code or more threads helps.
- **Round trip**: one question to the database and its answer. Each one costs network time, even
  when the query itself is tiny. Ten small round trips can be slower than one bigger query.
- **Cache**: remembering an answer so we don't compute it again.
- **Profiler**: a tool that measures where time goes. Our *step timer* tells us **which** step is
  slow; tools like py-spy tell us **why** (which function inside it).

### 1.3 What we can and cannot speed up

Groq and Gemini run the model on *their* GPUs, so we **cannot** change their batching, kernels or
model speed. We **can** cut everything *around* the model:

- the client setup
- the retries
- serial calls (one after another)
- the prompt length and the answer length
- the database work

To tune the model itself (batching, KV cache, quantization, prefix caching), we run our own open
model with **vLLM on a Kaggle T4 GPU** (step P8).

---

## Part 2 · The journey

### Step 0 · Setting up the branch (27 Nov)

- **What:** new branch `feature/hpc-topic2-profiling`, made from the latest `main` (`399aefb`).
- **First a separate folder, then back to one:** your `main` folder had your own
  `.env.example` edits, one of them in a conflict after a stash was re-applied. So at first we
  used a *git worktree*: a second folder that shares the same repository but has another branch
  checked out. It is not a clone. Once the conflict was resolved, we moved back to the single
  `BrandBridge_AI` folder and removed the worktree.
- **Lesson:** git won't switch branches while a file is still in a conflict. After fixing the
  file you must `git add` it, because that is how git marks the conflict as resolved.
  Uncommitted edits follow you onto the new branch, so we keep the env edits out of HPC commits.
- **Good news:** the LangGraph flow (PR #59) is already merged into `main`, so we can instrument
  it on this same branch. The PDF expected a separate branch for that.

### Step P0 · Mapping every LLM call path (27 Nov)

**What we did:** we read the code (no changes) and wrote down every step of our three LLM
paths, in order, with file and function names. The full map with diagrams is in
[call_map.md](call_map.md).

**Why first:** you can't time what you haven't named. These step names become the labels of our
profiler in P1.

**The three paths, in one line each:**

1. **RAG answer** (`POST /knowledge/ask`): check user → encode the question with E5 → search the
   documents twice (vector + keyword) → merge the two result lists (RRF) → check the cache → ask
   the LLM → check the answer is grounded → log.
2. **LangChain chains** (explain, proposal, agreement, brief parser): load facts from the DB →
   build the prompt → build the chat client → call the LLM (with retries and a fallback to Groq)
   → validate → use a template if everything fails → log.
3. **LangGraph campaign match**: 11 small steps (nodes). The slow one is
   `generate_explanation`, which runs path 2 **five times, one after another**.

**What we learned by just reading (before measuring anything):**

| # | Finding | Simple explanation | Planned fix |
|---|---|---|---|
| 1 | Chains build a **new chat client on every call**, and also build the Groq fallback client even when it's never used | Hiring a new waiter for every order. RAG already reuses one client; the chains don't. | O1 client cache |
| 2 | LangGraph explains 5 creators **one after another** | Five people queue at one counter while four other counters are empty. The LLM call is mostly *waiting*, so the five calls can run together. | O2 parallel explain |
| 3 | No **total time limit** for a chain: 8 s per call × SDK retries × 2 methods × 2 providers | In the worst case a user could wait over a minute and a half for something that ends with the template anyway. | O3 one total budget |
| 4 | When the provider rejects `json_schema`, the call is **repeated** with `function_calling` | A full wasted round trip the first time after every restart. | O4 guided JSON |
| 5 | **No streaming** anywhere | We only know the total LLM time. We can't tell "waiting for the first word" (TTFT) from "writing" (decode), so P2/P3 add streaming under the profiler. | measurement |
| 6 | RAG makes about **10–13 DB round trips** per answer, and reads the same chunks twice | Several small trips to the back room where one would do. | O6 fused SQL |
| 7 | Inside LangGraph, each explain **reloads data the graph already loaded**, and commits each time | Repeated work × 5. | later |
| 8 | LangGraph logs every node with `latency_ms = 0` | Today we can't see per-node time at all. | P4 |

**Existing good things we found** (useful to know, don't break them):

- RAG already caches its chat client and warms it up at server start (`warm_up`), so the first
  user doesn't pay for loading.
- RAG already records rough stage timings (`stages_ms`) in the logs.
- RAG has a hard 5-second deadline and falls back to a quoted (extractive) answer, so it never hangs.

**The gap so far:** this is only *reading*. We don't have numbers yet. P1 builds the step timer
that will give real milliseconds for each row above.

### Step P1 · Building our own step timer (27 Nov)

**What we built:** a small profiler in `backend/app/observability/steps.py`, its web
middleware in `asgi.py`, and 14 tests in `tests/unit/test_step_profiler.py`.

**How you use it:** wrap any piece of code in a named step.

```python
with step("rag.encode_question", model="e5") as s:
    vector = encoder.query(question)
    s.set(dims=384)            # extra facts about the step (never prompt text)
```

**Switching it on:** `HPC_STEP_PROFILING=1`. When it is on:

- every web request gets one **trace** (all its steps, as a tree);
- the trace is saved as one line of JSON in `hpc/t2/traces/steps-YYYYMMDD.jsonl` (git-ignored);
- the response carries an `X-Step-Trace-Id` header, so the load tester (P6) can match its own
  timings to the server's steps.

**What it records for each step:**

| Field | Measured with | Meaning |
|---|---|---|
| `wall_ms` | `time.perf_counter_ns()` | the real time that passed: what the user waits for |
| `cpu_ms` | `time.thread_time_ns()` | how long *this thread* actually used the CPU |
| `start_ms` | offset from the request start | lets us draw a waterfall later |
| `rss_delta_kb` | psutil, or `resource` as a fallback | memory added by the step |
| `parent`, `depth` | the step it runs inside | turns the list into a tree |
| `attrs` | whatever we `set()` | provider, model, tokens, outcome, error type… |

**Our first real output** (a demo with a fake DB, CPU work and two fake LLM attempts):

```
step                       start  wall_ms  cpu_ms  attrs
chain.build_facts            0.0     45.0     0.0  {}                      ← waiting (DB)
chain.render_prompt         45.1      7.8     7.8  {}                      ← computing
chain.attempt[1]            53.0    300.4     0.1  {outcome: invalid_output}  ← waiting, then wasted
chain.attempt[2]           353.5    501.4     0.1  {outcome: ok}
total_wall_ms 855 | totals {db_round_trips: 4}
```

How to read it: `render_prompt` has wall = cpu, so our code was busy. Every other step has
cpu ≈ 0, so it was only **waiting**. Here, 35 % of the request is the wasted first attempt.
This is exactly the "where do the seconds go" picture from the PDF.

**The small tricks that make it cheap (worth remembering):**

1. **The off switch costs almost nothing.** When profiling is off, `step()` returns one shared
   "do-nothing" object instead of creating anything. Measured: **115 nanoseconds** per step
   (the target was under 2,000). So the instrumented code can stay in production.
2. **It stays small when on, too.** About **4 microseconds** per step. An LLM call is about
   1 second, roughly 250,000 times longer, so the timer doesn't change what it measures.
3. **`contextvars` instead of passing a "trace" argument everywhere.** A context variable is
   like a sticky note attached to the current request. Any function can read "which request am
   I in?" without changing its signature.
4. **Threads.** FastAPI runs our `def` routes on worker threads and copies the sticky note
   across for us. A `ThreadPoolExecutor` does **not**, so we wrap the function:
   `pool.submit(in_context(fn), arg)`.
   - *Lesson from a failing test:* `in_context` must be called in the thread that **sends** the
     work, because it copies the note of the thread it runs in. Called inside the worker, it
     copied an empty note, and the worker's steps went missing.
5. **The trace is named after the route template.** We use `GET /creators/{id}`, not
   `GET /creators/7f3c…`, so all requests to one endpoint are grouped together in the report.
6. **Profiling can never break a request.** If writing the file fails, we log a warning and
   carry on (there's a test for this).

**Why `cpu_ms` uses the thread's time, not the process's:** the server runs many requests
at once. Process CPU time would mix in the other users' work. Thread time counts only the thread
running this step. The process-wide figure is still saved per trace, as `process_cpu_ms`.

**Gaps / limits we know about:**

- Without `psutil` installed, memory is the growth of the **peak** memory, not the current
  memory. So it shows 0 when a step reuses memory that was already allocated. Install
  `psutil` if we need exact numbers (P7 uses memray for memory anyway).
- Nothing is instrumented yet. P2–P4 put the steps into the real RAG, chain and LangGraph code.

**Test status:** 14/14 profiler tests pass, and all other unit tests pass except 17 that were
already failing on `main` before this work. They are not related to Topic 2:

- 5 in `test_content_analysis_runs.py`: it uses a Postgres-only lock on SQLite;
- 12 in `test_fetch_models.py`: it calls an old `fetch()` signature.

### Step 1b · Pulling the Azure work from `main` (27 Nov)

- **What:** `main` got PR #60 (Azure deploy script `scripts/deploy_api.ps1`, `.gitattributes`
  for line endings, worker and CI test fixes). We brought it into our branch.
- **How:** `git fetch`, then `git merge --ff-only origin/main`. Our branch had no commits of its
  own yet, so git just moved it forward to the new `main` (a *fast-forward*). There were **no
  conflicts**.
- **Check first, merge second:** before merging we listed the files `main` changed and compared
  them with our uncommitted files. There was no overlap, so the merge could not touch our work.
- **Effect on tests:** the 17 old failures are fixed by `main`. One new test,
  `test_worker_job.py::test_a_failed_download_…`, fails on macOS. It fails on a clean copy of
  `main` too, so it is not ours (it runs a bash script and probably passes on Linux CI).
  Result: 1,549 passed, 1 failed (not ours).

### Step P5 · A fake LLM that behaves like a real one (27 Nov)

**What we built:** `hpc/t2/mock_llm/server.py`, a small web server that speaks the same
language (API) as OpenAI, Groq and vLLM, plus a README and 18 tests in `hpc/t2/tests/`.

**Why we need it:**

- We must not send new real data to Gemini, and every test run would spend quota.
- Real providers are noisy (the network, other users), so before/after comparisons would be
  unfair. The mock gives the **same timing every time**, so the only thing that changes between
  runs is *our* code.
- We can **cause failures on purpose** (timeouts, 429 rate limits, broken JSON) and watch what
  our retry and fallback code does.

**How it imitates a real model:**

```
time to first token (TTFT) = queue + 300 ms + (prompt tokens × prefill cost)
decode time                 = output tokens × 25 ms   ← one token at a time
```

It streams the answer in small pieces (one "token" = 4 characters), exactly like a real
streaming API, and reports usage like OpenAI. It also reports the Groq-style
`queue_time / prompt_time / completion_time` fields that P2 will copy.

**The clever part: its answers pass our real checks.** If the mock returned random text, our
app would reject it (unknown citation, invented number) and use its fallback. We would then be
timing the wrong path. So the mock:

- reads the JSON schema the app asks for and builds a matching object;
- writes text only from **words in the prompt that contain no digits**, so it can never
  "invent a number";
- copies citation ids (`c1`, `c2`) from the prompt, so the RAG grounding check passes;
- echoes the clause lines for the agreement draft (same count, names kept).

The tests prove this with our **real** client code (`get_chat_model` → `extract_with_stats`) for
all five schemas.

**Demo: where the time goes as the answer gets longer** (TTFT 300 ms, 25 ms per token):

| Output tokens | TTFT | Decode | Total | Decode share |
|---:|---:|---:|---:|---:|
| 20 | 369 ms | 535 ms | 904 ms | 59 % |
| 60 | 320 ms | 1,586 ms | 1,905 ms | 83 % |
| 160 | 326 ms | 4,232 ms | 4,558 ms | **93 %** |

The first-token time stays flat while the decode time grows with every token. This is why the
PDF says *"shorter answers beat shorter prompts"*. Capping `max_tokens` and asking for a tighter
output format (O5) is the biggest lever we control.

(Small detail: 160 × 25 ms should be 4,000 ms, but we measured 4,232. Each tiny `sleep` takes a
little longer than asked, about 1.5 ms extra per token. Timers are never perfectly exact, which is
why we always compare runs made the same way.)

**Two real gaps found by the mock** (this is exactly what error injection is for):

| # | What happens when the model returns broken JSON | Why it is bad |
|---|---|---|
| G1 | **`json_schema` mode:** the OpenAI library rejects the JSON itself (`ValidationError`) before our code sees it. Our code calls it a generic `error`. | The cheap **repair retry never runs**, the tokens are recorded as 0, and `run_chain` sends the whole request again to the **fallback provider**: a full second LLM call. |
| G2 | **`function_calling` mode:** LangChain moves the broken call to `invalid_tool_calls`, so the reply looks empty, and our `_blocked()` check calls it a **content block**. | The repair retry is skipped again, and "blocked" is never retried on Groq, so the user gets the **template** although the model was fine. Our logs would also show false "blocked" counts. |

So the repair-retry code in `structured.py` **never runs for broken JSON**, in either mode.
We did not change the app now, because during measurement the code must behave as it does in
production. The tests pin down today's behaviour, and the fix goes into P9 (see the tracker
below). With guided JSON on our own vLLM (O4 / A7), broken JSON should not happen at all.

**How to run it yourself:**

```bash
backend/.venv/bin/python hpc/t2/mock_llm/server.py --port 8001      # 127.0.0.1 only
curl -s http://127.0.0.1:8001/health
```

### Step P2 · Timing every step of a RAG answer (27 Nov)

**What we did:** we put named steps into the real code of `POST /knowledge/ask`. Profiling is
still off by default, and with it off the app does exactly what it did before.

| Step | Where | What it tells us |
|---|---|---|
| `auth` | `api/deps.py:get_current_user` | token check + one user read (every route, not only RAG) |
| `rag.rate_limit`, `rag.scope` | `knowledge_api.py` | limits; "who may see what" (DB reads) |
| `rag.service_init` | `knowledge_api.py` | encoder + chat client set-up (cached after the first time) |
| `rag.answer` | `knowledge_api.py` | parent of everything below |
| `rag.route` | `knowledge_answer.py` | is this a document question? (rules, CPU) |
| `rag.retrieve` → `rag.encode_question`, `rag.sql_vector`, `rag.sql_keyword`, `rag.rrf`, `rag.load_chunks`, `rag.neighbours` | `retrieval.py` | E5 encoding (CPU) and each search query (DB) |
| `rag.cache_lookup` | `knowledge_answer.py` | `cache_hit` true/false |
| `rag.llm_gate` | `knowledge_answer.py` | did the concurrency or daily cap refuse the model call? |
| `rag.build_prompt` | `knowledge_answer.py` | `prompt_chars`, `tokens_in_est` (chars ÷ 4) |
| `rag.llm_call` → `llm.attempt[n]` | `knowledge_answer.py` → `structured.py` | one child per provider call: method, outcome, **TTFT, decode, TPOT**, tokens, provider timings |
| `rag.grounding_check` | `knowledge_answer.py` | number of violations |
| `rag.extractive` | `knowledge_answer.py` | only when the fallback quote is used (and why) |
| `rag.log_write` | `knowledge_answer.py` | the `ai_execution_logs` INSERT + COMMIT |
| `rag.public` | `knowledge_api.py` | builds citations (reads the chunks a second time) |

Plus two helpers, both active only while profiling:

- `observability/db.py` counts **every database round trip** (each SQL statement, COMMIT and
  ROLLBACK) and the time spent waiting for it. It records them per request and on the step that
  made them. It works by listening to SQLAlchemy's events, so no query had to change.
- `observability/llm.py` measures TTFT and decode with a LangChain **callback**: a small object
  LangChain calls on start, on every streamed chunk and at the end.

**Our first RAG waterfall** (fake retriever, mock LLM at 300 ms TTFT + 25 ms/token):

```
step                       start  wall_ms  cpu_ms  key attrs
rag.route                    0.0      0.1     0.1
rag.retrieve                 0.1      0.0     0.0  chunks 2   (fake retriever: no DB here)
rag.cache_lookup             0.1      0.0     0.0  cache_hit False
rag.build_prompt             0.2      0.0     0.0  prompt_chars 1412, tokens_in_est 353
rag.llm_call                 0.2   3625.6     0.1  ttft 354, decode 3263, tokens 353 → 121
  llm.attempt[1]             0.6   3625.0     4.3  streamed, tpot 27.2 ms
rag.grounding_check       3625.8      0.1     0.1  violations 0
rag.log_write             3626.0     21.6    21.6
total 3647.7 ms
```

How to read it:

- **The LLM call is 99 % of the request**, and **decode alone is 90 %**. The first token came
  after 354 ms. The other 3.3 s were spent writing 121 tokens at about 27 ms each.
- `rag.llm_call` has **cpu 0.1 ms over 3,626 ms of wall time**, so our thread was purely waiting.
  Faster Python here would change nothing. Shorter answers, or a faster model, would.
- `rag.log_write` is 21.6 ms of **pure CPU** even with no database. That is our own code working,
  probably SQLAlchemy preparing the log model the first time it is used. We will check this with
  the P7 profilers.
- With the real database, the retrieval steps will no longer be 0 ms. The `db_round_trips`
  counter will show how many trips each one makes (P0 guessed 10–13 per answer).

**Tricky things we hit, and what they teach:**

1. **Streaming only where it is safe.** TTFT can only be measured if the answer is streamed. We
   tested streaming against non-streaming on the mock, including broken JSON:
   - `json_schema` gave identical results;
   - `function_calling` with broken arguments gave a *different* result.

   So while profiling we stream **only `json_schema` calls** (and only on the OpenAI-compatible
   client). `function_calling` calls keep their old path and get total time only.
   `HPC_LLM_STREAMING=false` switches streaming off.
2. **"Do-nothing" calls still evaluate their arguments.** My first version had
   `s.set(mode=found.mode)`. With profiling off, `set()` does nothing, but Python still reads
   `found.mode` *before* calling it. The test fakes have no `mode`, so 27 tests crashed. The fix
   is that each step now has an `active` flag, and we build attributes only `if s.active:`.
   Lesson: **a no-op is only free if its inputs are free too.**
3. **Thread pools again.** The RAG model call runs on the `rag-llm` pool. We submit
   `in_context(extract_with_stats)` so the `llm.attempt` steps appear **under** `rag.llm_call`
   in the tree, even though they run on another thread (a test checks this).
4. **Route names with prefixes.** FastAPI only told us `/knowledge/ask`, without the `/api/v1`
   prefix. The middleware now rebuilds the full template (`POST /api/v1/knowledge/ask`), with
   tests for the edge cases.
5. **Test doubles.** The fake LLMs in the old tests accept `invoke(messages)` with no `config`.
   The profiler passes its timing callback only to real LangChain chat models.

**Proof that behaviour didn't change:**

- the whole unit suite passes with profiling off (1,559 tests);
- a test runs the same question with profiling **on and off** and gets an identical answer,
  both through the endpoint with a fake LLM and with a real `ChatOpenAI` against the mock.

**Gaps / not done yet:**

- Retrieval and DB numbers are still fake here. Real ones need a run against a **throwaway
  local Postgres** (Rule A), which comes with the load test in P6.
- Gemini's OpenAI-compatible endpoint has not been checked with streamed `json_schema`, and we
  won't make new Gemini calls. We will see Groq and vLLM in P6/P8.

### Step P3 · Timing the LangChain chains (28 Nov)

**What we did:** we added steps to the four chains (explain, proposal, agreement, brief parser),
their services, and `run_chain`, the shared code that tries Gemini, then Groq, then the template.
Profiling is still off by default, and the app behaves the same.

**The tree of one chain call:**

```
chain.explain_match_v1               ← the whole service call (one per chain)
├─ chain.build_facts                 ← DB: load the match / campaign
├─ chain.cache_lookup                ← explain only
├─ chain.guidelines                  ← proposal / agreement: RAG retrieval of guidance
├─ chain.render_prompt               ← build the messages
├─ chain.client_init  role=fallback  ← init_chat_model (Groq)
├─ chain.client_init  role=primary   ← init_chat_model (Gemini)
├─ chain.attempt[1]   model, method, kind=first,         outcome
├─ chain.attempt[2]   …              kind=method_switch | repair, or the fallback provider
├─ chain.parse_validate              ← "no invented numbers" / clause checks
├─ chain.fallback_template           ← only when the AI text is not used (and why)
└─ chain.log_write                   ← the ai_execution_logs row (+ commit)
```

- Every provider call is a `chain.attempt[n]`, numbered **across both providers**. Its `kind`
  says why it happened:
  - `first`: the first try;
  - `method_switch`: `json_schema` was rejected, so the call is repeated with
    `function_calling`;
  - `repair`: the reply was invalid, so the call is repeated with a "fix your JSON" message.
- **Per-request totals:**
  - `llm_calls`: every HTTP call to a model;
  - `attempts`: the repair-counted attempts, the same number the app already logs;
  - `providers_tried`: how many providers were tried;
  - `total_llm_ms` and `non_llm_ms` (= total − LLM time).
- **`trace_id` in `ai_execution_logs.details`** while profiling. Each log row can then be matched
  to its step trace. The log filter (`sanitize_details`) accepts only a 32-character hex id. With
  profiling off the value is `None` and is dropped, so the logs stay exactly as before (a test
  checks this).
- The mock LLM learned two things: `MOCK_LLM_REJECT_STATUS=422` (reject `json_schema` with a 422,
  like some servers do) and `MOCK_LLM_ERROR_MODELS=mock-primary` (fail only the primary, so the
  fallback works, just like "Gemini down, Groq up").

**The four paths, measured** (mock: 300 ms TTFT, 25 ms/token, 60 tokens, 1 s timeout):

| Path | Total | What the tree shows |
|---|---:|---|
| Happy, **first call after start** | 3,461 ms | `client_init` (fallback) **2,466 ms** + one attempt 995 ms (TTFT 355, decode 630) |
| `json_schema` rejected with 422 | 927 ms | attempt 1: 6 ms `schema_rejected` → attempt 2 `method_switch` 921 ms |
| Gemini times out → Groq | 1,974 ms | attempt 1: **1,005 ms waiting** for `timeout` → attempt 2 on `mock-fallback` 967 ms |
| Timeout, SDK `max_retries=2`, no fallback | 4,357 ms | **one** attempt of 4,356 ms: three 1 s timeouts + back-off |

**What we learned (three real findings):**

1. **`client_init` is a cold-start problem, not a per-call problem.** P0's reading (and the PDF)
   assumed building the client costs about 300 ms on *every* call. Measured:
   - **2.5 s on the first call after the server starts**: that is when the LangChain and OpenAI
     libraries are imported for the first time;
   - **0.2–0.6 ms on every call after that.**

   So the planned O1 (client cache) would save under 1 ms per warm call. The real fix is to
   **warm up the chain clients at startup**, as RAG already does with `warm_up()`. We update
   O1's goal. *Lesson: measure before you optimise. Reading code alone sent us after the wrong
   cost.*
2. **The SDK's hidden retries.** `AI_CHAIN_MAX_RETRIES=2` is passed to the OpenAI library, which
   retries timeouts **by itself**. Our code sees "1 call" while the provider got **3 requests**
   (the mock's counter proves it), and one attempt took **3 × the timeout + back-off**. With the
   real settings (8 s timeout) that is about 26 s per provider, and about 52 s before the
   template if both providers hang. This is exactly O3 (one total time budget).
3. **A timeout is the most expensive failure.** A 422 is rejected in milliseconds, but a timeout
   makes us wait the *whole* timeout before trying Groq. The timeout value should follow the
   measured p99 of a successful call, not a round number.

**Gaps / not done yet:**

- We cannot see the SDK's internal retries as separate steps, only their total inside one
  attempt. To count them we would need an HTTP hook (`httpx` event hooks), maybe in P9.
- `function_calling` calls are not streamed (P2 decision), so they have total time only, no TTFT.
- Real DB timings for `chain.build_facts` still need the throwaway Postgres (P6).

**Tests:** 10 new unit tests (the service tree, the template path, a cache hit, `trace_id` on/off,
the log filter), and 5 mock tests (the three paths, the hidden retries, on = off). Unit suite:
1,569 passed, 1 failing that is not ours. Topic 2 suite: 27 passed.

### Step P4 · Timing the LangGraph campaign-match flow (28 Nov)

**What we did:** every one of the 11 graph nodes is now a step `graph.<node>`. Inside the two
nodes that loop, every item is its own step:

- `graph.generate_explanation.item[i]`: one explain chain per candidate;
- `graph.generate_proposal_draft.item[i]`: one proposal per creator the brand picked.

We also added:

- `graph.start` / `graph.resume`: the whole service call;
- `graph.own_campaign`: the "is this your campaign?" check;
- `graph.build`: compiling the graph, which happens on every request;
- `graph.log_step`: the `ai_execution_logs` row each node writes, which now also carries the
  `trace_id`;
- `graph.commit`.

The graph logic did not change. The only code change in a node is that the "explain every
candidate" one-line loop became a normal `for` loop, so each item can be timed. It gives the
same result (a test compares the result with profiling on and off).

**Checked first:** does LangGraph run nodes on its own threads? If it did, our steps would get
lost again (the `in_context` problem from P1). A small experiment showed that LangGraph 0.6.11
runs the nodes on the **caller's own thread**, with the context intact. No extra work needed.

**The measurement: one "start the campaign match" run** (5 candidates, each explain a real
explain chain against the mock at 300 ms TTFT + 25 ms/token; the DB parts are faked):

```
step                                       start  wall_ms  cpu_ms
graph.build                                    0     10.3    10.0   ← compiled every request
graph.parse_campaign … combine_reciprocal     13      0.0     0.0   (fake data here)
graph.generate_explanation                    15   9313.2    20.2
  graph.generate_explanation.item[0]          15   1872.2     3.7   ttft 337, decode 1529
  graph.generate_explanation.item[1]        1887   1865.5     4.0
  graph.generate_explanation.item[2]        3753   1867.7     4.3
  graph.generate_explanation.item[3]        5620   1858.0     4.3
  graph.generate_explanation.item[4]        7478   1849.8     3.8
graph.retrieve_brand_guidelines             9329      0.0     0.0
graph.human_approval                        9329      0.0     0.0
total 9332 ms | generate_explanation = 100 % | llm_calls 5 | non_llm 25 ms
```

**How to read it:**

- **The "staircase".** Look at the `start` column: 15 → 1,887 → 3,753 → 5,620 → 7,478. Each
  explain starts only when the previous one has finished. That is a **serial fan-out**: five
  people in one queue at one counter.
- **CPU 20 ms out of 9,313 ms.** During those 9.3 s our process was busy for 0.2 % of the time.
  The rest was waiting for the model. **Waiting can overlap**, so five waits done together take
  about as long as one: about **1.9 s instead of 9.3 s** (≈ 5× faster). That is O2: a bounded
  thread pool with 5 workers.
- **The PDF predicted "LangGraph start ≈ 9.3 s"**, and we measured **9,313 ms**. Our mock
  reproduces the plan's model exactly, so the before/after for O2 will be a fair comparison.
- `graph.build` costs **10 ms of CPU on every request**, because the graph is compiled again each
  time. Small next to 9 s, but free to remove (compile once and reuse it).

**Why O2 is safe to do later (and what we must watch):**

- Each explain call uses the database (`match_detail`, its log row and a **commit**) through the
  **same SQLAlchemy session**. A session must not be used by two threads at once. So O2 must run
  only the *LLM part* in parallel, or give each worker its own session. The trace will show
  `db_round_trips` per item, which helps us choose.
- The pool must keep the **order** of the results and handle **one item failing** without losing
  the other four. The plan says so too.
- With a pool we will record **queue wait vs run time** per item, as the P4 prompt asks. Today
  there is no pool, so there is no queue to measure yet.

**Gaps / not done yet:**

- The DB-heavy nodes (`search_creators`, `load_cached_metrics`, …) show 0 ms because the data
  was faked. Real numbers need the throwaway Postgres (P6).
- Each explain also repeats DB work the graph already did (`match_detail` again, plus one commit
  per candidate, P0 finding #7). We will see its real size in P6.

**Tests:** 5 new tests: every node in order, items are serial and the node equals their sum,
resume drafts are items, unconfirmed requirements stop early, same result on and off. With the
old graph tests: 20 passed. Unit suite: 1,574 passed, 1 failing that is not ours.

### Step P6 · The load tester, the report and our first baseline (28 Nov)

**Four new tools in `hpc/t2/`:**

| File | What it does |
|---|---|
| `make_prompts.py` | Builds **synthetic** prompt sets with the app's real prompt builders: `prompts/rag_prompts.jsonl` (20), `chain_prompts.jsonl` (10: explain, brief parser, agreement), `api_rag.jsonl` (20 questions for the local API). No real creator or brand data, so they can go to Kaggle (P8). |
| `bench.py` | The **load tester**. It sends requests at concurrency 1/4/8/16 (async `httpx`) and measures what the *client* sees: `e2e_ms`, `ttft_ms` (streamed), tokens. It appends one row per level to **`hpc/results.csv`** (p50/p95/p99, TTFT, TPOT, tokens/s, requests/s, git sha). Two targets: any OpenAI-compatible server (mock, vLLM, Groq) or our own API (it keeps the `X-Step-Trace-Id` header). Loopback only unless `--allow-remote`; keys come from env vars and are never printed. |
| `report.py` | Turns step traces into the **per-step table**, **waterfalls** of the p50 and p95 request, and the **"where the time goes"** stacked bar → `plots/`. |
| `scenarios.py` | A **repeatable baseline**: the real RAG, chain and LangGraph code against the mock, the same inputs every time. P9 reruns it for every "after". |

**How "where the time goes" avoids counting twice.** Steps sit inside each other
(`rag.llm_call` contains `llm.attempt[1]`). If we added up every step's time, the LLM time would
be counted twice. So each step contributes only its **self time**: its own time minus the time of
the steps inside it. Each self time goes into exactly one of 8 categories:

1. TTFT;
2. Decode;
3. LLM, not streamed;
4. Failed / retried calls;
5. Set-up;
6. Retrieval;
7. Database;
8. Other.

The DB waiting time (`db_ms`) is taken out first. Then the 8 numbers add up exactly to the
request's total time (a test checks this to the millisecond).

**Charts without new libraries.** `matplotlib` isn't installed, so rather than add a dependency,
`report.py` writes **SVG** by hand. The colours are the validated categorical palette (the
validator was run in light and dark mode, and all checks pass). In light mode three colours have
contrast below 3:1, so every chart also has a **data table** in the markdown report, and the bars
carry value labels. Hover a bar in a browser to see its exact numbers.

#### Result 1 · Baseline with the mock (`plots/report_baseline-mock.md`)

Mock at **300 ms TTFT + 25 ms/token**, steps measured in-process, DB parts faked:

| Path | p50 | p95 | TTFT | Decode | Failed calls | Everything else |
|---|---:|---:|---:|---:|---:|---:|
| RAG answer | 3.48 s | 3.68 s | 9 % | **91 %** | 0 % | < 0.1 % |
| Explain chain | 1.86 s | 1.87 s | 17 % | **83 %** | 0 % | < 0.1 % |
| Explain chain, **1 in 5 primary calls times out** | 1.86 s | **3.89 s** | 14 % | 69 % | **18 %** | < 0.1 % |
| LangGraph start (5 candidates) | 9.33 s | 9.36 s | 16 % | **83 %** | 0 % | 0.2 % |

How to read it:

- **Decode is the big bar everywhere (69–91 %).** This confirms the PDF's rule: *shorter answers
  beat shorter prompts*. O5 (cap `max_tokens`, tighter output format) and a faster model have the
  most to win.
- **Timeouts are invisible in the median and loud in the p95.** With 1 in 5 primary calls timing
  out, p50 stays at 1.86 s while **p95 doubles to 3.89 s**: those requests waited the whole 2 s
  timeout before Groq answered. The average shows 18 % "Failed / retried calls". This is why we
  look at **p95**, and why O3 (a total budget) and a timeout tuned to the measured p99 matter.
- **Our own code is under 0.1 %** of these paths. Optimising Python here would change nothing.
  The levers are the model calls (fewer, shorter, parallel) and, once real DB numbers exist, the
  DB round trips.
- The RAG prompt set is ~416 tokens per prompt (real RAG prompts are about 1,030, PDF §3),
  because our synthetic excerpts are short. That matters for prefill and prefix caching on vLLM
  (P8), not for the mock.

#### Result 2 · What happens when the server is full (`hpc/results.csv`, item `A0-mock`)

The mock limited to **4 requests at a time** (like a small GPU server), 32 RAG requests per level:

| Concurrency | p50 | p95 | TTFT p50 | TPOT | Throughput |
|---:|---:|---:|---:|---:|---:|
| 1 | 3.47 s | 3.52 s | 0.30 s | 26.4 ms | 0.29 req/s · 35 tok/s |
| 4 | 3.48 s | 3.57 s | 0.31 s | 26.4 ms | **1.15 req/s · 139 tok/s** |
| 8 | **6.96 s** | 6.97 s | **3.78 s** | 26.5 ms | 1.15 req/s |
| 16 | **13.9 s** | 13.9 s | **10.7 s** | 26.5 ms | 1.15 req/s |

This is **queueing**, the most important idea for serving:

- **Up to the server's capacity (4)**, more users means more work done (4× throughput) with *the
  same* latency.
- **Beyond capacity**, throughput stays flat at 1.15 req/s. Every extra user only **waits in the
  queue**. The waiting shows up in **TTFT** (0.3 s → 10.7 s), while the speed of writing (TPOT,
  26 ms) never changes.
- So a high TTFT with a short prompt means "the server is full" (PDF playbook: *high TTFT, short
  prompt → queueing*). On our own vLLM (P8), **continuous batching** raises that capacity, and the
  sweep 1→32 finds where it stops helping (the "knee", fitted with the Universal Scalability Law).

**Lessons from building P6:**

1. **A random failure rate can produce zero failures.** The first "20 % timeouts" run had none:
   the mock's random numbers come from a fixed seed (so runs repeat), and the first 20 numbers
   from seed 0 are all above 0.2. With few requests, chance dominates. The mock now has
   `MOCK_LLM_ERROR_EVERY=5`, which fails *exactly* every 5th request, so the baseline gets an exact
   count.
2. **Always look at the chart, and check the geometry too.** The first rendering had uneven legend
   gaps (estimating text width by counting characters is unreliable, so the legend is now an even
   grid) and a total label sticking out of the right edge. macOS Quick Look crops SVG previews, so
   we also check numerically that no shape or label ends past the SVG's width.

**Gaps / not done yet:**

- **The real-DB baseline.** Retrieval, `build_facts` and the LangGraph DB nodes show 0 ms because
  they were faked. The real numbers need the API running on a **throwaway local Postgres** with
  synthetic data, `HPC_STEP_PROFILING=1` and the mock as the LLM, measured with
  `bench.py --target api`. This needs your go-ahead: Docker, a database copy and a test login.
- **Groq on dev data** (allowed by the plan): `bench.py --allow-remote` with `BENCH_API_KEY` in the
  environment. Not run yet.
- The traces' `process_cpu_ms` counts all threads of the process. With concurrent requests it
  over-counts per request. Use the per-step `cpu_ms` instead.

### Step P7 · Asking the profilers *why* (28 Nov)

**The idea: work outside-in.** The step timer told us *which* step is slow. A **profiler** looks
inside that step and tells us *which functions* take the time. We used three, plus one
exact counter:

| Tool | What it shows | Our command |
|---|---|---|
| **pyinstrument** | one request as a call tree (wall time) | `hpc/t2/profile.sh pyinstrument` |
| **py-spy** | all threads of a running process, as a flame graph | `sudo hpc/t2/profile.sh pyspy` |
| **memray** | memory: who allocates, does it grow? | `hpc/t2/profile.sh memray` |
| **cProfile** | *exact* call counts | see `PROFILING.md` |

A *sampling* profiler stops the program many times a second and writes down where it is. A
function seen in 30 % of the samples was busy, or waiting, for about 30 % of the time. How to
read each output is in `hpc/t2/PROFILING.md`.

**What the profilers explained:**

1. **The 3-second first chain call.**
   - pyinstrument: `import langchain.chat_models` alone takes **2.27 s**, and the first
     `init_chat_model` another **0.84 s** (it imports `langchain_openai` and `openai`).
   - It is paid while building the **fallback** client, which `run_chain` builds *before* the
     first attempt.
   - After that, building a client costs **0.3 ms**.
   - Note: if RAG is enabled, its startup `warm_up()` already imports these libraries in the
     background, so the chains only pay this when RAG is off or the warm-up hasn't finished.
2. **The 22 ms of CPU in the first `rag.log_write`.** SQLAlchemy **configures its mappers** the
   first time an `AIExecutionLog(...)` is created (48 ms, plus 0.29 s importing the models). It
   happens once per process. Warm RAG answers use **19 ms of CPU in 3.34 s**.
3. **The 9.1-second LangGraph start.** CPU is **0.14 s (1.6 %)**, and 9.03 s is
   `lock.acquire`: waiting for 5 model replies one after the other. *No Python function is slow*;
   the fix is overlapping the waits (O2).
4. **How many chat clients per LangGraph start?** cProfile counted exactly **10** calls of
   `init_chat_model` (5 primary + 5 fallback): reading the code in P0 was right. But together they
   cost **3.0 ms**, so caching them (O1) saves about 3 ms out of 9,000.
5. **A new network connection per call?** **No.** LangChain keeps an `lru_cache`d HTTP client
   per (base URL, timeout), so the rebuilt `ChatOpenAI` objects share one connection pool. We
   checked with a counter: **0 new SSL contexts in 10 warm calls**.
6. **Memory (memray + tracemalloc).**
   - 1.83 GB is allocated in total, but almost all of it is **imports at start-up**. 333,000
     allocations come from creating SSL contexts, which load the list of trusted certificates,
     and they only happen when the cached HTTP clients are created.
   - Memory still held after warm calls grows **about 2.2 KB per call** (pydantic schema and
     LangChain caches, because the structured-output wrapper is rebuilt every call). Small, not a
     leak to chase now. Reusing the client would remove it.
7. **All threads under load (py-spy, your `sudo` run, 28 Nov).** 60 s of RAG + LangGraph
   starts in a loop against the mock, sampling every thread 200 times a second, waiting
   included (`--idle`).
   - About 10 threads were alive at once, so py-spy collected **488 thread-seconds**. Only
     **5.1 s of them were real Python work**, and **3.7 s of that was importing libraries at
     start-up**. Our request code did about **1.5 s of work in 60 s** (about 2.5 % of one CPU
     core).
   - Everything else is **waiting**:

     | Waiting for | Share of all samples |
     |---|---|
     | Idle pool threads waiting for a job (`_worker`) | 56 % |
     | A caller waiting for its future (`threading.wait`) | 16 % |
     | The in-process mock server's event loop (test set-up, not our app) | 14 % |
     | Socket read, the model reply arriving (`httpcore read`) | 13 % |

   - **New finding: every structured call borrows an extra thread.** `with_structured_output`
     (with `include_raw`) is a LangChain `RunnableParallel`, which creates a **new
     `ThreadPoolExecutor` for each call**, runs the HTTP request on it and makes the caller wait.
     In 60 s we saw pools numbered up to **#37**. Creating the threads is cheap (microseconds),
     but **each LLM call ties up 2 threads**: the caller and the pool worker. For O2, running
     5 explains in parallel means about 10 threads, which is fine, but it is the number to watch
     under heavy load.
   - **No hot spot, no lock fight.** No Python function shows up as a wide plateau, and the
     GIL is never the bottleneck, because almost nothing is running. This confirms points 3
     and 4 with all threads in view: **the time is network waiting in a row, so the fix is
     overlap (O2), not faster code.**
   - Outputs: `profiles/pyspy_load.svg` (flame graph, open in a browser) and
     `profiles/pyspy_load.speedscope.json` (drop on speedscope.app → *Time Order* shows each
     thread on a timeline). They are two separate 60 s runs, one per format.

**What this changes in the plan:**

| Item | Before P7 | After P7 |
|---|---|---|
| O1 client cache | "saves 300 ms per call" (PDF) | saves **about 0.3 ms per call**. What matters is a **startup warm-up** for the chains (saves 3 s on the first request) and building the fallback client only when it is needed |
| O2 parallel explain | expected big win | **confirmed**: 98 % of a LangGraph start is serial waiting |
| "Make Python faster" | — | not worth it on these paths: our CPU is 0.2–1.6 % of the time |

**Lessons from running the profilers:**

- **Know each tool's blind spot.**
  - pyinstrument only watches the thread it was started in. For RAG the model call runs on the
    `rag-llm` pool thread, so pyinstrument only showed "waiting for a future". py-spy
    `--threads` sees every thread.
  - py-spy needs **root on macOS** (it reads another process's memory). It is in `profile.sh`
    for you to run with `sudo`; on Kaggle or Linux it runs without.
- **Some commands are interactive.** `memray tree` opens a full-screen viewer that waits for the
  keyboard, so inside our script it hung forever, after all the results were already written.
  It is replaced with `memray summary` (a plain table).
- **Check a scary number before believing it.** memray's "333,000 SSL allocations" looked like a
  new TLS connection per call. A direct count showed **zero** per warm call: they were all
  one-time start-up.

**Tools installed** (developer-only, pinned in `hpc/t2/requirements-profiling.txt`, not in the
app's requirements): pyinstrument 5.1.1, memray 1.17.2, py-spy 0.4.1.

### Step P8 · Our own LLM server on a Kaggle GPU (notebook ready 28 Nov; run pending)

**Why our own server?** Groq and Gemini run the model on *their* GPUs, so we can only change
what happens *around* the model. With our own server we control the inside too:

- how requests are **batched**;
- how the **KV cache** memory is used;
- whether a repeated prompt start is **cached** (prefix caching);
- **quantization** (int4 weights);
- **guided decoding** (the model can only write tokens that keep the JSON valid).

**vLLM** is the serving engine. It speaks the same OpenAI API as the mock, so `bench.py` works
on it unchanged, and later the app could point `LLM_BASE_URL` at it.

**What we built (`hpc/t2/notebooks/`):**

| File | What it is |
|---|---|
| `vllm_t4.ipynb` | The Kaggle notebook (2× T4, internet on). **Self-contained**: `bench.py`, the helpers and the synthetic prompts are inside it, so you upload no dataset. |
| `kaggle_helpers.py` | Start / stop a server, `nvidia-smi` logger (every 1 s), `/metrics` scraper (every 5 s), KV-cache facts from the log, guided-vs-free JSON check, the Hugging Face baseline with `torch.profiler`. |
| `build_vllm_t4.py` | Builds the notebook from those files. Rebuild after changing any of them; a test fails if the notebook is stale. |

**The experiments in the notebook:**

| Item | What changes | What we learn |
|---|---|---|
| **A1** | Hugging Face `transformers`, one request at a time | the baseline without a serving engine, plus a `torch.profiler` trace of one generation (CPU + GPU kernels) |
| **A2** | vLLM, Qwen2.5-3B fp16, 1 → 32 requests at once | **continuous batching**: does throughput grow while latency stays OK? Where is the "knee"? |
| **A4** | the same with `--enable-prefix-caching` | does a shared system prompt make TTFT faster? (target ≥ 20 % lower) |
| **A7** | guided JSON (`response_format`) vs "please reply in JSON" in the prompt | valid on the first try (target ≥ 99 %) |
| **A5** | `--gpu-memory-utilization` 0.6 / 0.75 / 0.9 at 32 requests at once | KV-cache size → how many requests fit at once, preemptions |
| **A3** | Qwen2.5-1.5B fp16 and Qwen2.5-7B-AWQ (int4) | model size and quantization vs speed |
| TP2 | the 3B split over both T4s (off by default) | does tensor parallelism help on GPUs joined only by PCIe? |

Everything is written to `/kaggle/working/t2_run_<date>/`:

- `results.csv`: the same columns as `hpc/results.csv`;
- `vllm_metrics.jsonl`: the server's own TTFT, TPOT, queue, prefill and decode, KV-cache usage
  and prefix-cache hits;
- `nvidia_smi.csv`: GPU utilisation, memory, power;
- `experiments.jsonl`: one line per server (ready time, KV blocks, preemptions);
- `a7_*`: the guided-vs-free JSON results;
- `a1_*`: the HF baseline and its Chrome trace;
- `server_logs/`.

All of it is zipped at the end.

**Choices, and the research behind them:**

- **`vllm==0.9.2`, pinned.** vLLM's newer V1 engine needs compute capability ≥ 8.0, and the T4
  is 7.5. vLLM 0.8–0.9.2 automatically **fall back to the older V0 engine** on a T4. Later
  releases removed V0. Unpinned, `pip install vllm` would pick a version that may not start.
- **`--dtype half`.** The T4 has no bfloat16 hardware. Qwen's default bf16 would be refused.
- **vLLM gets its own Python 3.12 (fixed after the first Kaggle try, 28 Nov).** The first run
  failed at `pip install vllm==0.9.2` with "No matching distribution". Kaggle's image now uses
  **Python 3.13**, and every vLLM up to 0.9.2 requires Python < 3.13. Only 0.10.2+ install on
  3.13, and no source confirms those run on a T4; reports of newer vLLM on Turing GPUs rely on
  patched community forks. So we kept the version known to work and gave it the Python it needs:
  - `uv` downloads a standalone Python 3.12 and builds a small environment in `/tmp`;
  - vLLM is installed there, and the server is started with that environment's Python;
  - the notebook kernel, `bench.py` and the A1 baseline keep Kaggle's own Python 3.13 and torch.

  This works because we had already made the server a **separate process**: a process can use a
  different Python than the notebook. *Lesson: pin the tool version, and check what the
  platform's runtime is today; Kaggle's image changes under you.*
- **Prefix caching is only switched *on* explicitly.** It is off by default on V0, and passing
  an "off" flag that an older version doesn't know would stop the server from starting.
- **TP2 adds `--disable-custom-all-reduce`.** Kaggle's two T4s have no NVLink, and vLLM's fast
  all-reduce needs direct GPU-to-GPU links.
- **A1 runs in its own process.** When it exits, its GPU memory is fully released, so vLLM can
  safely claim 90 % afterwards.
- **Each experiment starts and stops its own server in `try/finally`.** A failed experiment is
  recorded with its log tail, and the GPU is freed for the next one.

**Bugs caught before they reached Kaggle (and why tests on the laptop matter):**

1. **JSON is not Python.** The first notebook pasted the prompts as a JSON literal into a code
   cell. JSON writes `false` and `null`, but Python needs `False` and `None`, so the cell would
   have crashed on Kaggle with `NameError: name 'false' is not defined`. A plain syntax check
   *passed*, because `false` is a valid variable *name*. Only `ruff` (an undefined name) caught
   it. Fixed: the prompts are embedded as a JSON *string* and decoded with `json.loads`. A test
   now **runs** that cell and checks that the files it writes are byte-identical to ours.
2. **An inner function used a variable the outer function later deleted** (`del model` in
   `hf_baseline`). It is now passed in explicitly.
3. The helpers were tested for real on the Mac, with the **mock LLM standing in for vLLM**:
   start, health check, a guided-JSON request, stop, a server that dies (its log is shown), the
   `/metrics` scraper and the KV-cache log parsing.

**What we expect to see** (to compare with the real numbers):

- **A2:** throughput keeps rising well past 4 requests at once, the opposite of P6's capped mock.
  That is continuous batching: new requests join the running batch at every decoding step. At
  some concurrency the GPU memory or compute is full: TPOT starts rising and the queue grows.
- **A4:** a lower TTFT for the RAG prompts, which share a long system prompt.
- **A7:** guided JSON at about 100 % valid; free JSON lower, with more repairs and fallbacks
  in the app.
- **A3:** 7B-AWQ needs less memory per weight but more compute per token than 3B fp16. The T4
  shows which one wins.

**Your part:** run it on Kaggle (steps in the chat / the notebook's first cell), download
`t2_run_<date>.zip`, and put it in `hpc/t2/kaggle_runs/`. Then I add the results here: the
throughput-vs-concurrency curve, the Universal Scalability Law fit, the before/after tables
and the cost per 1,000 answers.

---

#### First Kaggle run (29 Nov): A1 worked, vLLM did not start

`kaggle_runs/t2_run_20261129_0356.zip` has only the A1 row: Hugging Face, batch 1, 8 / 8
requests, p50 0.75 s, TTFT p50 0.30 s, 39.6 ms per token, **15.4 tokens/s**. Every vLLM server
crashed on import:

    ValueError: 'aimv2' is already used by a Transformers config, pick another name.

**Why:** we pinned `vllm==0.9.2` but not its dependencies. pip took the newest `transformers`
(5.24), which itself registers a model called `aimv2` that vLLM 0.9.2 also registers.
**Fix:** pin `transformers>=4.53.2,<4.54` in the vLLM environment (checked with
`uv pip compile` for Linux / Python 3.12 → transformers 4.53.3, torch 2.7.0). The install
cell now imports vLLM's **server module** with `check=True`, so a broken environment stops
the notebook in minute 2 with the error, instead of looking like a finished run.
**Lesson:** pinning one package is not pinning an environment. Old software needs its
dependencies pinned too, and a smoke test that imports the code you will actually run.

#### Second Kaggle run (29 Nov): vLLM started, my notebook code did not

With transformers pinned, all six vLLM servers **started** (3B ready in about 60 s, 7B-AWQ in
106 s). Then every experiment failed at once with `TypeError: 'module' object is not
callable`, and again only A1 had results (15.4 tokens/s, the same as run 1).

**Why:** a **name clash**. The runner cell defines a function `bench(...)` that runs the load
test. The A1 cell does `import bench` (the module, for `bench.percentile`). In a notebook all
cells share one namespace, so that import **replaced the function**, and every later
`bench("rag_prompts.jsonl", …)` called the module instead.
**Fix:** the function is now `run_bench`.
**Why the tests missed it:** they checked each cell *on its own* (valid Python, helpers
work), but never ran the cells *in order*, the way Kaggle does. Two new tests:
- **A static check:** no cell may `import` a name that another cell defines as a function.
  It fails on the old notebook with exactly `bench`.
- **An end-to-end run:** it executes the settings, prompts, runner, A2, A4/A7, A5, A3 and
  summary cells in order. A fake `VLLM_PY` starts our mock LLM instead of vLLM (the mock got
  a small vLLM-style `/metrics` page for this) and a fake `nvidia-smi` stands in for the
  GPU. All six experiments must succeed and the zip must exist.

**Lesson:** test a notebook the way it is run, top to bottom in one namespace. A GPU hour
is expensive; a 20-second laptop test that runs the same cells is cheap.

#### Third Kaggle run (30 Nov): the first real numbers, and two new walls

`kaggle_runs/t2_run_20261130_1318.zip` (vllm 0.9.2, transformers 4.53.3, torch 2.7.0 on two
Tesla T4s; the kernel had torch 2.11 / transformers 5.20 for A1). **A1, A2 (RAG prompts), A5
and A3 worked: 14 rows, 0 errors, now in `hpc/results.csv` (`git_sha = kaggle-run3`).** Two
parts failed, each for a reason worth knowing.

![Throughput vs concurrency](plots/p8_throughput_run3.svg)

**A1 vs A2 · what a serving engine buys.** At one request at a time, Hugging Face and vLLM
need **the same ~39 ms per token** (A1 39.8 ms, A2 39.2 ms). Decoding one token means reading
all 6.2 GB of fp16 weights from GPU memory. 6.2 GB / 39 ms ≈ **160 GB/s**, half of the T4's
320 GB/s peak. One request is **limited by memory bandwidth**, and no engine changes that.
The 1.5B model agrees: 3.1 GB / 18.6 ms ≈ 167 GB/s. vLLM's win comes from **batching**: one
pass over the weights serves every request in the batch.

| 3B fp16, RAG prompts (48 per level) | c = 1 | 4 | 8 | 16 | 32 |
|---|---:|---:|---:|---:|---:|
| output tokens / s | 19.3 | 59.3 | 80.6 | 95.5 | **102.2** |
| answers / s | 0.47 | 1.45 | 1.97 | 2.34 | 2.50 |
| p50 latency | 2.0 s | 2.6 s | 3.8 s | 6.5 s | 12.6 s |
| TTFT p50 | 0.46 s | 0.54 s | 0.61 s | 0.98 s | 6.9 s |
| time per output token | 39 ms | 52 ms | 78 ms | 124 ms | 159 ms |

**5.3× the throughput for 6× the latency.** Up to 8 at once is cheap. Past 16, each extra
request mostly waits. At 32, all requests arrive together and their prefills queue up, so
the first token takes 6.9 s.

**Universal Scalability Law fit** (X(N) = λN / (1 + σ(N−1) + κN(N−1)), on answers/s;
R² = 0.998):
- **λ = 0.52 answers/s:** one request alone.
- **σ = 0.15 (contention):** 15 % of the work cannot overlap. Each step waits for the slowest
  sequence, and prefill and decode take turns on the GPU.
- **κ = 0.001 (coherency):** tiny, but it bends the curve.
- **Peak N\* = √((1−σ)/κ) ≈ 30 requests, X_max ≈ 2.5 answers/s.** That matches what we
  measured at 32.

Caveat: 5 points and 3 parameters, so σ and κ are rough. Use the fit for the shape and the
peak, not as a law of nature.

**A5 · KV-cache memory.**

| `--gpu-memory-utilization` | 0.60 | 0.75 | 0.90 (A2) |
|---|---:|---:|---:|
| KV blocks (16 tokens each) | 2,726 | 6,703 | 10,679 |
| vLLM's "max concurrency at 4,096 tokens" | 10.7 | 26.2 | 41.7 |
| tokens / s at c = 32 | 112.9 (n 96) | 106.0 (n 96) | 102.2 (n 48) |
| preemptions | 0 | 0 | 0 |

vLLM's estimate assumes every request fills the whole 4,096-token window. Ours use about
1,000–1,500 tokens, so even at 0.60 all 32 fit, with **no preemptions and no slowdown**.
**For our prompts the KV cache is not the limit; compute and bandwidth are.** At 0.60 there is
room for a second model or the embedder on the same GPU. (A5 sent 96 requests per level and
A2 sent 48. The 113 vs 102 difference is mostly the burst at the start counting less, not
the memory.)

**A3 · model size and quantization** (same RAG prompts):

| model | c = 1 tok/s | c = 32 tok/s | c = 32 p50 | GPU busy at c = 32 | $ / 1,000 answers at c = 32* |
|---|---:|---:|---:|---:|---:|
| 1.5B fp16 | 40.0 | **210.4** | 9.0 s | 51 % | **$0.041** |
| 3B fp16 (A2) | 19.3 | 102.2 | 12.6 s | 66 % | $0.058 |
| 7B AWQ int4 | 15.2 | 55.8 | 29.2 s | 88 % | $0.134 |

*Assumption: an AWS g4dn.xlarge (one T4) on demand at $0.526 / hour. Kaggle itself is free.
Cost = price × time for 1,000 answers. The three models give answers of different lengths
(41–60 tokens), so compare them as cost per answer, not per token.

7B-AWQ stores weights in 4 bits, so it reads fewer bytes than 3B fp16. But at c = 1 it is
*slower* (48 vs 39 ms per token): on the T4, turning int4 back into fp16 costs compute, and
the GPU is already 62–88 % busy. **On this GPU, quantization buys memory, not speed.**
Whether the 7B's answers are worth 2.3× the cost is a quality question, not a speed one.
That is O5's job.

**GPU 1 was idle the whole run** (`nvidia_smi.csv`). Every experiment uses one T4. Kaggle gives
two, so two separate servers behind a load balancer would roughly double every number above
(TP2 splits one model across both; its PCIe cost is still to be measured).

**What failed, part 1 · the chain prompts (2 h 9 min wasted).** Out of 240 requests, `brief_parser`
finished **0 of 75** and `explain` finished **4 of 100**; the rest hit the 120 s timeout.
`agreement` finished 65 of 65 (5.6–41 s).
**Why:**
- The chain prompts ask for guided JSON (`response_format: json_schema`). vLLM's default
  backend, xgrammar, cannot handle `maxLength` (explain), `format: date` or `$ref` (brief
  parser). The server log says so:
  `xgrammar does not support advanced JSON schema features … Falling back to use outlines`.
- Outlines turns the schema into a giant state machine on the **CPU**. A string of 1–400
  characters alone means hundreds of states, so this took about 90 s per request. The few
  that finished took 93–95 s.
- The GPU sat at **2–9 % busy** during that sweep, so the bottleneck was not the GPU at all.

**Fixes:**
- Every server now starts with `--guided-decoding-backend guidance` (llguidance), which
  handles these schema features and builds its grammar lazily, token by token. The install
  cell imports `llguidance`, so if it is missing the run stops in minute 2.
- `bench.py --stop-error-rate 0.5`: a sweep stops after a level where more than half the
  requests failed. A broken setting now costs one level, not two hours (tested on the mock).

**What failed, part 2 · prefix caching (A4).** With `--enable-prefix-caching`, the engine died
on its first request:

    LLVM ERROR: Unsupported rounding mode for conversion
    …/vllm/attention/ops/prefix_prefill.py:36:0: error: Failures have been detected while processing an MLIR pass pipeline
    vllm.engine.multiprocessing.MQEngineDeadError: Engine loop is not running … RuntimeError('PassManager::run failed')

A request that reuses cached blocks runs a separate Triton kernel (`prefix_prefill`). Triton
could not compile it for the T4's compute capability 7.5. I could not find this exact error
reported, so the cause inside Triton is unconfirmed. The fact is: **prefix caching does not
run on a T4 with vLLM 0.9.2**. The same flag would need an Ampere-class GPU (A10G, L4, A100)
or a newer vLLM, which no longer supports the T4. A4 is switched off in the notebook. A7 had
shared A4's server, so it never ran; it now has its own server.

**Lesson:** a benchmark of *our* prompts finds problems a benchmark of *generic* prompts
cannot. Plain RAG prompts sailed through. Our real chain schemas (a `maxLength` here, a date
there) changed which code path vLLM used, and that turned a ~6 s request into a ~90 s one.

**Next:** run 4 re-runs only what failed: the chain sweep with llguidance, and A7. It takes about
30–40 minutes.

#### Fourth Kaggle run (1 Dec): the chain prompts and A7

`kaggle_runs/t2_run_20261201_0423.zip`: the same environment plus **llguidance 0.7.30**. The
run took 25 minutes. Only the chain sweep and A7 were switched on.

**A2 chain prompts with `--guided-decoding-backend guidance`: 240 of 240 requests answered**
(run 3: 69 of 240). The GPU was 51–67 % busy (run 3: 2–9 %), so the grammar no longer holds
up the GPU.

| 3B fp16, chain prompts (guided JSON) | c = 1 | 4 | 8 | 16 | 32 |
|---|---:|---:|---:|---:|---:|
| output tokens / s | 21.1 | 63.8 | 80.4 | 85.3 | **107.2** |
| answers / s | 0.09 | 0.28 | 0.36 | 0.46 | 0.48 |
| p50 / p95 latency | 4.6 / 52 s | 4.8 / 61 s | 9.7 / 68 s | 18 / 65 s | 41 / 87 s |
| time per output token | 40.8 ms | 44.8 ms | 72 ms | 86 ms | 158 ms |
| $ / 1,000 answers* | 1.62 | 0.52 | 0.41 | 0.32 | **0.30** |

*Same g4dn.xlarge assumption as run 3 ($0.526 / hour).

- **Guided JSON costs almost nothing per token:** 40.8 ms with llguidance vs 39.2 ms for the
  free-text RAG prompts at c = 1 (+4 %). At c = 32 the token rate (107 / s) matches the RAG
  ceiling (102 / s). The T4's limit is the same; only the backend mattered.
- **Chain answers cost 5× the RAG answers** ($0.30 vs $0.058 per 1,000) only because they are
  longer (brief parser about 300 tokens vs RAG about 40), not because they are guided.
- **The p95 of 52–98 s is one prompt.** The second `brief_parser` prompt ran to the
  1,200-token limit in **23 of 25** runs under guided JSON. With JSON asked for in the prompt
  it stopped normally. The others: explain p50 2.2 s, agreement 5.0 s, the other two briefs
  15 s (c = 1).
  - **A blind spot in `bench.py`:** those 23 replies count as "ok" (HTTP 200) although their
    JSON is cut off. For real use they are failures. A `finish_reason = length` column belongs
    in the bench output (to do).

**A7 · guided JSON vs JSON asked for in the prompt** (30 prompts each way, one at a time):

| | guided (`response_format: json_schema`, llguidance) | free (schema in the prompt) |
|---|---:|---:|
| valid on the first try | **29 / 30** (96.7 %) | **30 / 30** (100 %) |
| mean latency | 5.6 s | 4.6 s |
| the failure | brief parser, `finish_reason = length` at 1,200 tokens | — |

Per prompt: explain (guided 2.5 s / free 2.6 s, all valid), agreement (5.3 / 4.0 s, all
valid), brief parser (26.6 / 18.8 s; guided 2 / 3 valid).

**What this means:**
- On Qwen2.5-3B, **guided decoding is not needed for valid JSON**. The model follows a schema
  written in the prompt 30 / 30 times, and our app validates with Pydantic and repairs on
  failure (O7) anyway.
- **Guided decoding can make things worse.** The grammar *forces* JSON but cannot force the
  model to *finish*: one prompt kept going until the token limit, and that answer was useless.
- The notebook does not save the reply text, so we can't yet tell whether the loop repeats
  array items or whitespace. Next time, save the text, or cap with `max_tokens` (that is O5).
- With n = 30 these are indications, not proof. A difference of one answer is within noise.

**Lesson:** "guaranteed valid JSON" only holds if the answer finishes. Put a sensible
`max_tokens` on every structured call, and count `finish_reason = length` as a failure.

### Step P9 · Making it faster, one flag at a time (28 Nov; part 1: O1, O2, O3, O7)

**The rules we followed.**

- **One change = one setting, off by default.** Nothing changes for anyone until a setting is
  switched on. If a change misbehaves, switching it off is the rollback; no code revert needed.
- **Same output, proven by tests.** Each flag has tests that compare its output with the old
  path. We also ran **the whole backend test suite (1,599 tests) with all four flags on**. The
  only differences were the tests that *pin the old behaviour on purpose* (the G1/G2 findings,
  the "two client builds" count).
- **Measured before and after, the same way.** `scenarios.py` runs the app's real code against
  the mock LLM (300 ms TTFT, 25 ms per token). The new `--set name=value` switches a flag for
  one run, and `--item O2` appends one row per scenario to `hpc/results.csv` (target `inproc`).

The four settings (`backend/app/core/config.py`):

| Item | Setting (env var) | Off = | On = |
|---|---|---|---|
| O1 | `AI_CLIENT_CACHE=1` | a new chat client per call; the fallback client always built | one client per settings + key, reused; fallback built only when needed; chain libraries warmed up at startup |
| O2 | `AI_PARALLEL_EXPLAIN_WORKERS=5` | the LangGraph explains run one after another | up to 5 explains at the same time |
| O3 | `AI_CHAIN_TOTAL_BUDGET_SECONDS=5` | every attempt has its own timeout, so they add up | one deadline for the whole chain run |
| O7 | `AI_REPAIR_INVALID_JSON=1` | broken JSON is "error" (json_schema) or "blocked" (function_calling) | broken JSON gets the repair retry |

O4, O5 and O6 come in part 2: O4 and O5 wait for the P8 numbers (does our own vLLM keep JSON
valid, how fast is decoding on the T4), and O6 needs a real Postgres to measure.

---

#### O2 · Overlap the 5 explain calls (the big one)

**The problem (P4, P7):** a LangGraph start explains 5 creators *one after another*. Each
explain is about 1.9 s of waiting for the model, so 5 × 1.9 = 9.3 s, and our CPU is busy only
1.6 % of that time.

**The idea:** the 5 calls don't depend on each other, so send them at the same time and wait
once. Like ordering 5 dishes at once instead of ordering the next one when the last arrives.

**The catch, and how we handled it.** One explain does *database work* too: it reads the match,
checks the cache, writes a log row and commits. A SQLAlchemy session **must never be used by two
threads at once**. So the explain service is now split into three parts
(`MatchExplanationService`):

1. `_prepare`: database reads (match detail, cache lookup, the facts payload). **Request
   thread**, creator by creator.
2. `_generate`: the LLM call and the number check. **No database**, so it can run on a worker
   thread. This is the only part that runs in parallel.
3. `_finish`: the log row, the cache write, the commit. **Request thread**, in the original
   order.

`explain()` is now just 1 → 2 → 3, so the normal path is unchanged. `explain_many()` does all
the 1s, then the 2s on up to N threads (`app/ai/parallel.py`, `ordered_map`), then the 3s in
order. **Errors behave like the loop:** if creator 3 fails, creators 1 and 2 are written,
nothing after 3 is, and the same error is raised. A test checks that the database reads
happen only on the request thread.

**Measured** (5 runs, 5 candidates each):

| | p50 | p95 | All answered by the AI? |
|---|---:|---:|---|
| Before (one after another) | 9.34 s | 9.37 s | 5 / 5 |
| **After, 5 workers** | **1.90 s** | **1.91 s** | 5 / 5 |
| After, but the provider allows only 2 at once (mock cap 2) | 5.63 s | 5.64 s | 3 / 3 |

- **4.9× faster.** The total is now about one explain call, not five.
- **The last row is the warning:** parallel only helps as far as the provider lets you. With 2
  slots, 5 calls take 3 rounds (2 + 2 + 1) ≈ 3 × 1.9 s. Free tiers also count requests per
  minute: 5 calls at once can hit a 429 sooner. So keep the worker count ≤ what the provider
  allows; on our own vLLM (P8) parallel requests are exactly what continuous batching likes.
- Waterfalls: `plots/waterfall_p9-o2-before_…_p50.svg` (a staircase) vs
  `plots/waterfall_p9-o2-after_…_p50.svg` (5 bars side by side).
- Threads (from P7's py-spy finding): each LLM call uses 2 threads, so 5 parallel explains use
  about 10 threads. That's fine.

---

#### O1 · Reuse the chat client, build the fallback only when needed, warm up at startup

**What P7 told us:** building a client once warm costs only about 0.3 ms, so caching it
can't save much. The real costs were **the first call** (3 s of imports) and **always building
the fallback client**, even when it was never used.

**What changed:**

- `provider._cached_init`: one client per (provider, model, endpoint, timeout, tokens,
  retries, …, **a SHA-256 fingerprint of the key**). The key itself is never kept in the cache.
  A changed setting or key gives a new client. A client built with extras (an `http_client`
  hook) is never shared.
- `run_chain`: with the flag on, the fallback client is built only after the first provider
  fails.
- `main.py`: with the flag on (and chains or the workflow enabled), a `chain-warm-up` thread
  builds both clients at startup. That pays the imports before the first user arrives.

**Measured:**

| | Before | After |
|---|---:|---:|
| Client set-up per warm call (`chain.client_init`) | 0.88 ms (2 builds) | **0.10 ms (1 build)** |
| Warm explain call, p50 | 1.86 s | 1.90 s (mock jitter: no real change) |
| **First call in a fresh process** (`cold_start.py`, 3 runs) | **3.49–4.29 s** | **1.84–1.85 s** (warm-up 1.6 s at startup) |

**Lesson:** the PDF's guess ("saves 300 ms per call") was 1,000× too big for our stack.
Measuring first (P7) moved the effort to where the time really was: the **cold start**. The
first user after every deploy or restart now waits 1.85 s instead of about 3.5–4.3 s.

---

#### O3 · One deadline for the whole chain run

**The problem (P3):** each provider call has its own timeout, and the SDK silently retries
(`AI_CHAIN_MAX_RETRIES=2`), so one "attempt" can take 3 timeouts. Then the fallback provider
starts from zero. Times add up: with the app's real 8 s timeout, the worst case is about 52 s.

**The idea:** give the whole chain run **one budget** (say 5 s). Every call checks how much is
left. If time runs out, stop waiting and answer with the template.

**Two details that matter:**

- **Stop *waiting*, not the call.** Python can't kill a thread that's waiting on the network.
  So a call under a budget runs on a small pool (`chain-budget`), and we wait for it only until
  the deadline. If it's late, it is *abandoned*: it finishes in the background and its result is
  ignored. The RAG path already did this (P2).
- **Leave time for the fallback.** If the first provider could use the whole budget, a slow
  primary would leave nothing for the fallback. So when a fallback exists, the first provider
  gets **half the budget** (`FIRST_PROVIDER_SHARE = 0.5`) and the fallback gets the rest.

**Measured: a primary outage** (every primary call times out, chain timeout 2 s, SDK retries 2,
8 runs):

| | p50 | p95 | Answered by |
|---|---:|---:|---|
| Before | 9.23 s | 9.38 s | the fallback, after 3 primary timeouts + back-off |
| **After, budget 5 s** | **4.42 s** | **4.43 s** | the fallback, after 2.5 s on the primary |

**2.1× faster in the bad case, the same answer.** With the real settings (8 s timeout) the
same idea turns a 52 s worst case into whatever budget we choose. **The trade-off:** a budget
that's too tight cuts off a slow-but-working provider. So the budget should be bigger than a
normal call's p99 (1.9 s on the mock; check against Groq / vLLM numbers).

---

#### O7 · Broken JSON gets its repair retry (fixing G1 and G2)

**The bug (P5):** the "repair retry" ("your reply wasn't valid JSON, try again") never ran for
broken JSON:

- **G1 (json_schema):** the OpenAI SDK parses the reply itself and *raises* `ValidationError`.
  Our code saw an exception, called it "error" and went to the fallback provider.
- **G2 (function_calling):** LangChain puts broken arguments in `invalid_tool_calls`, so the
  reply looks empty, which we read as a **content block**. Blocked replies are never retried,
  so the user got the template.

**The fix (`structured.py`):** `_broken_json(exc)` recognises the `ValidationError` and takes
the model's broken text out of it. `_broken_tool_call(raw)` takes the broken arguments, and
`_blocked()` no longer calls them a block. Both go into the normal repair retry, so **the model
sees its own broken reply** and is asked to fix it. A real content block (`finish_reason:
content_filter`) is still a block.

**Measured** (20 explain calls; every 5th primary reply is broken JSON):

| Mode | | AI answers | p95 | What happened to the 4 broken ones |
|---|---|---:|---:|---|
| json_schema | before | 20 / 20 | 3.00 s | "error" → **the other provider** answered |
| json_schema | after | 20 / 20 | 2.99 s | "invalid_output" → **repaired by the same provider** |
| function_calling | before | **16 / 20** | 1.82 s | "blocked" → **the template** (looks fast: it gave up) |
| function_calling | after | **20 / 20** | 2.89 s | repaired; about +1.07 s for those 4 |

**Lesson:** not every optimisation makes things faster. Here the "before" p95 looked
*better* (1.82 s), only because it gave up on 20 % of the requests. Always check **how many
answers were good** next to the latency. A fast wrong answer is not an improvement.

---

#### What P9 part 1 adds up to (on the mock)

| Path | Before | After (flags on) |
|---|---:|---:|
| LangGraph start, 5 candidates | 9.34 s | **1.90 s** |
| First chain call after a restart | 3.5–4.3 s | **1.85 s** |
| Explain during a primary outage | 9.23 s | **4.42 s** |
| Broken JSON, function_calling mode | 4 of 20 templates | **0 templates** |

**What we did *not* touch:** the time the model itself takes (TTFT + decode = 98 % of a
normal call). That part is P8 (our own GPU) and O5 (fewer output tokens).

**Files** (one group per flag, so each can be its own commit):

- O1: `app/ai/llm/provider.py`, `app/ai/chains/base.py` (lazy fallback, `warm_up`),
  `app/main.py`, `tests/unit/conftest.py` (clear the cache between tests), `hpc/t2/cold_start.py`.
- O2: `app/ai/parallel.py`, `app/services/match_explanation.py`, `app/ai/agents/nodes.py`,
  `app/services/campaign_match_workflow.py`.
- O3: `app/ai/chains/base.py` (`Budget`).
- O7: `app/ai/llm/structured.py`.
- All: `app/core/config.py` (the 4 settings),
  `backend/tests/unit/test_hpc_p9_optimisations.py` (25 tests), `hpc/t2/scenarios.py`
  (`--set`, `--item`, `--method`, `chain_broken_json`), `hpc/t2/tests/test_mock_llm.py`.

---

### Step P9 part 2a · O6: fewer trips to the database, and remembering searches (29 Nov)

**The problem (from P0, finding 6).** Before the model sees a question, RAG finds the best
document pieces ("chunks"). The search does three things: E5 turns the question into a
vector, then two searches run (one by meaning, one by keywords), and the two lists are fused
(RRF). In code that was **5 separate messages to the database**: 2 settings, the vector search,
the keyword search, then "give me the text of the winners".

Each message is a **round trip** (RTT): the question travels to the database and the answer
comes back. On the laptop that takes about 0.1 ms, so nobody notices. Our real database
(Supabase) is in the cloud, where one round trip is typically **10–50 ms**. 5 trips × 20 ms
= 100 ms of pure waiting before any work is done.

**Analogy:** a waiter who walks to the kitchen five times for one table's order, compared
with one who writes the whole order down and goes once.

**Two flags (both off by default):**

| Flag | What it does |
|---|---|
| `RAG_FUSED_SQL=1` | Both searches and the winners' text in **one** SQL statement (2 round trips instead of 5). |
| `RAG_RETRIEVAL_CACHE=1` | Remember the result for (question, scope, **corpus version**). Asking again skips the E5 encoder and both searches. |

**How the fused SQL stays exactly the same.** The new SQL uses the same `ORDER BY` and
`LIMIT` as the old queries, so the two candidate lists come out the same. The SQL also
repeats the RRF ranking, but **only to decide which rows carry their text**. Python still
does the real fusion with the same `rrf_fuse` as before. If the SQL ever ranked differently
and left a winner's text out, Python loads that chunk the old way. So the answer can never
depend on the SQL's ranking.

**How the cache knows when to forget.** The key includes a **corpus version**: one small query
that fingerprints the documents this person can see (ids + `updated_at`). Uploading,
re-ingesting or deleting a document changes the fingerprint, and so does a creator getting a
new campaign link. The old entry is then simply never asked for again. Two more rules:
- A search done without the E5 encoder (keyword-only fallback) is **not** stored, so it
  doesn't keep returning worse results once the encoder is back.
- The question is normalised for **spaces only, not upper/lower case**. E5 is
  case-sensitive, so "Price" and "price" can find different chunks, and treating them as the
  same would break "identical results".

**How we measured (`hpc/t2/rag_db_bench.py`).**
- **Where:** a throwaway schema on the local test Postgres (`bb-itest-pk`, pgvector 0.8),
  dropped at the end. It never touches Supabase or the LOCAL COPY.
- **Data:** 5 invented brands × 8 sheets × 25 chunks = 1,000 chunks, embedded with the real
  E5 model.
- **Searches:** 30 different questions × 3 = 90 searches per path.
- **Faking the cloud:** a small proxy delays every network packet to imitate a database
  20 ms away (RTT 0 = direct).

| RTT | Path | SQL statements | p50 | p95 | of which E5 | DB + rest | Same chunks |
|---:|---|---:|---:|---:|---:|---:|---:|
| 0 (laptop) | classic | 5 | 19.1 ms | 24.5 ms | 15.2 ms | 4.3 ms | 30 / 30 |
| 0 | fused | 2 | 20.0 ms | 25.6 ms | 15.4 ms | 4.7 ms | 30 / 30 |
| 0 | cache miss | 3 | 22.2 ms | 29.3 ms | 15.4 ms | 6.3 ms | 30 / 30 |
| 0 | cache **hit** | 1 | **0.7 ms** | 1.4 ms | 0 | 0.7 ms | 30 / 30 |
| 1 ms | classic | 5 | 34.3 ms | 42.5 ms | 17.2 ms | 17.5 ms | 30 / 30 |
| 1 ms | fused | 2 | 26.7 ms | 31.9 ms | 16.6 ms | 10.0 ms | 30 / 30 |
| 1 ms | cache **hit** | 1 | 3.9 ms | 6.4 ms | 0 | 3.9 ms | 30 / 30 |
| 20 ms (cloud) | classic | 5 | 183.8 ms | 199.9 ms | 27.9 ms | 156.6 ms | 30 / 30 |
| 20 ms | fused | 2 | **110.3 ms** | 119.4 ms | 28.2 ms | 81.5 ms | 30 / 30 |
| 20 ms | cache miss | 3 | 136.7 ms | 145.9 ms | 28.9 ms | 107.3 ms | 30 / 30 |
| 20 ms | cache **hit** | 1 | **50.7 ms** | 53.3 ms | 0 | 50.7 ms | 30 / 30 |

**What this tells us:**
1. **On the laptop, the fused SQL wins nothing** (4.3 vs 4.7 ms of DB time). The local
   database is so close that round trips cost almost nothing. There, **E5 is 80 % of the
   search** (15 of 19 ms).
2. **20 ms away, round trips are everything.** The DB part was 157 ms for 5 statements plus
   BEGIN and ROLLBACK, i.e. about 7–8 trips × 20 ms. Fused needs about 4 trips: **157 → 82 ms**,
   so the whole search goes **184 → 110 ms (−40 %)**. The improvement grows with the distance
   to the database. This is why the laptop alone cannot judge this optimisation.
3. **A cache hit skips E5 and both searches.** On the laptop that's 19 → 0.7 ms (27×). In the
   cloud it's 184 → 51 ms: the corpus-version query is still one round trip.
4. **A cache miss costs one extra trip** (the version check): 110 → 137 ms at 20 ms RTT. The
   cache only pays off if **more than about 30 % of questions repeat** in the same scope
   within 10 minutes. Common FAQ-style questions ("what's the hashtag?") may; one-off
   questions won't. That's why it is a separate flag.
5. **The model call (about 1.9 s on the mock) is still 10–20× bigger than all of this.** O6
   matters for "search only" answers and for the cloud database, not for the LLM wait. If
   the whole answer was asked before, the existing answer cache already skipped the model,
   and with the retrieval cache it now also skips the search.

**An honest measurement note.** At RTT 20 ms, E5 itself got slower (15 → 28 ms). The proxy
runs as a thread in the same Python process and competes with E5 for the CPU. That's a flaw
in the test set-up, not in the database. It shows up in all four paths equally, so the
comparison between paths is still fair.

**A bug the tests caught.** The first version still ran the separate keyword query *after*
the fused one: correct results, but double the work. A unit test that counts repository
calls caught it before any measurement.

**A real-database surprise (ties).** With artificial test vectors, several chunks had
*exactly* the same distance at the `LIMIT` boundary. Postgres may then keep any of them, and
the old and new SQL happened to keep different ones. Both answers are correct, and the old
code wasn't stable here either. Real E5 vectors almost never tie exactly (30 / 30
identical above). The PostgreSQL test now accepts a difference **only** among rows with
exactly the boundary score, and checks everything else exactly.

**Checks:**
- **Flags off:** 1,603 backend unit tests pass, plus 10 new O6 tests (fake repository) and 7
  PostgreSQL tests (`tests/integration/test_rag_fused_pg.py`). The PostgreSQL tests compare
  42 searches per setting with real vectors, ties and empty keyword queries, and check that
  the corpus version follows uploads, re-ingests and other brands.
- **Flags on:** all 20 PostgreSQL RAG and knowledge tests still pass, including the API
  tests where documents change between questions. The only unit tests that fail with the
  flags on are the ones pinned to the old call order or using fake repositories without
  the new methods.

**Files (O6):** `app/repositories/chunk_search_repo.py` (`fused_candidates`,
`corpus_version`), `app/services/retrieval.py`, `app/services/ttl_cache.py` (moved out of
`knowledge_answer.py` and now locked for threads; still importable from the old place),
`app/services/knowledge_answer.py` (two timing names), `app/core/config.py`,
`tests/unit/test_hpc_p9_o6.py`, `tests/integration/test_rag_fused_pg.py`,
`hpc/t2/rag_db_bench.py`.

---

### Step P9 part 2b · O4: choosing the JSON method instead of discovering it (1 Dec)

**The problem.** Every structured call asks for `response_format: json_schema` first. An
endpoint that doesn't support it (some Groq models, some OpenAI-compatible servers) answers
400. Only then does our code switch to `function_calling`, and it remembers the switch, but
only **inside that process**. Every new API worker, nightly job and restarted container pays
one rejected call again: a full round trip to the provider for nothing. And when an endpoint
*should* support json_schema but suddenly rejects it, we switch silently, so nobody notices.

**What we built (flag `AI_STRUCTURED_MODE`, default `auto` = no change):**
- `auto`: today's behaviour (try json_schema, switch once if rejected).
- `json_schema` or `function_calling`: one fixed method for every endpoint.
- Per endpoint (host or provider), e.g. `127.0.0.1=json_schema,api.groq.com=function_calling`.
  Endpoints not listed stay `auto`. The chains' fallback provider is matched on its own host,
  so primary and fallback can differ.
- A fixed method has **no fallback**. If a fixed `json_schema` is rejected, the call fails with
  a warning in the log, instead of quietly changing behaviour (function_calling handles broken
  JSON differently, finding G2).
- A typo (`=xml`) stops the app at startup, not on the first AI call.
- The O7 repair retry works the same in every mode.

**Measured** (scenarios.py, mock LLM through the real OpenAI client, 20 runs each;
`hpc/results.csv`, item O4):

| Scenario | `auto` p50 / p95 | fixed p50 / p95 | Calls per request |
|---|---:|---:|---|
| fresh process, endpoint rejects json_schema in 300 ms | 2,123 / 2,661 ms | **1,807 / 1,817 ms** | 2 → **1** |
| endpoint supports json_schema (vLLM, Gemini) | 1,849 / 1,944 ms | 1,848 / 1,866 ms | 1 → 1 |

- **−315 ms per fresh process** on an endpoint without json_schema: exactly the rejected
  round trip, which we set to 300 ms, a typical India → US provider trip. A real provider's
  saving is one real round trip, whatever that is.
- **No change** on an endpoint that supports json_schema. Fixing the method there buys
  *predictability*, not speed.
- The new tests (21 unit, 3 through the real SDK) check the same answers in every mode, the
  call counts, the warning, and that the fallback gets its own setting.

**What P8 adds (A7, our own vLLM).** On Qwen2.5-3B, guided `json_schema` was valid 29 / 30
times. JSON asked for in the prompt was valid 30 / 30 and 1 s faster on average. The one
guided failure ran to the token limit. So for vLLM:
- `json_schema` works and is the right fixed method (with `--guided-decoding-backend guidance`).
- Guided decoding is *not* what makes the JSON valid on this model. A "schema in the prompt
  + Pydantic + repair" mode would be as reliable here; that is a future option, not built.
- Whatever the mode, the real risk is answers that never finish. `max_tokens` belongs to O5.

**Recommended setting** (not switched on anywhere; a deployment decision):
`AI_STRUCTURED_MODE=json_schema` for Gemini and our vLLM. Add `<groq host>=function_calling`
only if the logs show `llm.structured json_schema rejected` for the Groq fallback model.

**Lesson:** "auto-detect and remember" is cheap in one long-running process and expensive
across many short-lived ones. Configuration that is known in advance should be configured,
not rediscovered.

### Step P9 part 2c · O5: the prompt diet and a token cap per prompt (1 Dec)

**The plan asked for three things:** count the tokens in each part of every prompt, put the
static text first (so a prefix cache can reuse it), and cap `max_tokens` per chain at the
measured p99 reply length + 20 %.

**1 · Tokens per prompt section** (`hpc/t2/prompt_tokens.py`, Qwen2.5's own tokenizer, the same
revision we served on Kaggle). Our counts match vLLM's `prompt_tokens` **exactly** for all
four prompts, so the split below is real, not an estimate.

| Prompt | System (static) | User (this request) | Template | Total | Static prefix | Schema (`response_format`) |
|---|---:|---:|---:|---:|---:|---:|
| RAG answer | 296 | 146 | 13 | 455 | **66 %** | 176 |
| Explain match | 281 | 299 | 13 | 593 | 48 % | 82 |
| Brief parser | 489 | 93 | 13 | 595 | **83 %** | **904** |
| Agreement | 207 | 110 | 13 | 330 | 64 % | 52 |

- **Half to four fifths of every prompt is the same text every time.** That is what a prefix
  cache saves (it couldn't be measured on the T4, A4).
- **The brief parser's JSON schema (904 tokens) is bigger than its whole prompt.** On vLLM the
  schema steers decoding and costs no prompt tokens. A provider that pastes the schema into the
  prompt would add 150 % to this request. Worth checking on the provider bill.
- Input tokens are not where the time goes anyway. Prefill reads all 600 tokens in about
  0.3–0.5 s (TTFT, P8); decoding 300 tokens takes about 12 s on the T4.

**2 · Static text first: already done.** Every prompt builder sends one system message with the
fixed rules first, and the request's data after it. A new test builds each prompt with two
different inputs and checks that the system message is byte-identical and contains none of
the input. Nothing had to move.

**3 · A cap per prompt (flag `AI_MAX_TOKENS_BY_PROMPT`, default empty = no change).** Today
every chain may write 1,200 tokens and RAG 400. The reply lengths we measured on Kaggle (Qwen
2.5-3B; replies cut at the limit are left out, because they are failures, not lengths):

| Prompt | Replies | p50 | p95 | p99 | max | Ran to the limit | Cap |
|---|---:|---:|---:|---:|---:|---:|---:|
| RAG answer (`knowledge_answer_v1`) | 280 | 41 | 64 | 75 | 87 | 0 | **224** |
| Explain (`explain_match_v1`) | 108 | 29 | 37 | 51 | 55 | 0 | **160** |
| Brief parser (`campaign_parser_v1`) | 57 | 297 | 322 | 411 | 458 | **24** | **512** |
| Agreement (`agreement_draft_v1`) | 71 | 100 | 120 | 120 | 120 | 0 | none |

**The rule, and why it is not just "p99 + 20 %":**
- p99 × 1.2 alone would give RAG 96 tokens. But the prompt allows **120 words** (about 210
  tokens with the JSON and citations). Our Qwen model wrote short answers; a wordier production
  model would be cut off mid-sentence.
- So the cap is **max(p99 × 1.2, what the prompt allows)**, rounded up to a multiple of 32.
- **The agreement gets no fixed cap.** It rewrites every input clause, so a longer agreement
  needs a longer reply.
- **The proposal draft keeps its default.** It was not in the Kaggle prompt set, so there is no
  measurement to base a cap on.

**Measured** (scenarios.py, mock LLM, 20 requests each, O7 repair on, chain timeout 60 s so a
runaway is not cut off by the timeout first; `hpc/results.csv`, item O5):

| Path | Before p50 / p95 | After p50 / p95 | All answered |
|---|---:|---:|---|
| RAG answer | 3,502 / 3,651 ms | 3,497 / 3,792 ms | 20 / 20 → 20 / 20 |
| Explain | 1,863 / 2,149 ms | 1,865 / 1,879 ms | 20 / 20 → 20 / 20 |
| Brief parser | 9,821 / 10,622 ms | 9,816 / 9,970 ms | 20 / 20 → 20 / 20 |
| Brief parser, **1 in 5 replies runs away** | 9,892 / **41,947 ms** | 9,846 / **23,527 ms** | 20 / 20 → 20 / 20 |

- **A normal reply doesn't change** (same p50, all answered). The cap is above every normal
  reply.
- **A runaway reply costs 57 % less:** that attempt takes 31.9 s → 13.8 s, the whole request
  41.9 s → 23.5 s (**p95 −44 %**). The mock gets a new `runaway` mode: the reply keeps going
  until `max_tokens`, like the brief prompt that hit 1,200 tokens 23 times on Kaggle.
- **On the T4** the same prompt would stop at 512 tokens × 41 ms ≈ 21 s instead of 1,200 × 41 ms
  ≈ 49 s.

**New finding (G3): a cut-off reply is never repaired.** When the reply hits `max_tokens`, the
OpenAI SDK raises `LengthFinishReasonError` instead of returning the broken JSON. Our code
calls that a plain "error", and the chain goes straight to the **fallback provider**. For a
model stuck in a loop that is the right move: asking the same model again would probably loop
again. But the logs should say "length", not "error". Left as is, and noted.

**A measurement mistake worth remembering.** The first "before" run overlapped with the full
unit-test suite running on the same laptop. Explain's p99 jumped from 1.9 s to 6.5 s, and one
brief took 35 ms per token instead of 26. Those rows were thrown away and both runs repeated
on an idle machine. **Never benchmark while something else is running.**

**Recommended setting** (not switched on anywhere):
`AI_MAX_TOKENS_BY_PROMPT=knowledge_answer_v1=224,explain_match_v1=160,campaign_parser_v1=512`.
Before switching it on, recompute the p99s from the production logs (`ai_execution_logs` has
the output tokens per prompt). The caps above come from a 3B model and synthetic prompts.

**Files (O5):** `app/core/config.py` (`ai_max_tokens_by_prompt`, `max_tokens_for`),
`app/ai/chains/base.py` (`run_chain(prompt=…)`), the four chain modules,
`app/services/knowledge_answer.py`, `app/services/knowledge_api.py`,
`tests/unit/test_hpc_p9_o5.py` (16 tests), `hpc/t2/prompt_tokens.py`,
`hpc/t2/plots/o5_tokens.json`, mock `runaway` mode, `scenarios.py` (`brief`, `brief_runaway`).

### The PDF report (1 Dec)

Everything above, as one document for readers outside the team:
[`pdf_report/HPC_Topic2_Report.pdf`](pdf_report/HPC_Topic2_Report.pdf), 21 pages, 15 charts (updated with O5).
- **Sections:** laptop and Kaggle hardware, software versions, experiment configuration, the
  metrics and derived metrics, the baseline profile, the scope, each optimisation before and
  after, the GPU experiments, one comparison table with % improvement and speed-up, problems
  faced, limitations, reproducibility, and every row of `hpc/results.csv`.
- **Rebuild:** `python hpc/t2/pdf_report/collect.py` reads the git-ignored traces and Kaggle
  zips into `data_snapshot.json` (committed). `build_report.py` (matplotlib + reportlab,
  `pdf_report/requirements.txt`) then makes the charts and the PDF from that snapshot.
- **New derived metric from the traces:** *LLM ÷ wall*, the overlap factor. Before O2 it was
  1.00 (one call at a time); after O2 it is 4.95 (five calls' worth of waiting in one second
  of wall time).

## Part 3 · Optimisation tracker (filled in during P9)

| Item | Flag | Before p95 | After p95 | Kept? | Why it helped / didn't |
|---|---|---|---|---|---|
| O1 | `AI_CLIENT_CACHE` | first call 3.5–4.3 s; 0.88 ms set-up per call | first call **1.85 s**; 0.10 ms | ✅ (flag) | the cost was the cold start, not the client: warm-up at startup + build the fallback only when needed. Warm calls: no visible change |
| O2 | `AI_PARALLEL_EXPLAIN_WORKERS` | LangGraph start 9.37 s | **1.91 s** (5.64 s if the provider allows 2 at once) | ✅ (flag) | the 5 explains were independent waits; DB work kept on the request thread, in order |
| O3 | `AI_CHAIN_TOTAL_BUDGET_SECONDS` | primary outage 9.38 s | **4.43 s** (budget 5 s) | ✅ (flag) | one deadline over SDK retries + fallback; the primary gets half when a fallback exists |
| O4 | `AI_STRUCTURED_MODE` | fresh process, json_schema rejected (300 ms): p50 2,123 ms, 2 calls | **1,807 ms, 1 call**; supported endpoint: 1,849 → 1,848 ms | ✅ (flag) | the probe call was paid once per process; a fixed method skips it and never switches silently. P8 A7: vLLM json_schema 29/30 valid (prompt-only 30/30) |
| O5 | `AI_MAX_TOKENS_BY_PROMPT` | brief with 1 in 5 runaway replies: p95 41.9 s (runaway attempt 31.9 s) | **23.5 s** (13.8 s); normal replies unchanged | ✅ (flag) | cap = max(p99 × 1.2, prompt's own limit); static text already first (48–83 % of each prompt); brief schema 904 tokens |
| O6 | `RAG_FUSED_SQL`, `RAG_RETRIEVAL_CACHE` | search at 20 ms RTT: 200 ms (5 statements) | fused **119 ms** (2); cache hit **53 ms** | ✅ (flags) | round trips, not SQL work: no gain on the laptop, −40 % against a database 20 ms away; cache only if > ~30 % of questions repeat |
| O7 (new, from P5) | `AI_REPAIR_INVALID_JSON` | function_calling: 16 / 20 AI answers | **20 / 20** (p95 1.82 → 2.89 s) | ✅ (flag) | broken JSON now gets the repair retry in both modes; "before" only looked faster because it gave up |

## Part 4 · Where the time still goes (gaps)

*Filled in from real measurements after P6. For now, see the P0 findings above.*
