"""Charts for the HPC Topic 2 PDF report (matplotlib, PNG at 200 dpi).

Palette: the validated categorical palette used by ``report.py`` (light mode, since the PDF is
printed). Before / after pairs use a neutral grey for "before" and blue for "after". One axis per
chart; two measures of different scale go in two panels, never a second y-axis.
"""

from __future__ import annotations

import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

BLUE, ORANGE, AQUA, YELLOW, MAGENTA, GREEN, VIOLET, RED = (
    "#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948")
GREY, INK, INK2, GRID = "#9a998f", "#0b0b0b", "#52514e", "#e6e5e1"
BEFORE, AFTER = GREY, BLUE

plt.rcParams.update({
    "font.family": "Arial", "font.size": 9, "axes.titlesize": 10, "axes.titleweight": "bold",
    "axes.labelsize": 9, "axes.edgecolor": INK2, "axes.labelcolor": INK2, "xtick.color": INK2,
    "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
    "legend.frameon": False, "legend.fontsize": 8, "figure.dpi": 200, "savefig.dpi": 200,
    "axes.titlelocation": "left", "axes.titlepad": 8,
})


def _save(fig, out: Path, name: str) -> Path:
    path = out / f"{name}.png"
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


def where_time_goes(paths: list[tuple[str, dict]], out: Path) -> Path:
    """Stacked horizontal bars: share of mean request time per category (baseline)."""
    cats = [("TTFT", BLUE), ("Decode", ORANGE), ("Failed / retried", RED), ("Set-up", AQUA),
            ("Other", GREY)]
    fig, ax = plt.subplots(figsize=(7.2, 2.6))
    labels = [p for p, _ in paths]
    for i, (_, shares) in enumerate(paths):
        left = 0.0
        for name, color in cats:
            v = shares.get(name, 0)
            ax.barh(i, v, left=left, color=color, edgecolor="white", linewidth=1.5, height=0.62)
            if v >= 6:
                ax.text(left + v / 2, i, f"{v:.0f}%", ha="center", va="center",
                        fontsize=7.5, color="white", fontweight="bold")
            left += v
    ax.set_yticks(range(len(labels)), labels)
    ax.invert_yaxis()
    ax.set_xlim(0, 100)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.grid(axis="y", visible=False)
    ax.set_title("Where the time goes · baseline, mock LLM (300 ms TTFT, 25 ms/token)")
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for _, c in cats]
    ax.legend(handles, [n for n, _ in cats], ncol=5, loc="upper center",
              bbox_to_anchor=(0.5, -0.18))
    return _save(fig, out, "fig_where_time_goes")


def decode_share(out: Path) -> Path:
    rows = [(20, 369, 535), (60, 320, 1586), (160, 326, 4232)]
    fig, ax = plt.subplots(figsize=(7.2, 2.4))
    x = range(len(rows))
    ttft = [r[1] for r in rows]
    dec = [r[2] for r in rows]
    ax.bar(x, ttft, color=BLUE, width=0.55, label="TTFT", edgecolor="white", linewidth=1.5)
    ax.bar(x, dec, bottom=ttft, color=ORANGE, width=0.55, label="Decode", edgecolor="white",
           linewidth=1.5)
    for i, (_, t, d) in enumerate(rows):
        ax.text(i, t + d + 60, f"{t + d:,} ms · decode {d / (t + d):.0%}", ha="center",
                fontsize=7.5, color=INK)
    ax.set_xticks(list(x), [f"{r[0]} output tokens" for r in rows])
    ax.set_ylabel("ms")
    ax.set_ylim(0, 5200)
    ax.grid(axis="x", visible=False)
    ax.set_title("Output length drives latency (mock LLM, P5)")
    ax.legend(loc="upper left")
    return _save(fig, out, "fig_decode_share")


def queueing(rows: list[dict], out: Path) -> Path:
    conc = [int(r["concurrency"]) for r in rows]
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.2, 2.5))
    a.plot(conc, [float(r["p50"]) / 1000 for r in rows], color=BLUE, marker="o", lw=2,
           label="p50 latency")
    a.plot(conc, [float(r["ttft_p50"]) / 1000 for r in rows], color=ORANGE, marker="o", lw=2,
           label="TTFT p50")
    a.set_title("Latency (s)")
    a.set_xlabel("concurrent requests")
    a.legend()
    b.plot(conc, [float(r["req_s"]) for r in rows], color=AQUA, marker="o", lw=2)
    b.set_title("Throughput (requests / s)")
    b.set_xlabel("concurrent requests")
    b.set_ylim(0, 1.4)
    for ax in (a, b):
        ax.set_xticks(conc)
    fig.suptitle("Queueing on a server that runs 4 requests at once (mock, A0)", x=0.01,
                 ha="left", fontsize=10, fontweight="bold", y=1.04)
    fig.tight_layout()
    return _save(fig, out, "fig_queueing")


def pyspy(out: Path) -> Path:
    rows = [("Idle pool threads waiting for work", 56), ("Caller waiting for its future", 16),
            ("In-process mock server event loop", 14), ("Socket read: model reply arriving", 13),
            ("Python doing real work (incl. imports)", 1)]
    fig, ax = plt.subplots(figsize=(7.2, 2.1))
    y = range(len(rows))
    bars = ax.barh(list(y), [r[1] for r in rows], color=[GREY, GREY, GREY, BLUE, ORANGE],
                   height=0.6)
    for b_, r in zip(bars, rows, strict=True):
        ax.text(b_.get_width() + 0.8, b_.get_y() + b_.get_height() / 2, f"{r[1]}%",
                va="center", fontsize=7.5)
    ax.set_yticks(list(y), [r[0] for r in rows])
    ax.invert_yaxis()
    ax.set_xlim(0, 65)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.grid(axis="y", visible=False)
    ax.set_title("py-spy, all threads, 60 s under load: share of 488 thread-seconds")
    return _save(fig, out, "fig_pyspy")


def before_after_panels(panels: list[dict], out: Path, name: str, title: str,
                        cols: int = 4) -> Path:
    """Small multiples: one panel per optimisation, before vs after, own scale each."""
    rows = math.ceil(len(panels) / cols)
    fig, axes = plt.subplots(rows, cols, figsize=(7.2 if cols <= 4 else 8.6, 2.25 * rows),
                             squeeze=False)
    for ax, p in zip(axes.flat, panels, strict=False):
        vals = [p["before"], p["after"]]
        bars = ax.bar([0, 1], vals, color=[BEFORE, AFTER], width=0.6)
        unit = p.get("unit", "ms")
        fmt = p.get("fmt", "{:,.0f}")
        for b_, v in zip(bars, vals, strict=True):
            ax.annotate(fmt.format(v), (b_.get_x() + b_.get_width() / 2, v), xytext=(0, 2),
                        textcoords="offset points", ha="center", fontsize=7.5)
        ax.set_xticks([0, 1], [p.get("before_label", "before"), p.get("after_label", "after")])
        ax.set_ylim(0, max(vals) * 1.25)
        ax.set_title(p["title"], fontsize=8.5)
        ax.set_ylabel(unit)
        ax.grid(axis="x", visible=False)
        change = (p["after"] - p["before"]) / p["before"] * 100
        ax.text(0.5, 0.93, f"{change:+.0f}%", transform=ax.transAxes, ha="center",
                fontsize=8, fontweight="bold", color=GREEN if (change < 0) == p.get(
                    "lower_better", True) else RED)
    for ax in list(axes.flat)[len(panels):]:
        ax.set_visible(False)
    fig.suptitle(title, x=0.01, ha="left", fontsize=10, fontweight="bold", y=1.02)
    fig.tight_layout()
    return _save(fig, out, name)


def waterfalls(before: list[dict], after: list[dict], out: Path) -> Path:
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.8), sharex=True)
    for ax, steps, title in ((axes[0], before, "Before: one after another (p50 9.34 s)"),
                             (axes[1], after, "After O2, 5 workers (p50 1.90 s)")):
        items = [s for s in steps if ".item[" in s["name"] or s["depth"] == 0]
        items = [s for s in items if s["wall_ms"] >= 1]
        for i, s in enumerate(items):
            is_item = ".item[" in s["name"]
            ax.barh(i, s["wall_ms"] / 1000, left=s["start_ms"] / 1000,
                    color=ORANGE if is_item else GREY, height=0.6)
        labels = [s["name"].replace("graph.generate_explanation", "explain")
                  .replace("graph.", "") for s in items]
        ax.set_yticks(range(len(items)), labels, fontsize=7)
        ax.invert_yaxis()
        ax.set_title(title, fontsize=8.5)
        ax.set_xlabel("seconds since request start")
        ax.grid(axis="y", visible=False)
    fig.suptitle("LangGraph start, median request: the serial staircase vs overlapped calls",
                 x=0.01, ha="left", fontsize=10, fontweight="bold", y=1.03)
    fig.tight_layout()
    return _save(fig, out, "fig_o2_waterfall")


def o6(rows: list[dict], out: Path) -> Path:
    paths = [("classic", GREY), ("fused", BLUE), ("cache-miss", YELLOW), ("cache-hit", AQUA)]
    rtts = ["0", "1", "20"]
    fig, axes = plt.subplots(1, 3, figsize=(7.2, 2.5))
    for ax, rtt in zip(axes, rtts, strict=True):
        vals = []
        for p, _ in paths:
            r = next(x for x in rows if x["setting"].startswith(f"{p} rtt{rtt}ms"))
            vals.append(float(r["p50"]))
        bars = ax.bar(range(4), vals, color=[c for _, c in paths], width=0.65)
        for b_, v in zip(bars, vals, strict=True):
            ax.annotate(f"{v:.1f}", (b_.get_x() + b_.get_width() / 2, v), xytext=(0, 2),
                        textcoords="offset points", ha="center", fontsize=7)
        ax.set_xticks(range(4), ["classic\n5 stmts", "fused\n2", "miss\n3", "hit\n1"],
                      fontsize=7)
        ax.set_title(f"DB round trip {rtt} ms", fontsize=8.5)
        ax.set_ylim(0, max(vals) * 1.22)
        ax.grid(axis="x", visible=False)
    axes[0].set_ylabel("search p50 (ms)")
    fig.suptitle("O6 · RAG search latency by path and database distance (90 searches each)",
                 x=0.01, ha="left", fontsize=10, fontweight="bold", y=1.03)
    fig.tight_layout()
    return _save(fig, out, "fig_o6")


def improvement(rows: list[tuple[str, float]], out: Path) -> Path:
    fig, ax = plt.subplots(figsize=(7.2, 0.32 * len(rows) + 0.8))
    y = range(len(rows))
    vals = [r[1] for r in rows]
    bars = ax.barh(list(y), vals, color=[BLUE if v > 0 else RED for v in vals], height=0.6)
    for b_, v in zip(bars, vals, strict=True):
        ax.text(v + (1 if v >= 0 else -1), b_.get_y() + b_.get_height() / 2, f"{v:.0f}%",
                va="center", ha="left" if v >= 0 else "right", fontsize=7.5)
    ax.set_yticks(list(y), [r[0] for r in rows], fontsize=7.5)
    ax.invert_yaxis()
    ax.axvline(0, color=INK2, lw=0.8)
    ax.set_xlim(min(0, min(vals)) - 12, 110)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.grid(axis="y", visible=False)
    ax.set_title("Latency reduction at p50 (positive = faster); see Table 8.1")
    return _save(fig, out, "fig_improvement")


def throughput(a2: list[dict], a3_small: list[dict], a3_big: list[dict], usl: tuple,
               out: Path) -> Path:
    lam, sig, kap = usl
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.2, 2.8))
    for rows, label, color in ((a3_small, "1.5B fp16", ORANGE), (a2, "3B fp16", BLUE),
                               (a3_big, "7B AWQ int4", AQUA)):
        c = [int(r["concurrency"]) for r in rows]
        a.plot(c, [float(r["tok_s"]) for r in rows], marker="o", lw=2, color=color,
               label=label)
        b.plot(c, [float(r["p50"]) / 1000 for r in rows], marker="o", lw=2, color=color,
               label=label)
    xs = [2 ** (i / 20) for i in range(101)]
    a.plot(xs, [21.369 * x / (1 + sig * (x - 1) + kap * x * (x - 1)) for x in xs], ls="--",
           color=BLUE, lw=1.2, label="USL fit (3B)")
    for ax in (a, b):
        ax.set_xscale("log", base=2)
        ax.set_xticks([1, 4, 8, 16, 32], ["1", "4", "8", "16", "32"])
        ax.set_xlabel("concurrent requests")
    a.set_title("Output tokens / s")
    b.set_title("p50 latency (s)")
    a.legend(fontsize=7)
    fig.suptitle("vLLM 0.9.2 on one Tesla T4: continuous batching (A2) and model size (A3)",
                 x=0.01, ha="left", fontsize=10, fontweight="bold", y=1.03)
    fig.tight_layout()
    return _save(fig, out, "fig_throughput")


def ttft_tpot(a2: list[dict], chain: list[dict], out: Path) -> Path:
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.2, 2.5))
    for rows, label, color in ((a2, "RAG prompts", BLUE), (chain, "chain prompts (guided)",
                                                           ORANGE)):
        c = [int(r["concurrency"]) for r in rows]
        a.plot(c, [float(r["ttft_p50"]) / 1000 for r in rows], marker="o", lw=2, color=color,
               label=label)
        b.plot(c, [float(r["tpot_ms"]) for r in rows], marker="o", lw=2, color=color,
               label=label)
    for ax in (a, b):
        ax.set_xscale("log", base=2)
        ax.set_xticks([1, 4, 8, 16, 32], ["1", "4", "8", "16", "32"])
        ax.set_xlabel("concurrent requests")
    a.set_title("TTFT p50 (s)")
    b.set_title("Time per output token (ms)")
    a.legend(fontsize=7)
    fig.suptitle("3B fp16 on the T4: queueing shows in TTFT, batching in TPOT", x=0.01,
                 ha="left", fontsize=10, fontweight="bold", y=1.03)
    fig.tight_layout()
    return _save(fig, out, "fig_ttft_tpot")


def cost(rows: list[tuple[str, float]], out: Path) -> Path:
    fig, ax = plt.subplots(figsize=(7.2, 0.3 * len(rows) + 0.8))
    y = range(len(rows))
    bars = ax.barh(list(y), [r[1] for r in rows], color=BLUE, height=0.6)
    for b_, r in zip(bars, rows, strict=True):
        ax.text(b_.get_width() * 1.02 + 0.005, b_.get_y() + b_.get_height() / 2,
                f"\\${r[1]:.3f}", va="center", fontsize=7.5)
    ax.set_yticks(list(y), [r[0] for r in rows], fontsize=7.5)
    ax.invert_yaxis()
    ax.set_xlim(0, max(r[1] for r in rows) * 1.2)
    ax.grid(axis="y", visible=False)
    ax.set_title(r"US\$ per 1,000 answers (one T4 at \$0.526 / hour, assumption)")
    return _save(fig, out, "fig_cost")


def gpu_util(run3: list[dict], run4: list[dict], out: Path) -> Path:
    fig, ax = plt.subplots(figsize=(7.2, 2.4))
    series = [([w for w in run3 if w["setting"] == "3b-fp16" and w["concurrency"] > 1],
               "RAG prompts (run 3)", BLUE),
              ([w for w in run3 if w["setting"] == "3b-fp16-chain"],
               "chain prompts, outlines fallback (run 3)", RED),
              ([w for w in run4 if "chain" in w["setting"]],
               "chain prompts, llguidance (run 4)", AQUA)]
    width = 0.26
    levels = [1, 4, 8, 16, 32]
    for k, (rows, label, color) in enumerate(series):
        vals = [next((w["util_pct"] for w in rows if w["concurrency"] == c), float("nan"))
                for c in levels]
        xs = [i + (k - 1) * width for i in range(len(levels))]
        bars = ax.bar(xs, vals, width=width, color=color, label=label)
        for b_, v in zip(bars, vals, strict=True):
            if v == v:
                ax.annotate(f"{v:.0f}", (b_.get_x() + b_.get_width() / 2, v), xytext=(0, 1),
                            textcoords="offset points", ha="center", fontsize=6.5)
    ax.set_xticks(range(len(levels)), [f"c = {c}" for c in levels])
    ax.set_ylim(0, 85)
    ax.set_ylabel("GPU 0 busy (%)")
    ax.grid(axis="x", visible=False)
    ax.legend(fontsize=7, ncol=3, loc="upper center", bbox_to_anchor=(0.5, -0.12))
    ax.set_title("nvidia-smi: GPU utilisation per concurrency level")
    return _save(fig, out, "fig_gpu_util")


def a7(summary: dict, out: Path) -> Path:
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.2, 2.2))
    modes = [("guided", "guided json_schema"), ("free", "schema in prompt")]
    va = [summary[m]["valid_first_try"] * 100 for m, _ in modes]
    la = [summary[m]["mean_latency_ms"] / 1000 for m, _ in modes]
    for ax, vals, title, fmt in ((a, va, "Valid on the first try (%)", "{:.1f}%"),
                                 (b, la, "Mean latency (s)", "{:.2f} s")):
        bars = ax.bar([0, 1], vals, color=[BLUE, ORANGE], width=0.55)
        for b_, v in zip(bars, vals, strict=True):
            ax.annotate(fmt.format(v), (b_.get_x() + b_.get_width() / 2, v), xytext=(0, 2),
                        textcoords="offset points", ha="center", fontsize=7.5)
        ax.set_xticks([0, 1], [m for _, m in modes])
        ax.set_title(title, fontsize=8.5)
        ax.set_ylim(0, max(vals) * 1.25)
        ax.grid(axis="x", visible=False)
    fig.suptitle("A7 · guided JSON vs JSON asked for in the prompt (Qwen2.5-3B, 30 prompts each)",
                 x=0.01, ha="left", fontsize=10, fontweight="bold", y=1.05)
    fig.tight_layout()
    return _save(fig, out, "fig_a7")


def a5(out: Path) -> Path:
    util = [0.60, 0.75, 0.90]
    blocks = [2726, 6703, 10679]
    est = [10.65, 26.18, 41.71]
    tok = [112.9, 106.0, 102.2]
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.2, 2.3))
    bars = a.bar(range(3), est, color=BLUE, width=0.55)
    for b_, v, k in zip(bars, est, blocks, strict=True):
        a.annotate(f"{v:.1f}×\n({k:,} blocks)", (b_.get_x() + b_.get_width() / 2, v),
                   xytext=(0, 2), textcoords="offset points", ha="center", fontsize=7)
    a.axhline(32, color=RED, lw=1, ls="--")
    a.text(-0.4, 33.5, "32 requests in flight", color=RED, fontsize=7, ha="left")
    a.set_ylim(0, 58)
    a.set_title("vLLM's max-concurrency estimate (4,096 tok)", fontsize=8.5)
    bars = b.bar(range(3), tok, color=AQUA, width=0.55)
    for b_, v in zip(bars, tok, strict=True):
        b.annotate(f"{v:.1f}", (b_.get_x() + b_.get_width() / 2, v), xytext=(0, 2),
                   textcoords="offset points", ha="center", fontsize=7.5)
    b.set_ylim(0, 140)
    b.set_title("Output tokens / s at c = 32 (0 preemptions)", fontsize=8.5)
    for ax in (a, b):
        ax.set_xticks(range(3), [f"gpu-mem {u:.2f}" for u in util])
        ax.grid(axis="x", visible=False)
    fig.suptitle("A5 · KV-cache memory is not the limit for our short prompts", x=0.01,
                 ha="left", fontsize=10, fontweight="bold", y=1.04)
    fig.tight_layout()
    return _save(fig, out, "fig_a5")


def chain_items(samples: list[dict], out: Path) -> Path:
    names = {0: "explain", 1: "explain", 2: "explain", 3: "explain", 4: "brief #1",
             5: "brief #2", 6: "brief #3", 7: "agreement", 8: "agreement", 9: "agreement"}
    groups: dict[str, list[float]] = {}
    for s in samples:
        if s["concurrency"] == 1:
            groups.setdefault(names[s["index"] % 10], []).append(s["e2e_ms"] / 1000)
    order = ["explain", "agreement", "brief #1", "brief #3", "brief #2"]
    fig, ax = plt.subplots(figsize=(7.2, 2.1))
    import statistics
    med = [statistics.median(groups[g]) for g in order]
    bars = ax.barh(range(len(order)), med, color=[BLUE, BLUE, BLUE, BLUE, RED], height=0.6)
    for b_, v in zip(bars, med, strict=True):
        ax.text(v + 0.5, b_.get_y() + b_.get_height() / 2, f"{v:.1f} s", va="center",
                fontsize=7.5)
    ax.set_yticks(range(len(order)), order)
    ax.invert_yaxis()
    ax.set_xlim(0, max(med) * 1.2)
    ax.grid(axis="y", visible=False)
    ax.set_title("Chain prompts at c = 1, median latency per prompt (brief #2 hits 1,200 tokens)")
    return _save(fig, out, "fig_chain_items")
