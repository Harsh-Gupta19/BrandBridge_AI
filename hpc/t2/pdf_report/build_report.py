"""Build the HPC Topic 2 PDF report from ``data_snapshot.json`` (made by ``collect.py``).

    python -m venv /tmp/pdfenv && /tmp/pdfenv/bin/pip install -r hpc/t2/pdf_report/requirements.txt
    /tmp/pdfenv/bin/python hpc/t2/pdf_report/build_report.py

Writes ``hpc/t2/pdf_report/HPC_Topic2_Report.pdf`` and its charts in ``hpc/t2/pdf_report/fig/``.
Every number comes from the snapshot (step traces, ``hpc/results.csv``, the Kaggle zips) or is
quoted from the measurements recorded in ``hpc/t2/LEARNING_REPORT.md``.
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    CondPageBreak,
    Image,
    KeepTogether,
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import charts  # noqa: E402

HERE = Path(__file__).resolve().parent
FIG = HERE / "fig"
OUT = HERE / "HPC_Topic2_Report.pdf"
SNAPSHOT = json.loads((HERE / "data_snapshot.json").read_text())

FONT_DIR = Path("/System/Library/Fonts/Supplemental")
pdfmetrics.registerFont(TTFont("Body", str(FONT_DIR / "Arial Unicode.ttf")))
pdfmetrics.registerFont(TTFont("Bold", str(FONT_DIR / "Arial Bold.ttf")))
pdfmetrics.registerFont(TTFont("Italic", str(FONT_DIR / "Arial Italic.ttf")))
pdfmetrics.registerFontFamily("Body", normal="Body", bold="Bold", italic="Italic",
                              boldItalic="Bold")

INK = colors.HexColor("#0b0b0b")
INK2 = colors.HexColor("#52514e")
RULE = colors.HexColor("#d9d8d3")
HEAD_BG = colors.HexColor("#eef3fb")
ZEBRA = colors.HexColor("#f7f7f5")
ACCENT = colors.HexColor("#2a78d6")

S = {
    "title": ParagraphStyle("title", fontName="Bold", fontSize=24, leading=29, textColor=INK,
                            spaceAfter=8),
    "subtitle": ParagraphStyle("subtitle", fontName="Body", fontSize=13, leading=18,
                               textColor=INK2, spaceAfter=18),
    "h1": ParagraphStyle("h1", fontName="Bold", fontSize=15, leading=19, textColor=INK,
                         spaceBefore=6, spaceAfter=8),
    "h2": ParagraphStyle("h2", fontName="Bold", fontSize=11.5, leading=15, textColor=INK,
                         spaceBefore=10, spaceAfter=5),
    "body": ParagraphStyle("body", fontName="Body", fontSize=9.3, leading=13.2, textColor=INK,
                           spaceAfter=6),
    "small": ParagraphStyle("small", fontName="Body", fontSize=8, leading=10.5,
                            textColor=INK2, spaceAfter=4),
    "cell": ParagraphStyle("cell", fontName="Body", fontSize=7.8, leading=9.8, textColor=INK),
    "cellb": ParagraphStyle("cellb", fontName="Bold", fontSize=7.8, leading=9.8, textColor=INK),
    "caption": ParagraphStyle("caption", fontName="Italic", fontSize=8, leading=10.5,
                              textColor=INK2, spaceBefore=2, spaceAfter=10),
    "toc": ParagraphStyle("toc", fontName="Body", fontSize=10, leading=15, textColor=INK),
    "callout": ParagraphStyle("callout", fontName="Body", fontSize=9.3, leading=13.2,
                              textColor=INK, backColor=HEAD_BG, borderPadding=(6, 8, 6, 8),
                              spaceBefore=4, spaceAfter=10),
}
WIDTH = A4[0] - 36 * mm


# ---- small helpers ---------------------------------------------------------------------------

def p(text: str, style: str = "body") -> Paragraph:
    return Paragraph(text, S[style])


def h1(text: str) -> list:
    return [CondPageBreak(60 * mm), Paragraph(text, S["h1"])]


def h2(text: str, need: float = 35) -> list:
    """``need``: millimetres the heading needs below it (a figure that follows)."""
    return [CondPageBreak(need * mm), Paragraph(text, S["h2"])]


def bullets(items: list[str]) -> ListFlowable:
    return ListFlowable([ListItem(p(t), leftIndent=10, value="•") for t in items],
                        bulletType="bullet", start="•", leftIndent=10, bulletFontSize=8,
                        spaceAfter=4)


def cell(v, bold: bool = False) -> Paragraph:
    text = v if isinstance(v, str) else ("" if v is None else str(v))
    return Paragraph(text, S["cellb" if bold else "cell"])


def table(header: list[str] | None, rows: list[list], widths: list[float], align: str = "",
          caption: str | None = None, small: bool = False) -> list:
    """``align``: one letter per column, l / r / c. ``header=None``: no header row."""
    def c_(v, bold=False):
        out = cell(v, bold)
        if small:
            out.style = ParagraphStyle("tiny", parent=out.style, fontSize=6.6, leading=8.2)
        return out

    data = ([[c_(h, True) for h in header]] if header else []) + \
        [[c_(c) for c in r] for r in rows]
    total = sum(widths)
    cols = [w / total * WIDTH for w in widths]
    t = Table(data, colWidths=cols, repeatRows=1 if header else 0, hAlign="LEFT")
    style = [("BACKGROUND", (0, 0), (-1, 0), HEAD_BG if header else colors.white),
             ("LINEBELOW", (0, 0), (-1, 0), 0.8 if header else 0.3, ACCENT if header else RULE),
             ("LINEBELOW", (0, -1), (-1, -1), 0.5, RULE),
             ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
             ("LEFTPADDING", (0, 0), (-1, -1), 3.5), ("RIGHTPADDING", (0, 0), (-1, -1), 3.5)]
    for i in range(1, len(data)):
        if i % 2 == 0:
            style.append(("BACKGROUND", (0, i), (-1, i), ZEBRA))
    t.setStyle(TableStyle(style))
    for j, a in enumerate(align):
        if a in "rc":
            for row in data:
                row[j].style = ParagraphStyle(f"a{a}{j}", parent=row[j].style,
                                              alignment=2 if a == "r" else 1)
    tail = p(caption, "caption") if caption else Spacer(1, 8)
    if len(rows) <= 14:  # a short table stays on one page with its caption
        return [KeepTogether([t, tail])]
    return [t, tail]


def figure(path: Path, caption: str, width: float = WIDTH) -> KeepTogether:
    from reportlab.lib.utils import ImageReader

    iw, ih = ImageReader(str(path)).getSize()
    img = Image(str(path), width=width, height=width * ih / iw)
    return KeepTogether([img, p(caption, "caption")])


def ms(v: float | str | None, digits: int = 0) -> str:
    if v in (None, ""):
        return "—"
    v = float(v)
    return f"{v:,.{digits}f} ms"


def s_(v: float, digits: int = 2) -> str:
    return f"{v / 1000:,.{digits}f} s"


def change(before: float, after: float) -> tuple[str, str]:
    """(percentage change, speed-up) for a latency where lower is better."""
    pct_ = (before - after) / before * 100
    return f"{pct_:+.1f}%".replace("+", "−", 1) if pct_ > 0 else f"+{-pct_:.1f}%", \
        f"{before / after:.2f}×"


def rows_csv(item: str, setting_prefix: str | None = None) -> list[dict]:
    return [r for r in SNAPSHOT["results_csv"] if r["item"] == item and
            (setting_prefix is None or r["setting"].startswith(setting_prefix))]


def trace(label: str, contains: str = "") -> dict:
    paths = SNAPSHOT["traces"][label]
    return next(v for k, v in paths.items() if contains in k)


# ---- page decoration -------------------------------------------------------------------------

def on_page(canvas, doc) -> None:
    canvas.saveState()
    canvas.setFont("Body", 7.5)
    canvas.setFillColor(INK2)
    if doc.page > 1:
        canvas.drawString(18 * mm, A4[1] - 11 * mm,
                          "BrandBridge AI · HPC Topic 2 · LLM serving & profiling report")
        canvas.drawRightString(A4[0] - 18 * mm, A4[1] - 11 * mm, "1 December 2026")
        canvas.setStrokeColor(RULE)
        canvas.line(18 * mm, A4[1] - 12.5 * mm, A4[0] - 18 * mm, A4[1] - 12.5 * mm)
    canvas.drawCentredString(A4[0] / 2, 9 * mm, f"Page {doc.page}")
    canvas.restoreState()


# ---- the report ------------------------------------------------------------------------------

def build() -> Path:
    FIG.mkdir(exist_ok=True)
    k3 = SNAPSHOT["kaggle"]["t2_run_20261130_1318"]
    k4 = SNAPSHOT["kaggle"]["t2_run_20261201_0423"]
    env = k3["environment"]
    a2 = rows_csv("A2", "3b-fp16")
    a2_rag = [r for r in a2 if r["setting"] == "3b-fp16"]
    a2_chain = [r for r in a2 if r["setting"] == "3b-fp16-chain-guidance"]
    a3_small = rows_csv("A3", "1.5b")
    a3_big = rows_csv("A3", "7b")
    a1 = rows_csv("A1")[0]
    base = SNAPSHOT["traces"]["baseline-mock"]

    # ---- numbers used in several places -----------------------------------------------------
    o2b, o2a, o2c = trace("p9-O2-before"), trace("p9-O2-after"), trace("p9-O2-after-cap2")
    o3b, o3a = trace("p9-O3-before"), trace("p9-O3-after")
    o4b, o4a = trace("o4-before"), trace("o4-after")
    o4gb, o4ga = trace("o4-guided-auto"), trace("o4-guided-fixed")
    o7b, o7a = trace("p9-O7-before"), trace("p9-O7-after")
    o7fb, o7fa = trace("p9-O7fc-before"), trace("p9-O7fc-after")
    o6 = rows_csv("O6")
    o5b_run, o5a_run = trace("o5-before", "runs away"), trace("o5-after", "runs away")
    o5b_brief, o5a_brief = trace("o5-before", "campaign_parser_v1 (mock"), trace(
        "o5-after", "campaign_parser_v1 (mock")
    o5_tok = SNAPSHOT["o5_tokens"]["items"]

    def o6row(path: str, rtt: str) -> dict:
        return next(r for r in o6 if r["setting"].startswith(f"{path} rtt{rtt}ms"))

    o1 = rows_csv("O1")
    o1_cold_b = next(r for r in o1 if "fresh process" in r["setting"] and "flags off" in r[
        "setting"])
    o1_cold_a = next(r for r in o1 if "fresh process" in r["setting"] and "cache=1" in r[
        "setting"])
    o1_warm_b = next(r for r in o1 if r["setting"].startswith("flags off | chain"))
    o1_warm_a = next(r for r in o1 if r["setting"].startswith("ai_client_cache=1 | chain"))

    # ---- charts ----------------------------------------------------------------------------
    # shares from the baseline step report (plots/report_baseline-mock.md, self time)
    shares = [("RAG answer", {"TTFT": 9, "Decode": 91}),
              ("Explain chain", {"TTFT": 17, "Decode": 83}),
              ("Explain, 20% timeouts", {"TTFT": 14, "Decode": 69, "Failed / retried": 18}),
              ("LangGraph start (5)", {"TTFT": 16, "Decode": 83, "Other": 1})]
    f_where = charts.where_time_goes(shares, FIG)
    f_decode = charts.decode_share(FIG)
    f_queue = charts.queueing(rows_csv("A0-mock"), FIG)
    f_pyspy = charts.pyspy(FIG)
    f_wf = charts.waterfalls(SNAPSHOT["waterfalls"]["p9-O2-before"],
                             SNAPSHOT["waterfalls"]["p9-O2-after"], FIG)
    f_panels = charts.before_after_panels([
        {"title": "O2 · LangGraph start (p50)", "before": o2b["p50_ms"] / 1000,
         "after": o2a["p50_ms"] / 1000, "unit": "s", "fmt": "{:.2f} s"},
        {"title": "O1 · first call, fresh process", "before": float(o1_cold_b["p50"]) / 1000,
         "after": float(o1_cold_a["p50"]) / 1000, "unit": "s", "fmt": "{:.2f} s"},
        {"title": "O3 · primary outage (p50)", "before": o3b["p50_ms"] / 1000,
         "after": o3a["p50_ms"] / 1000, "unit": "s", "fmt": "{:.2f} s"},
        {"title": "O4 · cold, schema rejected", "before": o4b["p50_ms"] / 1000,
         "after": o4a["p50_ms"] / 1000, "unit": "s", "fmt": "{:.2f} s"},
        {"title": "O6 · search at 20 ms RTT", "before": float(o6row("classic", "20")["p50"]),
         "after": float(o6row("fused", "20")["p50"]), "unit": "ms", "fmt": "{:.0f} ms"},
        {"title": "O6 · cache hit at 20 ms RTT", "before": float(o6row("classic", "20")["p50"]),
         "after": float(o6row("cache-hit", "20")["p50"]), "unit": "ms", "fmt": "{:.0f} ms"},
        {"title": "O7 · AI answers (fn calling)", "before": 16, "after": 20, "unit": "of 20",
         "fmt": "{:.0f}", "lower_better": False},
        {"title": "O1 · client set-up per call", "before": 0.88, "after": 0.10, "unit": "ms",
         "fmt": "{:.2f} ms"},
        {"title": "O5 · runaway reply (p95)", "before": o5b_run["p95_ms"] / 1000,
         "after": o5a_run["p95_ms"] / 1000, "unit": "s", "fmt": "{:.1f} s"},
    ], FIG, "fig_before_after", "Before vs after, one panel per optimisation (own scale each)",
        cols=5)
    f_o6 = charts.o6(o6, FIG)
    usl = (0.521, 0.1529, 0.00096)
    f_tp = charts.throughput(a2_rag, a3_small, a3_big, usl, FIG)
    f_tt = charts.ttft_tpot(a2_rag, a2_chain, FIG)
    f_gpu = charts.gpu_util(k3["gpu_windows"], k4["gpu_windows"], FIG)
    f_a7 = charts.a7(k4["a7_summary"], FIG)
    f_a5 = charts.a5(FIG)
    f_items = charts.chain_items(k4["chain_samples"], FIG)

    price = 0.526

    def cost1k(req_s: float) -> float:
        return price / 3600 * 1000 / req_s

    cost_rows = [("3B fp16, RAG, c = 1", cost1k(0.47)), ("3B fp16, RAG, c = 8", cost1k(1.97)),
                 ("3B fp16, RAG, c = 32", cost1k(2.5)), ("1.5B fp16, RAG, c = 32", cost1k(3.55)),
                 ("7B AWQ int4, RAG, c = 32", cost1k(1.09)),
                 ("3B fp16, chain (guided), c = 1", cost1k(0.09)),
                 ("3B fp16, chain (guided), c = 32", cost1k(0.48))]
    f_cost = charts.cost(cost_rows, FIG)

    # summary comparison rows: (item, metric, before, after, before_v, after_v, lower_better)
    comp = [
        ("O2", "LangGraph start, 5 candidates · p50", o2b["p50_ms"], o2a["p50_ms"]),
        ("O2", "LangGraph start · p95", o2b["p95_ms"], o2a["p95_ms"]),
        ("O1", "First chain call in a fresh process · p50", float(o1_cold_b["p50"]),
         float(o1_cold_a["p50"])),
        ("O1", "Client set-up per warm call", 0.88, 0.10),
        ("O3", "Explain during a primary outage · p50", o3b["p50_ms"], o3a["p50_ms"]),
        ("O3", "Explain during a primary outage · p95", o3b["p95_ms"], o3a["p95_ms"]),
        ("O4", "Fresh process, json_schema rejected · p50", o4b["p50_ms"], o4a["p50_ms"]),
        ("O4", "Fresh process, json_schema rejected · p95", o4b["p95_ms"], o4a["p95_ms"]),
        ("O6", "RAG search, DB 20 ms away, fused SQL · p50", float(o6row("classic", "20")["p50"]),
         float(o6row("fused", "20")["p50"])),
        ("O6", "RAG search, DB 20 ms away, cache hit · p50",
         float(o6row("classic", "20")["p50"]), float(o6row("cache-hit", "20")["p50"])),
        ("O6", "RAG search, laptop DB, cache hit · p50", float(o6row("classic", "0")["p50"]),
         float(o6row("cache-hit", "0")["p50"])),
        ("O6", "RAG search, laptop DB, fused SQL · p50", float(o6row("classic", "0")["p50"]),
         float(o6row("fused", "0")["p50"])),
        ("O5", "Brief parser, 1 in 5 replies runs away · p95", o5b_run["p95_ms"],
         o5a_run["p95_ms"]),
        ("O5", "One runaway attempt (mean of 4)", 31861.0, 13804.0),
        ("O5", "Brief parser, normal replies · p50", o5b_brief["p50_ms"], o5a_brief["p50_ms"]),
        ("P8", "Chain sweep wall time (outlines → llguidance)", 7606_000.0, 1047_000.0),
    ]
    imp_chart = [(f"{c[0]} · {c[1]}", (c[2] - c[3]) / c[2] * 100) for c in comp]
    f_imp = charts.improvement(imp_chart, FIG)

    story: list = []

    # ---- cover ------------------------------------------------------------------------------
    story += [Spacer(1, 30 * mm),
              p("BrandBridge AI", "subtitle"),
              p("HPC Topic 2 · LLM Serving and Profiling", "title"),
              p("Measurement, profiling and optimisation report: where the seconds of an AI "
                "request go, what we changed, and how much faster it became", "subtitle"),
              Spacer(1, 6)]
    story += table(None, [
        ["Project", "BrandBridge AI, a creator–brand collaboration platform (IIT Bombay, "
                    "AI/ML in Practice capstone)"],
        ["Scope", "The three LLM paths of the backend (RAG knowledge answer, LangChain chains, "
                  "LangGraph campaign match), the retrieval SQL, and self-hosted inference with "
                  "vLLM on a Kaggle Tesla T4"],
        ["Period", "27 November – 1 December 2026 (steps P0–P9)"],
        ["Code", "branch <b>feature/hpc-topic2-profiling</b>, base commit 508f347 plus the "
                 "changes listed in Section 11; every optimisation behind a flag, default off"],
        ["Data", "synthetic only: invented brands, products and questions; no real creator "
                 "data was sent to any model; no writes to the shared Supabase database"],
        ["Sources", "step traces (hpc/t2/traces), hpc/results.csv (" +
         f"{len(SNAPSHOT['results_csv'])} measured rows), profiler outputs (hpc/t2/profiles), "
         "Kaggle runs 3 and 4 (hpc/t2/kaggle_runs)"],
    ], [1, 4.2])
    story += [Spacer(1, 6), p("Contents", "h2")]
    toc = ["1 · Summary of results", "2 · Hardware, software and configuration",
           "3 · Method: what we measured and how", "4 · Baseline profile (before optimisation)",
           "5 · Scope of optimisation", "6 · Optimisations on the application (O1–O7)",
           "7 · Self-hosted inference on a GPU (P8, vLLM on Tesla T4)",
           "8 · Comparison: before vs after, all items", "9 · Problems faced and how we solved them",
           "10 · Limitations and threats to validity", "11 · Reproducibility",
           "Appendix · All measured rows (hpc/results.csv)"]
    story += [p(t, "toc") for t in toc]
    story.append(PageBreak())

    # ---- 1 summary --------------------------------------------------------------------------
    story += h1("1 · Summary of results")
    story.append(p(
        "We profiled every step of BrandBridge's AI requests, found that more than 98 % of a "
        "request is <b>waiting for the model</b> (and, inside that, mostly <b>decoding</b> "
        "output tokens), and then removed the waiting we control: serial calls, cold starts, "
        "retries without a deadline, wasted round trips to the database and to the provider. "
        "On our own GPU server we measured what batching, memory, model size, quantization and "
        "guided decoding do on a Tesla T4."))
    story += table(
        ["Item", "What changed", "Before", "After", "Improvement"],
        [["O2", "5 explain calls of a LangGraph start overlapped (thread pool)",
          s_(o2b["p50_ms"]), s_(o2a["p50_ms"]), "<b>−79.6 %, 4.9×</b>"],
         ["O1", "Chat-client cache + start-up warm-up (first call after a restart)",
          s_(float(o1_cold_b["p50"])), s_(float(o1_cold_a["p50"])), "<b>−46.9 %, 1.9×</b>"],
         ["O3", "One deadline for a whole chain run (primary provider down)",
          s_(o3b["p50_ms"]), s_(o3a["p50_ms"]), "<b>−52.1 %, 2.1×</b>"],
         ["O7", "Broken JSON gets the repair retry (function_calling mode)",
          "16 / 20 AI answers", "20 / 20 AI answers", "<b>+25 % answers</b>, 0 templates"],
         ["O6", "Hybrid search in one SQL statement (database 20 ms away)",
          ms(o6row("classic", "20")["p50"], 1), ms(o6row("fused", "20")["p50"], 1),
          "<b>−40.0 %, 1.7×</b>"],
         ["O6", "Retrieval cache hit (database 20 ms away)", ms(o6row("classic", "20")["p50"], 1),
          ms(o6row("cache-hit", "20")["p50"], 1), "<b>−72.4 %, 3.6×</b>"],
         ["O5", "max_tokens cap per prompt (brief parser, 1 in 5 replies runs away)",
          s_(o5b_run["p95_ms"], 1) + " p95", s_(o5a_run["p95_ms"], 1) + " p95",
          "<b>−43.9 %</b>, normal replies unchanged"],
         ["O4", "Structured-output method fixed per endpoint (fresh process)",
          ms(o4b["p50_ms"]), ms(o4a["p50_ms"]), "<b>−14.9 %</b>, 2 → 1 calls"],
         ["P8", "Continuous batching, 3B fp16 on a T4 (1 → 32 concurrent)", "19.3 tok/s",
          "102.2 tok/s", "<b>5.3× throughput</b>"],
         ["P8", "Guided-JSON backend outlines → llguidance (chain prompts)",
          "69 / 240 answered", "240 / 240 answered", "<b>100 % answered</b>, GPU 2–9 % → "
          "51–67 % busy"]],
        [0.5, 3.4, 1.15, 1.15, 1.6], "llrrr",
        "Table 1.1 · Headline results. All application items were measured with the same mock "
        "LLM (300 ms TTFT, 25 ms per token) so that only our code changed between runs; O6 on "
        "a local PostgreSQL 16 + pgvector with an injected network delay; P8 on Kaggle.")
    story.append(figure(f_panels, "Figure 1.1 · Before (grey) vs after (blue) for each "
                                  "optimisation. Each panel has its own scale; the label at the "
                                  "top is the change (green = better)."))
    story.append(p(
        "<b>Three things we learned.</b> (1) Measure before optimising: the plan expected the "
        "client cache to save 300 ms per call; the profiler showed 0.3 ms, and moved the work to "
        "the 3-second cold start. (2) Latency improvements must be read together with "
        "correctness: O7 looks slower at p95 (+58 %) because the 'before' gave up on 20 % of "
        "requests. (3) On a GPU, a single request is limited by memory bandwidth, not by the "
        "engine; the serving engine wins by batching, and the real-world bottleneck we hit was "
        "a CPU-side grammar compiler, found only because we benchmarked our own prompts.",
        "callout"))

    # ---- 2 environment ----------------------------------------------------------------------
    story += h1("2 · Hardware, software and configuration")
    story += h2("2.1 Development laptop (all application measurements)")
    story += table(["Component", "Value"], [
        ["Machine", "Apple MacBook Air (model identifier Mac15,12), fanless chassis"],
        ["CPU", "Apple M3, 8 cores (4 performance + 4 efficiency), arm64"],
        ["GPU (integrated)", "Apple M3, 10 cores, Metal 4 (not used by the measured code)"],
        ["Memory", "16 GB unified memory"],
        ["Storage", "460 GB SSD (system volume)"],
        ["Operating system", "macOS 27.2.1 (build 26B131)"],
        ["Power", "on AC power during the runs"],
        ["Containers", "Docker 29.9.3; PostgreSQL 16 with pgvector (image pgvector/pgvector:pg16, "
                       "pgvector 0.8) as the throwaway test database, on 127.0.0.1"],
    ], [1.2, 4.3], caption="Table 2.1 · Laptop. Serial numbers and hardware identifiers are "
                           "left out on purpose.")
    story += h2("2.2 Software on the laptop")
    story += table(["Layer", "Package and version"], [
        ["Language", "Python 3.13.5 (backend virtual environment)"],
        ["Web / data", "FastAPI 0.142.2, Uvicorn 0.54.0, SQLAlchemy 2.1.2, psycopg 3.3.6, "
                       "Pydantic 2.13.5, httpx 0.28.1"],
        ["LLM stack", "LangChain 0.3.30, langchain-core 0.3.86, langchain-openai 0.3.35, "
                      "LangGraph 0.6.11, openai 2.54.0"],
        ["Embeddings", "torch 2.15.0, sentence-transformers 3.4.1, transformers 4.57.6; "
                       "E5 multilingual small (384 dimensions), pinned local snapshot"],
        ["Numerics", "numpy 2.5.4, scipy 1.18.1 (USL fit)"],
        ["Profilers", "our step profiler (app/observability/steps.py), pyinstrument 5.1.1, "
                      "py-spy 0.4.1, memray 1.17.2, cProfile (stdlib)"],
        ["Tests / lint", "pytest 8.4.2, ruff 0.16.10"],
        ["This report", "matplotlib 3.11.2, reportlab 5.1.2 (separate environment)"],
    ], [1.2, 4.3], caption="Table 2.2 · Software versions on the laptop.")
    story += h2("2.3 GPU environment (Kaggle, P8)")
    kv = env["packages"]["vllm-env (server)"]
    kk = env["packages"]["kernel (bench, A1)"]
    k4env = k4["environment"]["packages"]["vllm-env (server)"]
    story += table(["Component", "Value"], [
        ["GPUs", "2 × NVIDIA Tesla T4, 15,360 MiB each, compute capability 7.5 (Turing), "
                 "driver 580.178.04; no NVLink (PCIe). Experiments used GPU 0."],
        ["T4 peak figures", "320 GB/s memory bandwidth, 65 TFLOPS fp16 (tensor cores); no "
                            "bfloat16"],
        ["Notebook kernel", f"Python {env['python'].split()[0]}, torch {kk['torch']}, "
                            f"transformers {kk['transformers']}, httpx {kk['httpx']} "
                            "(load client and A1)"],
        ["Serving environment", f"separate Python {kv['python']} (uv), vLLM {kv['vllm']} "
                                f"(V0 engine; V1 needs CC ≥ 8.0), torch {kv['torch']}, "
                                f"transformers {kv['transformers']}, xformers {kv['xformers']}, "
                                f"llguidance {k4env.get('llguidance', '—')} (run 4)"],
        ["Models (Hugging Face revisions)",
         "<br/>".join(f"{m}: {r[:12]}" for m, r in env["model_revisions"].items())],
        ["Server flags", "--dtype half, --max-model-len 4096, --gpu-memory-utilization 0.90 "
                         "(A5: 0.60 / 0.75), --guided-decoding-backend guidance (run 4), "
                         "--quantization awq (7B), host 127.0.0.1"],
        ["Logging", "nvidia-smi every 1 s; vLLM /metrics every 5 s; server logs; bench.py "
                    "per-request samples"],
    ], [1.3, 4.2], caption="Table 2.3 · Kaggle environment, from environment.json of runs 3 "
                           "and 4.")
    story += h2("2.4 Configuration of the experiments")
    story += table(["Setting", "Value", "Why"], [
        ["Mock LLM", "TTFT 300 ms, 25 ms per output token, one 'token' = 4 characters, seed 0, "
                     "answers that pass the app's own checks",
         "deterministic timing: only our code changes between runs"],
        ["Mock error injection", "timeouts, 429, 500/503, broken JSON, json_schema rejection; "
                                 "exactly every n-th request (ERROR_EVERY)",
         "repeatable failure paths (a random 20 % gave 0 failures with seed 0)"],
        ["Scenario runs", "20 requests per path (LangGraph 5, O3 8); warm-up call first",
         "p50 / p95 per path"],
        ["Chain timeout", "2 s for the scenarios (app default 8 s); SDK retries 0 (2 for O3)",
         "short runs; retries measured separately"],
        ["Load client", "bench.py, async httpx; concurrency 1/4/8/16/32; 48 requests per "
                        "level (A5: 96); 2 warm-up; timeout 120 s",
         "client-side p50/p95/p99, TTFT, TPOT, tokens/s, requests/s"],
        ["Database (O6)", "throwaway schema, 5 brands × 8 documents × 25 chunks = 1,000 chunks, "
                          "real E5 vectors; 30 questions × 3 = 90 searches per path",
         "dropped after the run; never Supabase"],
        ["Network delay (O6)", "asyncio TCP proxy, RTT 0 / 1 / 20 ms", "imitates a cloud "
                                                                      "database"],
        ["Profiling flag", "HPC_STEP_PROFILING=1 (off in production)", "115 ns per step when "
                                                                       "off, ~4 µs when on"],
    ], [1.2, 2.6, 1.7], caption="Table 2.4 · How the experiments were configured.")

    # ---- 3 method ---------------------------------------------------------------------------
    story += h1("3 · Method: what we measured and how")
    story.append(p(
        "We worked <b>outside-in</b>: first a step timer that says <i>which</i> step is slow, then "
        "sampling profilers that say <i>why</i>, then one change at a time behind a flag, "
        "measured the same way before and after."))
    story += table(["Tool", "Level", "What it measures"], [
        ["Step profiler (ours)", "every request", "wall time (perf_counter_ns), thread CPU time "
                                                  "(thread_time_ns), start offset, memory delta, "
                                                  "parent/child tree, attributes (provider, "
                                                  "tokens, TTFT, decode, outcome)"],
        ["DB hook (ours)", "every SQL statement", "round trips and waiting time per request and "
                                                  "per step (SQLAlchemy events)"],
        ["LLM callback (ours)", "every model call", "TTFT and decode split from streamed "
                                                    "replies, TPOT, token counts"],
        ["bench.py (ours)", "client side", "end-to-end latency percentiles, TTFT, TPOT, "
                                           "tokens/s, requests/s at each concurrency"],
        ["pyinstrument", "one request", "call tree with wall time (one thread)"],
        ["py-spy", "whole process", "all threads sampled 200×/s incl. idle, flame graph"],
        ["memray / tracemalloc", "memory", "allocations, peak, growth per call"],
        ["cProfile", "exact counts", "number of calls of a function (e.g. client builds)"],
        ["torch.profiler", "GPU (A1)", "CPU and CUDA time per operator and kernel"],
        ["nvidia-smi, vLLM /metrics", "GPU server", "utilisation, memory, power; server-side "
                                                    "TTFT, TPOT, queue, prefill, decode, KV "
                                                    "blocks, preemptions"],
    ], [1.4, 1.0, 3.6], caption="Table 3.1 · Measurement tools.")
    story += h2("3.1 Metrics and derived metrics")
    story += table(["Metric", "Definition"], [
        ["p50 / p95 / p99", "50th / 95th / 99th percentile of request latency (linear "
                            "interpolation); p95 is the tail users notice"],
        ["TTFT", "time to first token = network + queue + prefill"],
        ["Decode, TPOT", "time writing the answer; TPOT = decode ÷ output tokens"],
        ["Throughput", "output tokens / s and requests / s over the whole level"],
        ["CPU ÷ wall", "thread CPU time ÷ wall time of a step: ≈ 0 waiting, ≈ 1 computing"],
        ["Self time, share", "a step's time minus its children; share = step time ÷ request "
                             "time; 8 categories add up exactly to the request time"],
        ["LLM ÷ wall (overlap)", "sum of model-call time ÷ request wall time; > 1 means calls "
                                 "overlapped (O2: 4.95)"],
        ["Decode share", "decode ÷ (TTFT + decode)"],
        ["Change %", "(before − after) ÷ before × 100, shown as a reduction for latency"],
        ["Speed-up", "before ÷ after"],
        ["Bandwidth use", "model weight bytes ÷ TPOT at batch 1 (bytes read per token)"],
        ["USL fit", "X(N) = λN ÷ (1 + σ(N−1) + κN(N−1)); σ contention, κ coherency, peak "
                    "N* = √((1−σ) ÷ κ)"],
        ["KV capacity", "KV blocks × 16 tokens; vLLM's max concurrency at 4,096 tokens"],
        ["Cost per 1,000 answers", "hourly GPU price × hours to serve 1,000 answers at the "
                                   "measured requests / s"],
    ], [1.4, 4.6], caption="Table 3.2 · Metrics used in this report.")

    # ---- 4 baseline -------------------------------------------------------------------------
    story += h1("4 · Baseline profile (before optimisation)")
    story += h2("4.1 Where the time goes")
    story.append(figure(f_where, "Figure 4.1 · Mean request time split into the profiler's "
                                 "categories (self time). Retrieval, set-up and database are "
                                 "< 0.5 % in these mock runs."))
    rows = []
    for name, key in (("RAG answer", "rag.answer"), ("Explain chain", "chain.explain_match_v1 "
                                                                      "(mock LLM)"),
                      ("Explain, 20 % primary timeouts", "20% primary"),
                      ("LangGraph start, 5 candidates", "graph.start")):
        v = next(val for k, val in base.items() if key in k)
        rows.append([name, v["n"], ms(v["p50_ms"]), ms(v["p95_ms"]), ms(v["max_ms"]),
                     ms(v["ttft_p50_ms"]), f"{v['tpot_p50_ms']:.1f} ms",
                     f"{v['llm_calls_mean']:.1f}", f"{v['llm_over_wall'] * 100:.1f} %",
                     f"{v['cpu_over_wall']:.3f}"])
    story += table(["Path", "n", "p50", "p95", "max", "TTFT p50", "TPOT p50", "LLM calls",
                    "LLM share", "CPU÷wall*"], rows,
                   [2.0, 0.4, 0.9, 0.9, 0.9, 0.85, 0.8, 0.7, 0.75, 0.75], "lrrrrrrrrr",
                   "Table 4.1 · Baseline per path (step traces, label baseline-mock). *Process "
                   "CPU ÷ wall, which also counts the in-process mock server thread; the "
                   "request thread alone is below 0.01 (Table 4.2).")
    story += table(["Step", "Count", "p50", "p95", "Share", "CPU ÷ wall", "Reading"], [
        ["rag.llm_call → llm.attempt[1]", 20, "3.48 s", "3.67 s", "99.9 %", "0.00",
         "pure waiting for the model"],
        ["rag.log_write", 20, "0.2 ms", "2.2 ms", "0.0 %", "0.98", "our code (first call "
                                                                  "configures mappers)"],
        ["rag.grounding_check", 20, "0.2 ms", "0.4 ms", "0.0 %", "0.78", "our code"],
        ["chain.attempt[1]", 20, "1.86 s", "1.87 s", "99.9 %", "0.00", "waiting"],
        ["chain.client_init (2 per call)", 40, "0.4 ms", "1.0 ms", "0.1 %", "0.96", "warm "
                                                                                    "client build"],
        ["chain.render_prompt", 20, "0.1 ms", "0.4 ms", "0.0 %", "0.65", "prompt building"],
        ["graph.generate_explanation", 5, "9.31 s", "9.34 s", "99.8 %", "0.00", "5 serial "
                                                                                "calls"],
        ["graph.generate_explanation.item[*]", 25, "1.86 s", "1.87 s", "5 × 20 %", "0.00",
         "one explain each"],
        ["graph.build", 5, "11.1 ms", "11.6 ms", "0.1 %", "1.00", "graph compiled per request"],
    ], [2.4, 0.5, 0.7, 0.7, 0.7, 0.7, 1.9], "lrrrrrl",
        "Table 4.2 · Per-step metrics from the step profiler (baseline report).")
    story += h2("4.2 Output length decides latency")
    story.append(figure(f_decode, "Figure 4.2 · Same model, longer answers: TTFT stays flat "
                                  "(~0.3 s), decode grows linearly (P5)."))
    story += h2("4.3 What the four chain paths cost (P3)")
    story += table(["Path", "Total", "What the step tree shows"], [
        ["Happy path, first call after start", "3,461 ms", "client_init (fallback) 2,466 ms + "
                                                          "one attempt 995 ms (TTFT 355, decode "
                                                          "630)"],
        ["json_schema rejected (422)", "927 ms", "attempt 1: 6 ms schema_rejected → attempt 2 "
                                                 "method_switch 921 ms"],
        ["Primary times out → fallback", "1,974 ms", "1,005 ms waiting for the timeout → "
                                                     "fallback 967 ms"],
        ["Timeout, SDK max_retries 2, no fallback", "4,357 ms", "one attempt = 3 timeouts + "
                                                                "back-off (hidden retries)"],
    ], [2.0, 0.8, 3.4], "lrl", "Table 4.3 · Chain paths, mock 1 s timeout, 60 output tokens.")
    story += h2("4.4 Queueing on a full server", need=90)
    story.append(figure(f_queue, "Figure 4.3 · Beyond the server's 4 slots, throughput stays at "
                                 "1.15 req/s and every extra user waits: TTFT 0.3 → 10.7 s, "
                                 "TPOT constant at 26.4 ms."))
    story += table(["Concurrency", "p50", "p95", "TTFT p50", "TPOT", "Requests / s",
                    "Tokens / s"],
                   [[r["concurrency"], ms(r["p50"]), ms(r["p95"]), ms(r["ttft_p50"]),
                     f"{float(r['tpot_ms']):.1f} ms", r["req_s"], r["tok_s"]]
                    for r in rows_csv("A0-mock")], [1, 1, 1, 1, 1, 1, 1], "rrrrrrr",
                   "Table 4.4 · A0, mock limited to 4 concurrent requests, 32 requests per "
                   "level.")
    story += h2("4.5 What the sampling profilers explained (P7)")
    story += table(["Question", "Tool", "Finding"], [
        ["Why is the first chain call 3–5 s?", "pyinstrument", "import langchain.chat_models "
                                                               "2.27 s + first init_chat_model "
                                                               "0.84 s (4.98 s wall, 2.48 s CPU)"],
        ["What does a warm call do?", "pyinstrument", "1.815 s wall, 0.018 s CPU (1 %): 1.806 s "
                                                      "in lock.acquire, i.e. waiting"],
        ["LangGraph start", "pyinstrument", "9.130 s wall, 0.142 s CPU (1.6 %); 9.033 s "
                                            "waiting for 5 serial model replies"],
        ["First RAG answer", "pyinstrument", "3.697 s wall, 0.336 s CPU; 48 ms SQLAlchemy "
                                             "mapper set-up, 0.29 s model imports"],
        ["Clients per LangGraph start", "cProfile", "exactly 10 init_chat_model calls, 3.0 ms "
                                                    "in total"],
        ["New TLS connection per call?", "counter", "0 new SSL contexts in 10 warm calls "
                                                    "(LangChain caches the HTTP client)"],
        ["Memory", "memray", "1.83 GB allocated, 769,038 allocations, almost all imports; "
                             "+2.2 KB retained per warm call (no leak)"],
        ["All threads under load", "py-spy", "488 thread-seconds in 60 s, 5.1 s real Python, "
                                             "of which 3.7 s imports; request code ≈ 1.5 s "
                                             "(2.5 % of one core)"],
        ["Extra threads", "py-spy", "every structured call creates a ThreadPoolExecutor "
                                    "(RunnableParallel): 2 threads per LLM call"],
    ], [1.6, 0.9, 3.7], caption="Table 4.5 · Profiler findings.")
    story.append(figure(f_pyspy, "Figure 4.4 · py-spy: almost all thread time is waiting. No "
                                 "Python function is a hot spot; the fix is overlap, not "
                                 "faster code."))

    # ---- 5 scope ----------------------------------------------------------------------------
    story += h1("5 · Scope of optimisation")
    story.append(p(
        "Gemini and Groq run the model on their own GPUs, so we cannot change their batching, "
        "kernels or decode speed. The baseline showed that model time is 98–99.9 % of each "
        "request, so the scope splits in two:"))
    story += table(["In scope", "How", "Items"], [
        ["Waiting we cause around the model", "fewer, parallel, bounded calls; no wasted "
                                              "round trips", "O1, O2, O3, O4, O7"],
        ["Database round trips before the model", "fused SQL, retrieval cache", "O6"],
        ["The model itself", "our own vLLM server: batching, KV memory, model size, "
                             "quantization, prefix caching, guided decoding", "P8 (A1–A7)"],
        ["Output length", "max_tokens per prompt, prompt diet", "O5"],
    ], [1.8, 2.8, 1.2], caption="Table 5.1 · What we could change.")
    story += table(["Out of scope", "Reason"], [
        ["Faster Python in our request code", "CPU is 0.2–1.6 % of the request (P7); nothing to "
                                              "win"],
        ["Provider-side speed (Gemini, Groq)", "not under our control"],
        ["Real users' data", "privacy: only synthetic prompts and a throwaway database"],
        ["Changing the production configuration", "every optimisation ships as a flag, off by "
                                                  "default; switching on is a deployment "
                                                  "decision"],
    ], [2.2, 3.8], caption="Table 5.2 · What we deliberately did not change.")
    story += table(["Rule", "How it was enforced"], [
        ["Same output", "unit tests run each flag on and off and compare results; flags off: "
                        "1,636 backend unit tests pass"],
        ["Same measurement", "same scenario script, same mock timing, same request counts "
                             "before and after"],
        ["One change at a time", "one flag per optimisation, one row per run in results.csv"],
    ], [1.5, 4.5], caption="Table 5.3 · Rules for every optimisation.")

    # ---- 6 optimisations --------------------------------------------------------------------
    story += h1("6 · Optimisations on the application (O1–O7)")
    story += table(["Item", "Flag (default off)", "Problem found", "What we did"], [
        ["O1", "AI_CLIENT_CACHE", "3–4 s first call (imports); fallback client always built",
         "cache clients per settings + key fingerprint; build fallback only when needed; "
         "warm up at start-up"],
        ["O2", "AI_PARALLEL_EXPLAIN_WORKERS", "5 explain calls run one after another (9.3 s)",
         "LLM part on a bounded pool; DB reads and writes stay on the request thread, in "
         "order"],
        ["O3", "AI_CHAIN_TOTAL_BUDGET_SECONDS", "timeouts × hidden SDK retries × providers "
                                                "add up (worst ≈ 52 s)",
         "one deadline per chain run; primary gets half when a fallback exists"],
        ["O4", "AI_STRUCTURED_MODE", "json_schema probe rejected once per process; silent "
                                     "method switch", "method fixed per endpoint; no probe, "
                                                      "no silent fallback"],
        ["O5", "AI_MAX_TOKENS_BY_PROMPT", "every chain may write 1,200 tokens; a looping reply "
                                          "costs up to 49 s on the T4",
         "cap per prompt = max(p99 × 1.2, the prompt's own limit); static text already first"],
        ["O6", "RAG_FUSED_SQL, RAG_RETRIEVAL_CACHE", "5 SQL round trips per search",
         "one CTE statement for both searches + text; cache keyed by question, scope, corpus "
         "version"],
        ["O7", "AI_REPAIR_INVALID_JSON", "broken JSON never reached the repair retry (G1, G2)",
         "recognise both failure shapes and run the repair retry"],
    ], [0.4, 1.4, 2.0, 2.4], caption="Table 6.1 · The optimisations.")
    story += h2("6.1 O2 · Overlap the explain calls", need=90)
    story.append(figure(f_wf, "Figure 6.1 · Median LangGraph start from the step traces. "
                              "Before: each explain starts when the previous ends (staircase). "
                              "After: all five start within 4 ms."))
    story += table(["Setting", "n", "p50", "p95", "LLM calls", "LLM ÷ wall", "CPU ÷ wall"], [
        ["Before (serial)", o2b["n"], ms(o2b["p50_ms"]), ms(o2b["p95_ms"]),
         f"{o2b['llm_calls_mean']:.0f}", f"{o2b['llm_over_wall']:.2f}",
         f"{o2b['cpu_over_wall']:.3f}"],
        ["After, 5 workers", o2a["n"], ms(o2a["p50_ms"]), ms(o2a["p95_ms"]),
         f"{o2a['llm_calls_mean']:.0f}", f"{o2a['llm_over_wall']:.2f}",
         f"{o2a['cpu_over_wall']:.3f}"],
        ["After, provider allows 2 at once", o2c["n"], ms(o2c["p50_ms"]), ms(o2c["p95_ms"]),
         f"{o2c['llm_calls_mean']:.0f}", f"{o2c['llm_over_wall']:.2f}",
         f"{o2c['cpu_over_wall']:.3f}"],
    ], [2.2, 0.4, 0.9, 0.9, 0.8, 0.8, 0.8], "lrrrrrr",
        "Table 6.2 · O2. LLM ÷ wall is the overlap factor: 4.95 calls' worth of model time per "
        "second of wall time. With only 2 provider slots, 5 calls need 3 rounds (5.63 s).")
    story += h2("6.2 O1 · Cold start and client reuse")
    story += table(["Metric", "Before", "After", "Change"], [
        ["First chain call in a fresh process (3 runs, p50)", ms(o1_cold_b["p50"]),
         ms(o1_cold_a["p50"]), "−46.9 %"],
        ["… range", "3,488–4,272 ms", "1,852 ms", ""],
        ["Client set-up per warm call", "0.88 ms (2 builds)", "0.10 ms (1 build)", "−88.6 %"],
        ["Warm explain call p50 (20 runs)", ms(o1_warm_b["p50"]), ms(o1_warm_a["p50"]),
         "+1.8 % (noise)"],
    ], [2.6, 1.2, 1.2, 1.0], "lrrr", "Table 6.3 · O1. The warm-up (1.6 s) moves the import "
                                     "cost to start-up, before the first user.")
    story += h2("6.3 O3 · One deadline for the chain")
    story += table(["Setting", "n", "p50", "p95", "Answered by"], [
        ["Before: SDK retries 2, no budget", o3b["n"], ms(o3b["p50_ms"]), ms(o3b["p95_ms"]),
         "fallback, after 3 primary timeouts + back-off"],
        ["After: budget 5 s", o3a["n"], ms(o3a["p50_ms"]), ms(o3a["p95_ms"]),
         "fallback, after 2.5 s on the primary"],
    ], [2.2, 0.4, 0.9, 0.9, 2.4], "lrrrl", "Table 6.4 · O3, every primary call times out "
                                           "(chain timeout 2 s). Same answer, 2.1× faster.")
    story += h2("6.4 O7 · Broken JSON gets the repair retry")
    story += table(["Mode", "", "AI answers", "p50", "p95", "The 4 broken replies"], [
        ["json_schema", "before", "20 / 20", ms(o7b["p50_ms"]), ms(o7b["p95_ms"]),
         "'error' → answered by the other provider"],
        ["json_schema", "after", "20 / 20", ms(o7a["p50_ms"]), ms(o7a["p95_ms"]),
         "repaired by the same provider"],
        ["function_calling", "before", "<b>16 / 20</b>", ms(o7fb["p50_ms"]),
         ms(o7fb["p95_ms"]), "'blocked' → template (fast because it gave up)"],
        ["function_calling", "after", "<b>20 / 20</b>", ms(o7fa["p50_ms"]),
         ms(o7fa["p95_ms"]), "repaired, +1.07 s for those 4"],
    ], [1.1, 0.6, 0.8, 0.8, 0.8, 2.4], "llrrrl",
        "Table 6.5 · O7, every 5th primary reply is broken JSON. A faster p95 'before' was a "
        "worse result.")
    story += h2("6.5 O6 · Fewer database round trips, retrieval cache")
    story.append(figure(f_o6, "Figure 6.2 · On the laptop the fused SQL wins nothing; 20 ms "
                              "away it saves 40 %. A cache hit skips E5 and both searches."))
    o6_rows = []
    split = {("classic", "0"): (15.2, 4.3), ("fused", "0"): (15.4, 4.7),
             ("cache-miss", "0"): (15.4, 6.3), ("cache-hit", "0"): (0, 0.7),
             ("classic", "1"): (17.2, 17.5), ("fused", "1"): (16.6, 10.0),
             ("cache-hit", "1"): (0, 3.9), ("classic", "20"): (27.9, 156.6),
             ("fused", "20"): (28.2, 81.5), ("cache-miss", "20"): (28.9, 107.3),
             ("cache-hit", "20"): (0, 50.7)}
    for rtt in ("0", "1", "20"):
        for path in ("classic", "fused", "cache-miss", "cache-hit"):
            r = o6row(path, rtt)
            stm = r["setting"].split("stmts")[1]
            e5, db = split.get((path, rtt), (None, None))
            o6_rows.append([f"{rtt} ms", path, stm, ms(r["p50"], 1), ms(r["p95"], 1),
                            ms(r["p99"], 1), r["req_s"], "—" if e5 is None else f"{e5} ms",
                            "—" if db is None else f"{db} ms", "30 / 30"])
    story += table(["RTT", "Path", "SQL stmts", "p50", "p95", "p99", "searches/s", "E5",
                    "DB + rest", "Same chunks"], o6_rows,
                   [0.5, 0.9, 0.6, 0.8, 0.8, 0.8, 0.7, 0.6, 0.7, 0.7], "llrrrrrrrr",
                   "Table 6.6 · O6, 90 searches per row. E5 / DB split from the bench's "
                   "encoder timing (— = not recorded for that row).")
    story += h2("6.6 O4 · Fix the structured-output method per endpoint")
    story += table(["Scenario", "Setting", "n", "p50", "p95", "Provider calls"], [
        ["Fresh process, endpoint rejects json_schema in 300 ms", "auto (before)", o4b["n"],
         ms(o4b["p50_ms"]), ms(o4b["p95_ms"]), f"{o4b['llm_calls_mean']:.0f}"],
        ["", "127.0.0.1=function_calling", o4a["n"], ms(o4a["p50_ms"]), ms(o4a["p95_ms"]),
         f"{o4a['llm_calls_mean']:.0f}"],
        ["Endpoint supports json_schema (vLLM, Gemini)", "auto", o4gb["n"], ms(o4gb["p50_ms"]),
         ms(o4gb["p95_ms"]), f"{o4gb['llm_calls_mean']:.0f}"],
        ["", "json_schema", o4ga["n"], ms(o4ga["p50_ms"]), ms(o4ga["p95_ms"]),
         f"{o4ga['llm_calls_mean']:.0f}"],
    ], [2.6, 1.6, 0.4, 0.8, 0.8, 0.8], "llrrrr",
        "Table 6.7 · O4. The saving equals the rejected round trip (−315 ms) and is paid once "
        "per process (every worker, job and restart). No change where json_schema works.")
    story += h2("6.7 O5 · Prompt diet and a max_tokens cap per prompt")
    story.append(p(
        "Tokens counted with Qwen2.5's own tokenizer (the revision served on Kaggle). The "
        "counts equal vLLM's reported prompt_tokens exactly for all four prompts. Every prompt "
        "already sends its static rules first (a test proves the system message is identical "
        "for any input), so nothing had to move for prefix caching."))
    labels = {"rag": "RAG answer", "explain": "Explain match", "brief_parser": "Brief parser",
              "agreement": "Agreement draft"}
    story += table(["Prompt", "System (static)", "User (request)", "Template", "Total",
                    "vLLM count", "Static prefix", "Schema"],
                   [[labels[k], f"{v['system']:.0f}", f"{v['user']:.0f}", f"{v['template']:.0f}",
                     f"{v['total']:.0f}", f"{v['vllm_prompt_tokens']:.0f}",
                     f"{v['static_share'] * 100:.0f} %", f"{v['schema']:.0f}"]
                    for k, v in o5_tok.items()],
                   [1.3, 0.9, 0.9, 0.7, 0.6, 0.7, 0.8, 0.7], "lrrrrrrr",
                   "Table 6.8 · Input tokens per prompt section (mean over the synthetic prompts). "
                   "The brief parser's JSON schema (904 tokens) is larger than its whole prompt; "
                   "on vLLM it steers decoding and costs no prompt tokens.")
    story += table(["Prompt", "Replies", "p50", "p95", "p99", "max", "Hit the limit",
                    "Prompt allows", "Cap"],
                   [[labels[k], v["n_out"], f"{v['out_p50']:.0f}", f"{v['out_p95']:.0f}",
                     f"{v['out_p99']:.0f}", v["out_max"], v["runaway"],
                     {"rag": "120 words", "explain": "≈ 65 words", "brief_parser": "—",
                      "agreement": "one per clause"}[k],
                     f"<b>{v['cap']}</b>" if v.get("cap") else "none"]
                    for k, v in o5_tok.items()],
                   [1.3, 0.6, 0.5, 0.5, 0.5, 0.5, 0.8, 1.0, 0.6], "lrrrrrrlr",
                   "Table 6.9 · Output tokens measured on the T4 (runs 3 and 4; replies cut at "
                   "the limit excluded). Cap = max(p99 × 1.2, what the prompt allows: words × 1.4 "
                   "+ 40), rounded up to 32. No fixed cap for the agreement (its length grows "
                   "with the input) or the proposal draft (not measured).")
    o5rows = []
    for name, key in (("RAG answer", "rag.answer"), ("Explain", "explain_match_v1"),
                      ("Brief parser", "campaign_parser_v1 (mock"),
                      ("Brief parser, 1 in 5 replies runs away", "runs away")):
        b_, a_ = trace("o5-before", key), trace("o5-after", key)
        o5rows.append([name, ms(b_["p50_ms"]), ms(b_["p95_ms"]), ms(a_["p50_ms"]),
                       ms(a_["p95_ms"]), f"{(b_['p95_ms'] - a_['p95_ms']) / b_['p95_ms'] * 100:.1f} %",
                       f"{b_['n']} / {a_['n']}"])
    story += table(["Path", "Before p50", "Before p95", "After p50", "After p95",
                    "p95 change", "n"], o5rows, [2.2, 0.8, 0.8, 0.8, 0.8, 0.7, 0.5],
                   "lrrrrrr",
                   "Table 6.10 · O5 on the mock (O7 repair on, chain timeout 60 s, caps "
                   "knowledge_answer_v1=224, explain_match_v1=160, campaign_parser_v1=512). A "
                   "runaway attempt costs 31.9 s → 13.8 s; on the T4 the looping brief prompt "
                   "would stop after ≈ 21 s instead of ≈ 49 s. Normal replies: no change "
                   "(differences are noise). A cut-off reply raises LengthFinishReasonError in "
                   "the SDK and goes to the fallback provider (finding G3).")

    # ---- 7 GPU ------------------------------------------------------------------------------
    story += h1("7 · Self-hosted inference on a GPU (P8, vLLM on Tesla T4)")
    story.append(p(
        "Four Kaggle runs. Runs 1 and 2 failed before any vLLM measurement (a dependency "
        "clash, then a notebook name clash; Section 9). Run 3 measured A1, A2 (RAG prompts), "
        "A5 and A3; its chain sweep and A4 failed. Run 4 repeated the chain sweep with a "
        "different guided-decoding backend and ran A7."))
    story += h2("7.1 A1 vs A2 at batch 1: the memory-bandwidth wall")
    story += table(["Metric", "A1 · HF transformers, bs 1", "A2 · vLLM, c = 1"], [
        ["Requests", f"{a1['n']} (max 128 new tokens)", "48"],
        ["p50 / p95 latency", f"{ms(a1['p50'])} / {ms(a1['p95'])}",
         f"{ms(a2_rag[0]['p50'])} / {ms(a2_rag[0]['p95'])}"],
        ["TTFT p50", ms(a1["ttft_p50"]), ms(a2_rag[0]["ttft_p50"])],
        ["Time per output token", f"{a1['tpot_ms']} ms", f"{a2_rag[0]['tpot_ms']} ms"],
        ["Output tokens / s", a1["tok_s"], a2_rag[0]["tok_s"]],
        ["Peak GPU memory", f"{k3['a1']['peak_vram_mb']:,.0f} MB", "13.8 GB (90 % reserved "
                                                                  "for weights + KV cache)"],
        ["Bytes read per token (derived)", "6.2 GB ÷ 39.8 ms ≈ 156 GB/s", "6.2 GB ÷ 39.2 ms ≈ "
                                                                         "158 GB/s"],
        ["Share of T4 peak bandwidth", "≈ 49 %", "≈ 49 %"],
    ], [1.8, 2.1, 2.1], "lrr", "Table 7.1 · At batch 1 both engines need the same ~39 ms per "
                               "token: reading 6.2 GB of fp16 weights per token. The 1.5B model "
                               "agrees (3.1 GB ÷ 18.6 ms ≈ 167 GB/s).")
    story += table(["Kernel / operator (A1, torch.profiler)", "Self CUDA", "Share of CUDA",
                    "Calls"], [
        ["aten::mm (matrix multiply)", "454.4 ms", "67.9 %", "2,320"],
        ["gemvx kernel (matrix × vector: decode)", "257.2 ms", "38.4 %", "1,636"],
        ["gemvx kernel (second shape)", "109.7 ms", "16.4 %", "1,620"],
        ["turing_fp16_s1688gemm (prefill GEMM)", "88.5 ms", "13.2 %", "108"],
        ["aten::addmm", "42.5 ms", "6.4 %", "1,728"],
        ["aten::mul", "40.2 ms", "6.0 %", "6,464"],
        ["scaled_dot_product_attention (math path)", "110.2 ms (total)", "—", "576"],
    ], [3.2, 1.0, 1.0, 0.8], "lrrr", "Table 7.2 · Where the GPU time goes in one HF "
                                     "generation: matrix-vector products (decode) dominate, the "
                                     "signature of a bandwidth-bound workload. Self CPU total "
                                     "1.058 s: kernel launches at batch 1 keep the CPU busy too.")
    story += h2("7.2 A2 · Continuous batching and the scalability fit", need=110)
    story.append(figure(f_tp, "Figure 7.1 · Throughput rises 5.3× from 1 to 32 requests at "
                              "once while latency grows 6×. The dashed line is the Universal "
                              "Scalability Law fit (R² = 0.998)."))
    a2rows = []
    for r in a2_rag:
        rq = float(r["req_s"])
        a2rows.append([r["concurrency"], ms(r["p50"]), ms(r["p95"]), ms(r["p99"]),
                       ms(r["ttft_p50"]), ms(r["ttft_p95"]), f"{r['tpot_ms']} ms", r["tok_s"],
                       r["req_s"], f"{float(r['tok_s']) / 19.3:.2f}×",
                       f"${cost1k(rq):.3f}"])
    story += table(["c", "p50", "p95", "p99", "TTFT p50", "TTFT p95", "TPOT", "tok/s", "req/s",
                    "vs c=1", "$/1k"], a2rows,
                   [0.3, 0.8, 0.8, 0.8, 0.75, 0.75, 0.7, 0.55, 0.5, 0.55, 0.55],
                   "rrrrrrrrrrr", "Table 7.3 · A2, Qwen2.5-3B fp16, RAG prompts, 48 requests per "
                                  "level, 0 errors, 0 preemptions.")
    story += table(["USL parameter", "Value", "Meaning"], [
        ["λ", "0.521 answers/s (21.4 tok/s)", "throughput of one request alone"],
        ["σ (contention)", "0.153", "15 % of the work cannot overlap (every step waits for the "
                                    "slowest sequence; prefill and decode take turns)"],
        ["κ (coherency)", "0.00096", "small cross-talk cost that bends the curve"],
        ["N* = √((1−σ)/κ)", "≈ 30 concurrent requests", "the predicted peak"],
        ["X(N*)", "≈ 2.49 answers/s ≈ 102 tok/s", "matches the measured 2.50 / 102.2 at 32"],
        ["Fit quality", "R² = 0.998 (5 points, 3 parameters)", "use for shape and peak only"],
    ], [1.3, 1.9, 3.0], caption="Table 7.4 · USL fit on answers/s (scipy curve_fit, bounded).")
    story.append(figure(f_tt, "Figure 7.2 · TTFT is flat up to 16 then jumps (queued "
                              "prefills); TPOT rises steadily as the batch grows. Guided "
                              "chain prompts follow the same curve."))
    story += h2("7.3 A3 · Model size and quantization")
    a3rows = []
    for name, rows_ in (("1.5B fp16", a3_small), ("3B fp16 (A2)", [r for r in a2_rag if
                                                                    r["concurrency"] in
                                                                    ("1", "8", "32")]),
                        ("7B AWQ int4", a3_big)):
        for r in rows_:
            a3rows.append([name, r["concurrency"], ms(r["p50"]), ms(r["p95"]),
                           ms(r["ttft_p50"]), f"{r['tpot_ms']} ms", r["tok_s"], r["req_s"],
                           f"{float(r['tok_s']) / float(r['req_s']):.0f}",
                           f"${cost1k(float(r['req_s'])):.3f}"])
    story += table(["Model", "c", "p50", "p95", "TTFT p50", "TPOT", "tok/s", "req/s",
                    "tok/answer", "$/1k"], a3rows,
                   [1.1, 0.3, 0.8, 0.8, 0.8, 0.7, 0.55, 0.5, 0.6, 0.55], "lrrrrrrrrr",
                   "Table 7.5 · A3. On the T4 the 4-bit 7B model is slower per token than 3B "
                   "fp16 (48 vs 39 ms at c = 1): dequantization costs compute, and the GPU is "
                   "already 62–88 % busy. Quantization buys memory, not speed, here.")
    story += h2("7.4 A5 · KV-cache memory", need=90)
    story.append(figure(f_a5, "Figure 7.3 · Even at 0.60 all 32 requests fit: our prompts use "
                              "about 1,000–1,500 tokens, not the 4,096 vLLM's estimate assumes."))
    story += table(["gpu-memory-utilization", "KV blocks", "KV tokens", "Max conc. @4,096",
                    "tok/s @ c=32", "TTFT p50", "p95", "Preemptions", "Peak GPU mem"], [
        ["0.60", "2,726", "43,616", "10.7", "112.9", "2,398 ms", "18,249 ms", "0",
         "12,525 MiB"],
        ["0.75", "6,703", "107,248", "26.2", "106.0", "1,577 ms", "18,976 ms", "0",
         "11,543 MiB"],
        ["0.90 (A2)", "10,679", "170,864", "41.7", "102.2", "6,908 ms", "17,336 ms", "0",
         "13,813 MiB"],
    ], [1.3, 0.7, 0.8, 0.9, 0.8, 0.8, 0.8, 0.8, 0.9], "lrrrrrrrr",
        "Table 7.6 · A5. A5 used 96 requests per level and A2 48, so the burst at the start "
        "weighs less in A5; the tokens/s difference is not caused by memory.")
    story += h2("7.5 Guided decoding: the chain prompts and A7", need=110)
    story.append(figure(f_gpu, "Figure 7.4 · With the outlines fallback the GPU idled at "
                               "2–9 % while the CPU built grammars; with llguidance it is "
                               "51–67 % busy."))
    run3_chain = [w for w in k3["gpu_windows"] if w["setting"] == "3b-fp16-chain"]
    chain_rows3 = [r for r in k3["results"] if r["setting"] == "3b-fp16-chain"]
    rows_ = []
    for r3, r4 in zip(chain_rows3, a2_chain, strict=True):
        w3 = next(w for w in run3_chain if w["concurrency"] == int(r3["concurrency"]))
        w4 = next(w for w in k4["gpu_windows"] if w["concurrency"] == int(r4["concurrency"]))
        rows_.append([r3["concurrency"], f"{r3['ok']} / 48", ms(r3["p50"]),
                      f"{w3['util_pct']:.0f} %", f"{r4['ok']} / 48", ms(r4["p50"]),
                      ms(r4["p95"]), r4["tok_s"], f"{w4['util_pct']:.0f} %"])
    story += table(["c", "outlines: ok", "p50", "GPU busy", "llguidance: ok", "p50", "p95",
                    "tok/s", "GPU busy"], rows_, [0.3, 0.8, 0.9, 0.7, 0.9, 0.9, 0.9, 0.6, 0.7],
                   "rrrrrrrrr",
                   "Table 7.7 · Chain prompts (explain, brief parser, agreement; json_schema). "
                   "Run 3 (outlines fallback) vs run 4 (llguidance). GPU busy for c = 1 includes "
                   "server start-up in run 4.")
    story.append(figure(f_items, "Figure 7.5 · The p95 of 52–98 s in run 4 is one prompt: the "
                                 "second brief-parser prompt reached the 1,200-token limit in "
                                 "23 of 25 guided runs."))
    s7 = k4["a7_summary"]
    by_item: dict = {}
    for r in k4["a7_rows"]:
        by_item.setdefault((r["item"], r["mode"]), []).append(r)
    a7rows = []
    for item in ("rag", "explain", "agreement", "brief_parser"):
        for mode in ("guided", "free"):
            rs = by_item[(item, mode)]
            a7rows.append([item, mode, f"{sum(r['valid'] for r in rs)} / {len(rs)}",
                           f"{statistics.mean(r['latency_ms'] for r in rs) / 1000:.1f} s",
                           f"{statistics.mean(r['tokens_out'] for r in rs):.0f}",
                           ", ".join(sorted({r['finish_reason'] for r in rs}))])
    a7rows.append(["<b>all</b>", "guided", f"<b>{s7['guided']['valid_first_try'] * 30:.0f} / "
                                           "30</b>",
                   f"{s7['guided']['mean_latency_ms'] / 1000:.1f} s", "", ""])
    a7rows.append(["<b>all</b>", "free", f"<b>{s7['free']['valid_first_try'] * 30:.0f} / 30</b>",
                   f"{s7['free']['mean_latency_ms'] / 1000:.1f} s", "", ""])
    story += table(["Prompt", "Mode", "Valid first try", "Mean latency", "Mean tokens",
                    "Finish reasons"], a7rows, [1.2, 0.8, 1.0, 1.0, 0.9, 1.3], "llrrrl",
                   "Table 7.8 · A7, one request at a time. On Qwen2.5-3B the schema written in "
                   "the prompt was as reliable as guided decoding and 1 s faster on average.")
    story.append(figure(f_a7, "Figure 7.6 · A7 summary."))
    story += h2("7.6 Cost per 1,000 answers")
    story.append(figure(f_cost, "Figure 7.7 · Batching cuts the cost per answer by 81 % (c = 1 "
                                "→ 32). Chain answers cost more because they are longer "
                                "(≈ 300 tokens vs ≈ 40), not because they are guided."))
    story += table(["Experiment", "Outcome"], [
        ["A4 prefix caching", "engine crashed on the first request: Triton could not compile "
                              "vLLM's prefix_prefill kernel for compute capability 7.5 "
                              "('Unsupported rounding mode for conversion'). Not measurable on "
                              "a T4 with vLLM 0.9.2."],
        ["TP2 (2 GPUs)", "not run (stretch goal). GPU 1 was idle in every run; two independent "
                         "servers would roughly double throughput."],
    ], [1.3, 4.7], caption="Table 7.9 · Experiments without numbers.")

    # ---- 8 comparison -----------------------------------------------------------------------
    story += h1("8 · Comparison: before vs after, all items")
    comp_rows = []
    for item, metric, b, a in comp:
        pct_ = (b - a) / b * 100
        unit = "s" if b >= 10_000 else "ms"
        fmt = (lambda v: f"{v / 1000:,.2f} s") if unit == "s" else (
            lambda v: f"{v:,.2f} ms" if abs(v) < 10 else f"{v:,.1f} ms")
        if item == "P8":
            fmt = lambda v: f"{v / 60000:,.1f} min"  # noqa: E731
        comp_rows.append([item, metric, fmt(b), fmt(a), fmt(b - a),
                          f"{pct_:.1f} %" if pct_ >= 0 else f"{pct_:.1f} %",
                          f"{b / a:.2f}×"])
    comp_rows += [
        ["O7", "AI answers, function_calling, 20 % broken JSON", "16 / 20", "20 / 20", "+4",
         "+25 % answers", "—"],
        ["O7", "p95, same run (cost of repairing)", ms(o7fb["p95_ms"]), ms(o7fa["p95_ms"]),
         "", "−58.4 % (slower)", "0.63×"],
        ["P8", "Throughput 3B, c = 1 → 32", "19.3 tok/s", "102.2 tok/s", "+82.9", "+430 %",
         "5.30×"],
        ["P8", "vLLM vs HF transformers at batch 1", "15.0 tok/s", "19.3 tok/s", "+4.3",
         "+28.7 %", "1.29×"],
        ["P8", "Cost per 1,000 RAG answers, c = 1 → 32", "$0.311", "$0.058", "$0.253",
         "81.3 %", "5.32×"],
        ["P8", "Chain prompts answered (outlines → llguidance)", "69 / 240", "240 / 240", "+171",
         "+248 %", "—"],
        ["P8", "1.5B instead of 3B at c = 32", "102.2 tok/s", "210.4 tok/s", "+108.2",
         "+106 %", "2.06×"],
        ["P8", "7B AWQ instead of 3B at c = 32", "102.2 tok/s", "55.8 tok/s", "−46.4",
         "−45 %", "0.55×"],
    ]
    story += table(["Item", "Metric", "Before", "After", "Saved", "Improvement", "Speed-up"],
                   comp_rows, [0.4, 2.6, 0.85, 0.85, 0.75, 0.85, 0.65], "llrrrrr",
                   "Table 8.1 · All before / after pairs. Improvement = (before − after) ÷ "
                   "before for latencies; for throughput and answer counts, the increase.")
    story.append(figure(f_imp, "Figure 8.1 · Latency reduction per item. The only negative "
                               "bar is the fused SQL on the laptop (+4 %): with no network "
                               "distance there are no round trips to save."))

    # ---- 9 problems -------------------------------------------------------------------------
    story += h1("9 · Problems faced and how we solved them")
    story += table(["#", "Problem", "Symptom", "Root cause", "Fix / lesson"], [
        ["1", "Wrong optimisation target", "plan: client cache saves 300 ms per call",
         "measured 0.3 ms warm; 3 s is the first-call import", "measure first; O1 became a "
                                                               "start-up warm-up"],
        ["2", "Broken JSON never repaired", "fallback provider or template instead of a "
                                            "repair (G1, G2)",
         "SDK raises ValidationError; LangChain hides broken tool calls", "O7"],
        ["3", "Hidden SDK retries", "one 'attempt' = 3 timeouts + back-off", "OpenAI SDK "
                                                                            "max_retries",
         "O3 total budget"],
        ["4", "Random failures gave none", "'20 % timeouts' run had 0 timeouts", "seed 0: first "
                                                                                  "20 draws > 0.2",
         "exact every-n-th failures"],
        ["5", "Profiler thread blind spots", "pyinstrument showed only 'waiting for future'",
         "it samples one thread", "py-spy --threads --idle (needs sudo on macOS)"],
        ["6", "Interactive profiler hung the script", "memray tree never returned",
         "full-screen viewer waits for keys", "memray summary"],
        ["7", "Scary allocation count", "333,000 SSL allocations", "one-time start-up",
         "count directly before believing"],
        ["8", "JSON pasted as Python", "would crash on Kaggle (false / null)", "syntax check "
                                                                                "passed",
         "embed as JSON string; test runs the cell"],
        ["9", "Kaggle run 1: vLLM would not start", "'aimv2' already used", "unpinned "
                                                                           "transformers 5.24",
         "pin transformers 4.53; import the server module at install"],
        ["10", "Kaggle: Python 3.13 image", "no vLLM 0.9.2 wheel", "vLLM ≤ 0.9.2 needs < 3.13",
         "separate Python 3.12 env with uv"],
        ["11", "Kaggle run 2: every experiment failed", "'module' object is not callable",
         "import bench replaced the bench() helper", "rename; end-to-end notebook test on the "
                                                    "mock"],
        ["12", "Kaggle run 3: chain prompts timed out", "69 / 240 answered, GPU 2–9 % busy",
         "xgrammar cannot do maxLength / format → outlines, ~90 s per request",
         "--guided-decoding-backend guidance"],
        ["13", "Kaggle run 3: 2 h lost", "sweep continued while failing", "no stop rule",
         "bench.py --stop-error-rate 0.5"],
        ["14", "A4 crash", "LLVM 'Unsupported rounding mode'", "Triton kernel on CC 7.5",
         "documented as a T4 limitation"],
        ["15", "Flaky SQL comparison", "different rows at LIMIT", "exact distance ties",
         "tie-aware check"],
        ["16", "Proxy slowed E5", "E5 15 → 28 ms at 20 ms RTT", "proxy thread competes for "
                                                                "CPU",
         "affects all paths equally; noted"],
        ["17", "Truncated replies counted as OK", "p95 52–98 s with 0 errors",
         "HTTP 200 with finish_reason = length", "to add: count length as failure"],
        ["18", "Benchmark disturbed by our own tests", "explain p99 1.9 → 6.5 s; 35 ms per "
                                                      "token instead of 26",
         "full unit suite ran on the same laptop during the O5 'before' run",
         "rows discarded; both runs repeated on an idle machine"],
        ["19", "A cut-off reply is never repaired (G3)", "runaway attempt logged as 'error'",
         "SDK raises LengthFinishReasonError instead of returning the JSON",
         "goes to the fallback provider (sensible for a loop); log it as 'length' later"],
        ["20", "p99-based cap too tight for RAG", "Qwen p99 75 tokens → cap 96",
         "the prompt allows 120 words; a wordier model would be cut",
         "cap = max(p99 × 1.2, prompt's own limit)"],
    ], [0.3, 1.4, 1.5, 1.6, 1.6], caption="Table 9.1 · Problems, causes and fixes.")

    # ---- 10 limitations ---------------------------------------------------------------------
    story += h1("10 · Limitations and threats to validity")
    story.append(bullets([
        "<b>Mock LLM, not a real provider.</b> Application optimisations were measured against a "
        "deterministic mock (300 ms TTFT, 25 ms/token). Real Gemini / Groq latencies vary; the "
        "relative gains of O2, O3 and O4 depend on the provider's real call time and limits "
        "(O2 with 2 provider slots: 5.63 s, not 1.90 s).",
        "<b>Database parts faked in the mock scenarios.</b> The baseline shows retrieval and DB "
        "steps near 0 ms; only O6 measured real SQL. A full API baseline on a throwaway "
        "Postgres was not run.",
        "<b>Small samples, one run each.</b> 20 requests per path (5 for LangGraph, 3 for cold "
        "start, 30 prompts for A7). p95 / p99 from 20 samples are close to the maximum; small "
        "differences (O1 warm +1.8 %) are noise.",
        "<b>Laptop conditions.</b> A fanless MacBook Air can throttle in long runs; other "
        "processes were not isolated. The proxy for O6 ran in the same Python process.",
        "<b>Process CPU includes the mock.</b> process_cpu_ms counts every thread, including "
        "the in-process mock server; per-step thread CPU is the reliable figure.",
        "<b>Kaggle is shared hardware.</b> One run per configuration; no repeat for variance. "
        "Server start-up falls inside the first concurrency window of the GPU logs.",
        "<b>Not measured:</b> A4 prefix caching (crash on T4), TP2, a Groq development run, "
        "real Gemini timing.",
        "<b>O5 caps come from a 3B model and synthetic prompts.</b> Production replies (Gemini) "
        "may be longer; recompute the p99s from ai_execution_logs before switching the caps on.",
        "<b>Cost figures are an assumption</b> (one T4 at $0.526 / hour, AWS g4dn.xlarge "
        "on-demand list price); Kaggle itself is free.",
        "<b>Synthetic prompts</b> are shorter than production RAG prompts (≈ 416 vs ≈ 1,030 "
        "tokens), which favours prefill and KV capacity.",
        "<b>bench.py counts HTTP 200 as success</b>, so 23 truncated brief-parser replies in run "
        "4 are 'ok' in the tables above.",
    ]))

    # ---- 11 reproducibility -----------------------------------------------------------------
    story += h1("11 · Reproducibility")
    story += table(["What", "Command / location"], [
        ["Baseline + any flag", "backend/.venv/bin/python hpc/t2/scenarios.py --label X --set "
                                "name=value --item O2"],
        ["O4 scenario", "scenarios.py --only chain_cold_method --reject-rtt-ms 300 --set "
                        "ai_structured_mode=..."],
        ["O6 database bench", "hpc/t2/rag_db_bench.py (local Postgres only; refuses other "
                              "hosts)"],
        ["Load test", "hpc/t2/bench.py --file prompts/rag_prompts.jsonl --concurrency 1,4,8,16"],
        ["Profilers", "hpc/t2/profile.sh pyinstrument | memray | pyspy (sudo)"],
        ["Step report + waterfalls", "hpc/t2/report.py → hpc/t2/plots/"],
        ["GPU notebook", "hpc/t2/notebooks/vllm_t4.ipynb (built by build_vllm_t4.py), Kaggle "
                         "T4 x2, internet on"],
        ["O5 tokens and caps", "hpc/t2/prompt_tokens.py → hpc/t2/plots/o5_tokens.json"],
        ["O5 scenario", "scenarios.py --only brief,brief_runaway --chain-timeout 60 --set "
                        "ai_max_tokens_by_prompt=..."],
        ["This report", "hpc/t2/pdf_report/collect.py, then build_report.py"],
        ["Tests", "backend unit 1,636 passed (flags off); hpc/t2/tests 67 passed; ruff clean"],
    ], [1.4, 4.6], caption="Table 11.1 · How to reproduce.")
    story += table(["Flag", "Default", "Recommended"], [
        ["AI_CLIENT_CACHE", "off", "on"],
        ["AI_PARALLEL_EXPLAIN_WORKERS", "0", "≤ provider's concurrent limit (5 on our own vLLM)"],
        ["AI_CHAIN_TOTAL_BUDGET_SECONDS", "0 (none)", "above a normal call's p99"],
        ["AI_REPAIR_INVALID_JSON", "off", "on"],
        ["AI_STRUCTURED_MODE", "auto", "json_schema for Gemini and vLLM; function_calling for an "
                                       "endpoint that rejects json_schema"],
        ["RAG_FUSED_SQL", "off", "on for a cloud database"],
        ["RAG_RETRIEVAL_CACHE", "off", "on only if > ~30 % of questions repeat"],
        ["AI_MAX_TOKENS_BY_PROMPT", "empty", "knowledge_answer_v1=224, explain_match_v1=160, "
                                             "campaign_parser_v1=512 (after checking "
                                             "production p99s)"],
        ["vLLM --guided-decoding-backend", "auto", "guidance"],
    ], [2.0, 0.8, 3.2], caption="Table 11.2 · The flags. Switching them on in production is a "
                                "deployment decision.")

    # ---- appendix ---------------------------------------------------------------------------
    story.append(PageBreak())
    story += h1("Appendix · All measured rows (hpc/results.csv)")
    app_rows = []
    for r in SNAPSHOT["results_csv"]:
        def num(v: str) -> str:  # 5-digit values without decimals, so columns don't wrap
            try:
                f = float(v)
            except ValueError:
                return v
            return f"{f:.0f}" if f >= 1000 else v

        app_rows.append([r["item"], escape(r["setting"]), r["target"], r["concurrency"],
                         f"{r['ok']}/{r['n']}", *(num(r[k]) for k in (
                             "p50", "p95", "p99", "ttft_p50", "tpot_ms", "tok_s", "req_s"))])
    story += table(["Item", "Setting", "Target", "c", "ok/n", "p50 ms", "p95 ms", "p99 ms",
                    "TTFT p50", "TPOT", "tok/s", "req/s"], app_rows,
                   [0.75, 2.25, 0.62, 0.3, 0.5, 0.6, 0.6, 0.6, 0.55, 0.55, 0.6, 0.55],
                   "lllrrrrrrrrr", small=True, caption=f"Table A.1 · {len(app_rows)} rows. "
                                                       "Targets: openai = an "
                                   "OpenAI-compatible server (mock or vLLM), inproc = the app's "
                                   "code in-process with the mock, pg-local = the O6 database "
                                   "bench, hf = Hugging Face baseline.")

    doc = SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=18 * mm, bottomMargin=16 * mm,
                            title="HPC Topic 2 · LLM Serving and Profiling Report",
                            author="BrandBridge AI capstone team",
                            subject="Profiling and optimisation of BrandBridge AI's LLM paths")
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return OUT


def check_glyphs() -> None:
    """Fail if any character in the source has no glyph in the fonts we use."""
    from fontTools.ttLib import TTFont as FT

    body = set(FT(str(FONT_DIR / "Arial Unicode.ttf")).getBestCmap())
    bold = set(FT(str(FONT_DIR / "Arial Bold.ttf")).getBestCmap())
    text = Path(__file__).read_text()
    missing = sorted({c for c in text if ord(c) > 126 and ord(c) not in body})
    if missing:
        raise SystemExit(f"no glyph in the body font for: {missing}")
    weak = sorted({c for c in text if ord(c) > 126 and ord(c) not in bold})
    if weak:
        print("note: not in the bold font (keep out of bold text):", "".join(weak))


if __name__ == "__main__":
    check_glyphs()
    path = build()
    print(f"{path}: {path.stat().st_size // 1024} KB")
