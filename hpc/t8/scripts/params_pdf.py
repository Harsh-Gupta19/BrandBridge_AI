"""PDF reference of the Topic 8 test-bed parameters, with what each one means for the results.

    hpc/t8/.venv/bin/python hpc/t8/scripts/params_pdf.py hpc/t8/runs/<run_id> [out.pdf]

Values come from the run's parameters.json (scripts/capture_params.py); the interpretation text
is written here. Default output: hpc/t8/reports/1-Topic8 Parameters Reference.pdf.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

HERE = Path(__file__).resolve().parents[1]
INK, MUTED, RULE, HEAD_BG, NOTE_BG = (colors.HexColor(c) for c in
                                      ("#1f2933", "#52606d", "#cbd2d9", "#e4ebf2", "#fff6e0"))

ss = getSampleStyleSheet()
H1 = ParagraphStyle("H1", parent=ss["Heading1"], fontSize=17, leading=21, textColor=INK,
                    spaceBefore=4, spaceAfter=6)
H2 = ParagraphStyle("H2", parent=ss["Heading2"], fontSize=12.5, leading=16, textColor=INK,
                    spaceBefore=10, spaceAfter=4)
BODY = ParagraphStyle("B", parent=ss["BodyText"], fontSize=9.2, leading=12.6, textColor=INK,
                      alignment=TA_LEFT, spaceAfter=4)
SMALL = ParagraphStyle("S", parent=BODY, fontSize=8, leading=10.4, spaceAfter=0)
CELL = ParagraphStyle("C", parent=BODY, fontSize=7.8, leading=10, spaceAfter=0)
CELLB = ParagraphStyle("CB", parent=CELL, fontName="Helvetica-Bold")
CODE = ParagraphStyle("K", parent=CELL, fontName="Courier", fontSize=7.4, leading=9.4)
NOTE = ParagraphStyle("N", parent=BODY, backColor=NOTE_BG, borderPadding=(5, 6, 5, 6),
                      borderColor=colors.HexColor("#f0c36d"), borderWidth=0.6, spaceBefore=4,
                      spaceAfter=8)


def p(text, style=BODY):
    return Paragraph(text, style)


def table(rows, widths, header=True):
    data = [[c if not isinstance(c, str) else p(c, CELLB if (header and i == 0) else CELL)
             for c in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    style = [("GRID", (0, 0), (-1, -1), 0.4, RULE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), HEAD_BG))
    t.setStyle(TableStyle(style))
    return t


def code(v) -> Paragraph:
    s = json.dumps(v) if isinstance(v, (list, dict, bool)) or v is None else str(v)
    return p(s.replace("&", "&amp;").replace("<", "&lt;"), CODE)


W = A4[0] - 30 * mm
COLS4 = [W * .2, W * .15, W * .4, W * .25]


def param_table(rows):
    head = ["Parameter", "Value (this run)", "What it means", "Effect / which experiment"]
    return table([head] + [[f"<b>{a}</b>", code(b), c, d] for a, b, c, d in rows], COLS4)


def build(run_dir: Path, out: Path) -> None:
    global LEDGER_COLS
    P = json.loads((run_dir / "parameters.json").read_text())
    ledger = HERE / "parameters_ledger.csv"
    LEDGER_COLS = len(ledger.read_text().splitlines()[0].split(",")) if ledger.exists() else 0
    s, srv, db, enc, ld, hw = (P["settings"], P["server"], P["database"], P["encoder"],
                               P["load"], P.get("hardware") or {})
    pg, eng = db["postgres"], db["engine"]
    pool_total = eng["pool_size"] + eng["max_overflow"]
    story = []

    story += [p("BrandBridge AI - HPC Topic 8", ParagraphStyle("k", parent=SMALL, textColor=MUTED)),
              p("Test-bed parameters: reference and interpretation", H1),
              p(f"Values captured from run <font face='Courier'>{P['run_id']}</font> on "
                f"{P['captured_at'][:10]} (git {(P.get('git') or {}).get('sha', '')[:12]}, branch "
                f"{(P.get('git') or {}).get('branch', '')}). Prepared {datetime.now(UTC):%d %b %Y}.",
                SMALL), Spacer(1, 6)]

    story += [p("1. Why every parameter is recorded", H2), p(
        "Topic 8 claims that the API serves more users, faster, on the same hardware. A claim "
        "like that only holds if a before run and an after run differ in exactly one known "
        "thing. Each run therefore writes <b>parameters.json</b>: the settings the API actually "
        "resolved (including values read from the repo's <font face='Courier'>.env</font>), "
        "the database pool, the threadpool, the encoder, the load shape, library versions and "
        "hardware. Secrets are stored only as &lt;set&gt; or &lt;empty&gt;."), table([
            ["Artifact", "Where", "Use"],
            ["Full snapshot", "hpc/t8/runs/&lt;run_id&gt;/parameters.json",
             "Everything the API ran with; 109 app settings plus server, DB, encoder, load"],
            ["Ledger", "hpc/t8/parameters_ledger.csv",
             (f"One row per run, {LEDGER_COLS} columns of tunable parameters; E0 row vs final "
             "row = the parameter story of the report")],
            ["Diff", "python3 hpc/t8/params.py diff A B",
             "Lists every parameter that differs between two runs (old -&gt; new)"],
        ], [W * .17, W * .38, W * .45])]

    story += [p("2. Hardware and platform", H2), param_table([
        ("Machine", f"{hw.get('cpu')} / {hw.get('cores')} cores / {hw.get('mem_gb')} GB",
         "Where the API, Postgres, the mock LLM and Locust all run.",
         "Load generator shares the CPU with the API: heavy steps slightly understate capacity."),
        ("OS / arch", f"{hw.get('os')}", "Native arm64 (no Rosetta) for API and tools.",
         "Intel (Rosetta) builds run translated and slower; never mix them between runs."),
        ("Python", f"{srv['python']} ({srv['python_arch']})", "Interpreter of the API.",
         "GIL: CPU-bound work in one process cannot use more than one core at a time."),
        ("CPU limit", "none (all 8 cores)",
         "No Docker cgroup cap; the plan's target is Azure B1 = 1 vCPU, 1.75 GB.",
         ("Absolute req/s here are higher than B1. Compare before vs after on the same machine; "
         "re-run headline numbers with a 1-CPU cap if Docker is used.")),
    ])]

    story += [p("3. Process model (server)", H2), param_table([
        ("uvicorn workers", srv["uvicorn_workers"],
         "Number of API processes. Azure runs one (Dockerfile CMD).",
         ("E4: a 2nd worker doubles CPU parallelism for CPU-bound routes but loads a 2nd "
         "encoder (memory) and doubles DB connections.")),
        ("threadpool limit", srv["threadpool_limit"],
         "AnyIO's default limiter: at most 40 sync handlers run at once; request 41 waits.",
         ("E4: more threads only add context switches on 1 core; fewer threads queue earlier "
         "but protect the DB pool.")),
        ("handler style", srv["handlers"],
         ("Every endpoint is a plain <i>def</i>, so each request holds one thread for its "
         "whole duration, including DB waits and LLM calls."),
         "Long requests (generate, LLM chains) occupy threads and starve short ones."),
        ("uvloop / httptools", f"{srv['uvloop']} / {srv['httptools']}",
         "Fast event loop and HTTP parser are installed and used.",
         "Not a bottleneck; recorded so a missing package cannot silently slow a run."),
    ])]

    story += [p("4. Database pool and Postgres", H2), param_table([
        ("pool_size", eng["pool_size"], "Connections SQLAlchemy keeps open.",
         "E4 tunes it. Too small -&gt; requests wait for a connection."),
        ("max_overflow", eng["max_overflow"],
         "Extra connections opened under load, closed afterwards.",
         f"Total ceiling = {pool_total} connections for {srv['threadpool_limit']} threads."),
        ("pool_timeout", f"{eng['pool_timeout']} s",
         "How long a request waits for a free connection before failing.",
         "Requests that wait this long return 500 (QueuePool limit ... timed out)."),
        ("pool_pre_ping", eng["pool_pre_ping"], "Checks a connection before use.",
         "One extra round trip per checkout; safe default, small cost."),
        ("prepared statements", eng["prepared_statements"],
         "psycopg may prepare repeated queries (off only behind a transaction pooler).",
         "Kept on locally; Supabase's session pooler also allows them."),
        ("PERF_DB_DELAY_MS", f"{db['perf_db_delay_ms']} ms",
         ("Sleep added before every SQL statement so the local DB behaves like a remote one "
         "(Supabase round trip)."),
         ("Makes N+1 query patterns visible: 100 queries x 30 ms = 3 s. E5 is measured "
         "against this.")),
        ("Postgres", pg["server_version"], ("Local server; data = snapshot bb_t8 at "
         f"{db.get('alembic_head')}, cloned fresh for every run."),
         "Every run starts from identical data (data manifest hash in the ledger)."),
        ("max_connections", pg["max_connections"], "Server-side connection limit.",
         f"Not reached ({pool_total} per worker); relevant only with many workers."),
        ("shared_buffers / work_mem", f"{pg['shared_buffers']} / {pg['work_mem']}",
         "Postgres cache and per-sort memory (defaults).",
         "Small but the whole DB (525 MB) fits the OS cache; sorts above 4 MB spill to disk."),
        ("jit / parallel workers", f"{pg['jit']} / {pg['max_parallel_workers_per_gather']}",
         "JIT compilation and parallel scans per query.",
         "Can add ms to short queries; left at defaults and recorded."),
    ])]
    story.append(p(
        f"<b>Interpretation.</b> {srv['threadpool_limit']} threads can ask for a connection but "
        f"only {pool_total} exist. Beyond about {pool_total} concurrent requests the extra "
        "ones queue inside SQLAlchemy, and after "
        f"{eng['pool_timeout']:.0f} s they fail. This is the root cause of every 5xx seen in "
        "E0's 64-user runs (still the 5xx source after E5). E4b tested capping the threadpool at "
        "the pool (15 = 15): it deadlocked at 64 users (5xx 0.2 % -&gt; 54 %), because the sign-in "
        "dependency holds a connection while the endpoint waits for a second thread. Keep the "
        "threads above the connections. E4c (PERF_RELEASE_AUTH_CONNECTION) releases that "
        "connection: with 40 threads the 64-user pool time-outs disappear.", NOTE))

    story += [p("5. Search encoder", H2), param_table([
        ("backend", enc.get("backend"), "PyTorch + sentence-transformers.",
         "E3 replaces it with ONNX int8 (no torch): less memory, smaller image."),
        ("model / revision", f"{enc['name']} @ {enc['revision_pinned'][:8]}",
         "Pinned E5-small embedding model; the app refuses any other revision.",
         "Same revision in every run, so quality gates compare like with like."),
        ("device", enc.get("device"),
         "sentence-transformers picks the Apple GPU (MPS) automatically on this Mac.",
         ("<b>Azure B1 is CPU only.</b> Encode times here are optimistic; E2/E3 benchmarks "
         "should force CPU to be representative.")),
        ("torch threads", enc.get("torch_threads"),
         "EMBED_THREADS=auto = cores - 1.",
         ("On 1 vCPU this becomes 1; with 7 threads here, encoding competes with request "
         "threads for CPU.")),
    ])]

    story += [p("6. Load shape (Locust)", H2), param_table([
        ("steps (users)", ld["steps"], "Mixed load steps up through these user counts.",
         "Doubling steps show where latency bends (the knee)."),
        ("warm-up / per step", f"{ld['warmup_s']} s / {ld['step_s']} s",
         "1 user for the warm-up, then 3 minutes per step.",
         "Warm-up excluded from results (first requests load the encoder and caches)."),
        ("think time", f"{ld['think_time_s']} s",
         "Pause between a user's actions.", ("Offered load ~ users / 2 s; 64 users ~ 32 req/s "
         "if the API kept up.")),
        ("seed", ld["seed"], "Fixed random seed for task order and queries.",
         "Repeat runs replay the same mix, so differences come from the change."),
        ("fixtures", f"sha {str(ld.get('fixtures_sha256'))[:12]}",
         ("46 brands / 47 campaigns / 200 creators / 200 queries from the local snapshot "
         "(ids only)."), "Same accounts and queries in every run."),
        ("mock LLM delay", f"{P['mock_llm']['delay_s']} s",
         "Fake OpenAI-compatible model: fixed latency, valid JSON.",
         "AI routes measure our overhead plus a constant 1.85 s, never a real provider."),
        ("repeats", f"{ld['repeats']} (headline {ld['headline_repeats']})",
         "Planned repeats per scenario for final numbers.",
         "E0, E1 + E2 and E5 mixed loads all have 3 repeats (mean with min-max)."),
    ])]

    flags = P["flags"]
    story += [p("7. Feature flags", H2), param_table(
        [(k, v, {"MATCHING_V2_ENABLED": "Matching v3.1 paths: stored matches, pair engine, "
                                         "E01-E05, B11/B12/B16.",
                 "AI_CHAINS_ENABLED": "LangChain explain / draft / brief chains (mock LLM).",
                 "RAG_ENABLED": "Ask-your-documents API (encoder + retrieval + mock LLM).",
                 "CONTENT_ANALYSIS_ENABLED": "Content insights and status polling."}.get(k, ""),
          "Varied off vs on in E0 and E1 + E2; on for E5 (the path it changes)."
          if k == "MATCHING_V2_ENABLED" else "Fixed on in every run.")
         for k, v in flags.items() if not k.startswith("PERF_")])]
    story.append(p(
        "<b>Interpretation.</b> With MATCHING_V2 off, the matching routes (discover, "
        "exclusions, generate, explain) return early with little work, so their latency is "
        "tiny. Only the flag-on run measures their real cost; compare flag-on before vs "
        "flag-on after for E5, E8 and E10.", NOTE))

    tuning = [
        ("db_pool_size / db_max_overflow / db_pool_timeout_seconds",
         f"{s['db_pool_size']} / {s['db_max_overflow']} / {s['db_pool_timeout_seconds']}",
         "Settings behind section 4.", "E4"),
        ("embed_threads", s["embed_threads"], "None = auto (cores - 1).", "E2, E3"),
        ("search_semantic_floor", s.get("search_semantic_floor"),
         "Minimum similarity for a semantic search hit.", "Quality gate for E1-E3"),
        ("rag_top_k / rag_candidates", f"{s.get('rag_top_k')} / {s.get('rag_candidates')}",
         "Chunks returned / candidates per retrieval list.", "Knowledge route cost"),
        ("rag_llm_timeout_seconds / rag_llm_max_retries",
         f"{s.get('rag_llm_timeout_seconds')} / {s.get('rag_llm_max_retries')}",
         "Deadline for an interactive answer before falling back to extractive.",
         "Caps knowledge p95 near 5 s"),
        ("rag_llm_concurrency", s.get("rag_llm_concurrency"),
         "Simultaneous LLM answers allowed in-process.", "Knowledge queueing"),
        ("llm_timeout_seconds / llm_max_retries",
         f"{s.get('llm_timeout_seconds')} / {s.get('llm_max_retries')}",
         "Main LLM client deadline and retries.", "AI routes"),
        ("ai_chain_timeout_seconds / ai_chain_max_retries",
         f"{s.get('ai_chain_timeout_seconds')} / {s.get('ai_chain_max_retries')}",
         "LangChain chain deadline and retries.", "AI routes"),
        ("ai_explanation_cache_seconds", s.get("ai_explanation_cache_seconds"),
         "How long an explanation is reused.", "Repeat explain calls skip the LLM"),
        ("recommendation_top_n / top_k",
         f"{s.get('recommendation_top_n')} / {s.get('recommendation_top_k')}",
         "Candidates scored / returned for recommendations.", "Work per discover call"),
        ("creator_side_gate", s.get("creator_side_gate"),
         "Minimum creator-side fit for Opportunities.", "Quality gate for E5"),
        ("matching_generate_timeout_seconds", s.get("matching_generate_timeout_seconds"),
         "How long the D08 confirm waits for generation.", "E10"),
        ("matching_store_per_campaign / per_creator",
         f"{s.get('matching_store_per_campaign')} / {s.get('matching_store_per_creator')}",
         "Rows stored per run.", "Rows read per discover / opportunities call"),
        ("matching_live_cache_seconds", s.get("matching_live_cache_seconds"),
         "Reuse of live pair answers.", "Exclusions and E04 repeats"),
        ("access_token_expire_minutes", s.get("access_token_expire_minutes"),
         "Token lifetime in the test bed (240 so tokens last a whole run).",
         "Avoids re-login traffic distorting results"),
    ]
    # ---- settings added by the experiments: value per experiment, this run's value, result
    perf = [
        ("perf_search_corpus_cache", "false", "true", "false", "true", "true",
         "Keep the search corpus (documents, vector matrix, keyword tokens) in memory.",
         "E1: search p95 at 16 users 9.54 s -&gt; 170 ms; SQL/search 10 -&gt; 2"),
        ("perf_search_corpus_ttl_s", "60", "60", "60", "60", "60",
         "Max age of a cached corpus; saves in the same process invalidate at once.",
         "A save in another process shows in search within 60 s"),
        ("perf_shared_encoder", "false", "false", "true", "true", "true",
         "One encoder per process for search, search refresh and RAG.",
         "E2: peak memory 1834 -&gt; 1488 MB (gate &gt;= 300 MB met)"),
        ("perf_query_cache_size", "(512)", "(512)", "512", "512", "512",
         "Query vectors kept in an LRU (only with the shared encoder).",
         "Repeated queries skip the encode"),
        ("perf_opportunities_batch", "false", "false", "false", "false", "true",
         "Opportunities loads requirements and brands in one query each (no N+1).",
         "E5: Opportunities p95 at 8 users 3.34 s -&gt; 741 ms; SQL 82.7 -&gt; 16.4"),
        ("perf_threadpool_limit", "(40)", "(40)", "(40)", "(40)", "(40)",
         "Sync handlers running at once per process (unset = AnyIO's 40). E4b tried 15.",
         "E4b: 15 deadlocks at 64 users (5xx 54 %); not kept"),
        ("perf_release_auth_connection", "false", "false", "false", "false", "false",
         "Sign-in check returns its DB connection before the endpoint waits for a thread.",
         "E4c, 40 threads: 64 users 8.6 -&gt; 11.7 req/s, p95 19.5 -&gt; 8.9 s, 5xx 0.2 -&gt; 0 %; "
         "kept. With 15 threads: 5xx 54 -&gt; 1.4 %"),
        ("perf_excl_once", "false", "false", "false", "false", "false",
         "Exclusions suggestions: one score_campaign call per campaign, not one per rule.",
         "E8: identical on 47/47 campaigns; calls 144 -&gt; 47, SQL 54 -&gt; 21; cold p95 at "
         "1 user 4.58 -&gt; 3.04 s; capacity unchanged (CPU-bound); kept"),
        ("uvicorn workers (CLI)", "1", "1", "1", "1", "1",
         "API processes behind one port. E4a tried 2 and 4.",
         "E4a: peak 11.2 -&gt; 19.7 / 24.5 req/s (1.75x / 2.18x, lower bounds); "
         "2.6 / 3.4 GB RSS, over B1"),
    ]
    story += [PageBreak(), p("8. Settings changed by the experiments (E0 to E5, E4, E8)", H2), p(
        "Each change is new code behind a setting that is off by default, so before and after "
        "run from the same commit and params.py diff shows exactly which setting changed; "
        "(512) = set but unused, the LRU exists only with the shared encoder; (40) = unset, "
        "AnyIO's default. E4 runs the E1 E2 E5 column on 1, 2 or 4 workers and with 15 "
        "threads, one change per variant, against a 1-worker control on the same commit. "
        f"The column 'This run' is the value captured in {P['run_id']}.", SMALL), table(
        [["Setting", "E0", "E1", "E2", "E1 E2", "E1 E2 E5", "This run", "Meaning",
          "Result after the change"]]
        + [[f"<b>{n}</b>", a, b, c, d, e,
            code(P["server"]["uvicorn_workers"] if n.startswith("uvicorn") else
                 ("(40)" if n == "perf_threadpool_limit" and s.get(n) is None
                  else s.get(n, "&lt;absent&gt;"))), m, r]
           for n, a, b, c, d, e, m, r in perf],
        [W * .25, W * .055, W * .055, W * .055, W * .055, W * .06, W * .06, W * .19, W * .21])]
    story.append(p(
        "<b>Interpretation.</b> Whole application (mixed load, MATCHING_V2 on, 3 repeats): peak "
        "5.7 req/s at E0 -&gt; 8.6 after E1 + E2 -&gt; 10.4 after E5; goodput 0.94 -&gt; 2.33 "
        "-&gt; 3.10 req/s. With MATCHING_V2 off E1 + E2 took the peak from 7.4 to 32.7 req/s. "
        "After E5 the single API process is CPU-bound at 32 users (84 % of one core). E4 (same "
        "code, 1-worker control 11.2 req/s after the merge of main): 2 workers 1.75x, 4 workers "
        "2.18x (lower bounds, peaks at 64 users), weak-scaling efficiency 94-103 %, Karp-Flatt "
        "0.14 -&gt; 0.28; more workers exceed B1's 1.75 GB, so B1 stays at 1 worker and 40 "
        "threads, with the sign-in connection released (E4c: 64-user throughput +36 %). E8 "
        "(one scoring call per campaign for the exclusions suggestions) keeps the output and "
        "speeds the cold computation at low load, not the capacity. Final, same code, 1 worker: "
        "no change vs all kept changes, peak 6.5 -&gt; 11.6 req/s (1.78x), peak goodput 1.0 "
        "-&gt; 4.3 req/s (4.1x), 64-user p95 39.5 -&gt; 9.2 s, 5xx 4.2 -&gt; 0 %; cost per "
        "million requests on B1 at the goodput peak about $4.79 -&gt; $1.17.",
        NOTE))

    story += [p("9. Other application tuning settings (unchanged so far)", H2), table(
        [["Setting", "Value", "Meaning", "Affects"]]
        + [[f"<b>{a}</b>", code(b), c, d] for a, b, c, d in tuning],
        [W * .3, W * .12, W * .36, W * .22])]

    story += [PageBreak(), p("10. Known confounds (state these in the report)", H2), table([
        ["Confound", "Effect on numbers", "Mitigation"],
        ["Encoder on MPS (Apple GPU), not CPU", "Search and knowledge encode faster than on B1",
         "Force CPU for E2/E3 benchmarks; state device per run (ledger column encoder_device)"],
        ["No 1-CPU cap; Locust on the same machine",
         "Higher absolute capacity than B1; Locust steals some CPU at 64 users",
         "Compare relative change on the same machine; optional Docker run with --cpus=1"],
        ["DB latency emulated by a 30 ms sleep",
         "Models network round trips, not server load on Supabase", "Same delay in every run"],
        ["Repo .env feeds settings not set by the run",
         "Editing .env can change a run silently",
         "parameters.json captures resolved values; diff before comparing runs"],
        ["Mock LLM at a constant 1.85 s",
         "AI-route latency is ours + constant; no provider variance",
         "Intentional: isolates app overhead"],
        ["Run-to-run variance", "Small differences can be noise",
         "3 repeats per mixed scenario; a change counts only outside the min-max spread"],
    ], [W * .3, W * .35, W * .35])]

    story += [p("11. Which experiment changes which parameter", H2), table([
        ["Experiment", "Parameters it changes", "Must stay fixed"],
        ["E4 process model (done)", ("uvicorn workers 1 / 2 / 4; PERF_THREADPOOL_LIMIT 15 "
         "(deadlocks, not kept); PERF_RELEASE_AUTH_CONNECTION (E4c, kept)"), "Data, load shape, flags, encoder; 1-worker control re-run "
         "on the same commit"],
        ["E8 exclusions (done)", ("PERF_EXCL_ONCE; MATCHING_SUGGESTIONS_CACHE_SECONDS=0 only "
         "in the exclusions ramp"), "Everything else; 47/47 identical suggestions"],
        ["E1/E2 search (done)", ("PERF_SEARCH_CORPUS_CACHE, PERF_SEARCH_CORPUS_TTL_S, "
         "PERF_SHARED_ENCODER, PERF_QUERY_CACHE_SIZE"),
         "Encoder revision, semantic floor; 800/800 identical top 10"],
        ["E5 Opportunities N+1 (done)", ("PERF_OPPORTUNITIES_BATCH; SQL per request "
         "82.7 -&gt; 16.4 in the API"), "Everything else; 200/200 identical responses"],
        ["E3 ONNX int8 (not done)", "encoder_backend torch -&gt; onnx_int8, encoder_device "
         "-&gt; cpu", "Revision; recall@5 within 0.005"],
        ["E10 generate async (not done)", "background job flag", "Same stored rows"],
    ], [W * .22, W * .48, W * .3])]

    story += [p("12. Reading a parameter change in the final report", H2), p(
        "For each kept change, show one line from <font face='Courier'>params.py diff "
        "&lt;E0 run&gt; &lt;after run&gt;</font> next to its metric change, for example: "
        "<font face='Courier'>database.engine.pool_size: 5 -&gt; 20</font> with p95 at 64 "
        "users and 5xx rate before and after. A run whose diff shows more than the intended "
        "change (for example a different .env value or git SHA with code changes) must not be "
        "used as evidence for that change."),
        KeepTogether([p("Library versions in this run", H2), table(
            [["Package", "Version", "Package", "Version"]]
            + [[a, code(b), c, code(d)] for (a, b), (c, d) in zip(
                list(P["versions"].items())[0::2], list(P["versions"].items())[1::2],
                strict=False)], [W * .28, W * .22, W * .28, W * .22])])]

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(15 * mm, 10 * mm, "BrandBridge AI - HPC Topic 8 - parameters reference")
        canvas.drawRightString(A4[0] - 15 * mm, 10 * mm, f"page {doc.page}")
        canvas.restoreState()

    out.parent.mkdir(parents=True, exist_ok=True)
    SimpleDocTemplate(str(out), pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                      topMargin=14 * mm, bottomMargin=16 * mm,
                      title="Topic 8 test-bed parameters", author="BrandBridge AI team"
                      ).build(story, onFirstPage=footer, onLaterPages=footer)
    print(out)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    target = Path(sys.argv[2]) if len(sys.argv) > 2 else (
        HERE / "reports" / "1-Topic8 Parameters Reference.pdf")
    build(Path(sys.argv[1]).resolve(), target)
