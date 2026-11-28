"""Small SVG charts for the final report (no plotting library, as in Phase 5)."""

from html import escape

COLORS = {
    "A": "#1f77b4",
    "B": "#ff7f0e",
    "B+": "#d62728",
    "C1": "#2ca02c",
    "C2": "#17becf",
    "C": "#2ca02c",
    "A char": "#9467bd",
    "production": "#7f7f7f",
    "reference": "#bcbd22",
    "validation": "#9ecae1",
    "test": "#3182bd",
}
PALETTE = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#7f7f7f"]


def color(name: str, i: int = 0) -> str:
    for k in sorted(COLORS, key=len, reverse=True):
        if name.startswith(k):
            return COLORS[k]
    return PALETTE[i % len(PALETTE)]


def _head(W: int, H: int, title: str) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
        'font-family="sans-serif" font-size="11">',
        f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
        f'<text x="{W / 2}" y="16" text-anchor="middle" font-weight="bold">{escape(title)}</text>',
    ]


def dot_ci(rows: list[dict], title: str, xlabel: str, *, lo: float, hi: float,
           zero: bool = False, ticks: int = 5) -> str:  # fmt: skip
    """Horizontal dot + 95% CI per row: {label, value, ci95?, color?, bold?}."""
    L, R, T, row_h = 170, 20, 30, 22
    W, H = 560, T + row_h * len(rows) + 40
    pw = W - L - R

    def px(x: float) -> float:
        return L + (min(max(x, lo), hi) - lo) / (hi - lo) * pw

    out = _head(W, H, title)
    for k in range(ticks + 1):
        v = lo + (hi - lo) * k / ticks
        out.append(
            f'<line x1="{px(v):.1f}" y1="{T}" x2="{px(v):.1f}" y2="{H - 34}" stroke="#eee"/>'
        )
        out.append(f'<text x="{px(v):.1f}" y="{H - 20}" text-anchor="middle">{v:.2f}</text>')
    if zero and lo < 0 < hi:
        out.append(f'<line x1="{px(0):.1f}" y1="{T}" x2="{px(0):.1f}" y2="{H - 34}" stroke="#555" '
                   'stroke-dasharray="4 3"/>')  # fmt: skip
    out.append(f'<text x="{L + pw / 2}" y="{H - 5}" text-anchor="middle">{escape(xlabel)}</text>')
    for i, r in enumerate(rows):
        y = T + row_h * i + row_h / 2
        c = r.get("color") or color(r["label"], i)
        weight = ' font-weight="bold"' if r.get("bold") else ""
        out.append(f'<text x="{L - 6}" y="{y + 4:.1f}" text-anchor="end"{weight}>{escape(r["label"])}</text>')  # fmt: skip
        if r.get("ci95"):
            a, b = r["ci95"]
            out.append(f'<line x1="{px(a):.1f}" y1="{y:.1f}" x2="{px(b):.1f}" y2="{y:.1f}" '
                       f'stroke="{c}" stroke-width="2"/>')  # fmt: skip
        out.append(f'<circle cx="{px(r["value"]):.1f}" cy="{y:.1f}" r="4" fill="{c}"/>')
        out.append(f'<text x="{W - 4}" y="{y + 4:.1f}" text-anchor="end" fill="#444">{r["value"]:.3f}</text>')  # fmt: skip
    out.append("</svg>")
    return "\n".join(out) + "\n"


def grouped_bars(cats: list[str], series: dict[str, list[float | None]], title: str,
                 ylabel: str, *, ymax: float = 1.0) -> str:  # fmt: skip
    L, B, T, R = 48, 70, 40, 12
    W = max(420, 60 + 70 * len(cats))
    H = 320
    pw, ph = W - L - R, H - B - T
    gw = pw / len(cats)
    bw = gw * 0.8 / max(1, len(series))
    out = _head(W, H, title)
    for k in range(6):
        y = T + ph - ph * k / 5
        out.append(f'<line x1="{L}" y1="{y:.1f}" x2="{W - R}" y2="{y:.1f}" stroke="#eee"/>')
        out.append(f'<text x="{L - 4}" y="{y + 4:.1f}" text-anchor="end">{ymax * k / 5:.2f}</text>')
    out.append(f'<text x="12" y="{T + ph / 2}" text-anchor="middle" '
               f'transform="rotate(-90 12 {T + ph / 2})">{escape(ylabel)}</text>')  # fmt: skip
    for j, (name, vals) in enumerate(series.items()):
        c = color(name, j)
        out.append(f'<rect x="{L + 8 + 110 * j}" y="24" width="10" height="10" fill="{c}"/>')
        out.append(f'<text x="{L + 22 + 110 * j}" y="33">{escape(name)}</text>')
        for i, v in enumerate(vals):
            if v is None:
                continue
            h = ph * min(v, ymax) / ymax
            x = L + gw * i + gw * 0.1 + bw * j
            out.append(f'<rect x="{x:.1f}" y="{T + ph - h:.1f}" width="{bw:.1f}" height="{h:.1f}" fill="{c}"/>')  # fmt: skip
    for i, cat in enumerate(cats):
        x = L + gw * i + gw / 2
        out.append(f'<text x="{x:.1f}" y="{T + ph + 14}" text-anchor="end" '
                   f'transform="rotate(-30 {x:.1f} {T + ph + 14})">{escape(cat)}</text>')  # fmt: skip
    out.append("</svg>")
    return "\n".join(out) + "\n"


def lines(series: dict[str, list[tuple[float, float]]], title: str, xlabel: str, ylabel: str,
          *, xticks: list[float], xlabels: list[str] | None = None, ymin: float = 0.0,
          ymax: float = 1.0, dashed: set[str] | None = None) -> str:  # fmt: skip
    """Line chart; x positions are spaced evenly by tick index (ticks need not be linear)."""
    L, B, T, R = 48, 40, 28, 150
    W, H = 560, 320
    pw, ph = W - L - R, H - B - T
    pos = {x: i for i, x in enumerate(xticks)}

    def px(x: float, y: float) -> tuple[float, float]:
        i = pos[x] / max(1, len(xticks) - 1)
        return L + i * pw, T + ph - (min(max(y, ymin), ymax) - ymin) / (ymax - ymin) * ph

    out = _head(W, H, title)
    out.append(f'<rect x="{L}" y="{T}" width="{pw}" height="{ph}" fill="none" stroke="#999"/>')
    for k in range(6):
        v = ymin + (ymax - ymin) * k / 5
        _, y = px(xticks[0], v)
        out.append(f'<text x="{L - 4}" y="{y + 4:.1f}" text-anchor="end">{v:.2f}</text>')
    for i, x in enumerate(xticks):
        X, _ = px(x, ymin)
        lab = xlabels[i] if xlabels else f"{x:g}"
        out.append(f'<text x="{X:.1f}" y="{T + ph + 14}" text-anchor="middle">{escape(lab)}</text>')
    out.append(f'<text x="{L + pw / 2}" y="{H - 6}" text-anchor="middle">{escape(xlabel)}</text>')
    out.append(f'<text x="12" y="{T + ph / 2}" text-anchor="middle" '
               f'transform="rotate(-90 12 {T + ph / 2})">{escape(ylabel)}</text>')  # fmt: skip
    for j, (name, pts) in enumerate(series.items()):
        c = PALETTE[j % len(PALETTE)]
        dash = ' stroke-dasharray="5 3"' if dashed and name in dashed else ""
        path = " ".join(f"{a:.1f},{b:.1f}" for a, b in (px(*p) for p in pts))
        out.append(f'<polyline points="{path}" fill="none" stroke="{c}" stroke-width="2"{dash}/>')
        for a, b in (px(*p) for p in pts):
            out.append(f'<circle cx="{a:.1f}" cy="{b:.1f}" r="2.5" fill="{c}"/>')
        out.append(f'<text x="{L + pw + 8}" y="{T + 12 + 14 * j}" fill="{c}">{escape(name)}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def stacked_bars(cats: list[str], series: dict[str, list[int]], title: str, ylabel: str) -> str:
    L, B, T, R = 48, 60, 28, 170
    W, H = 600, 320
    pw, ph = W - L - R, H - B - T
    totals = [sum(s[i] for s in series.values()) for i in range(len(cats))]
    ymax = max(10, -(-max(totals + [1]) // 10) * 10)
    gw = pw / len(cats)
    out = _head(W, H, title)
    for k in range(6):
        y = T + ph - ph * k / 5
        out.append(f'<line x1="{L}" y1="{y:.1f}" x2="{L + pw}" y2="{y:.1f}" stroke="#eee"/>')
        out.append(f'<text x="{L - 4}" y="{y + 4:.1f}" text-anchor="end">{ymax * k / 5:.0f}</text>')
    out.append(f'<text x="12" y="{T + ph / 2}" text-anchor="middle" '
               f'transform="rotate(-90 12 {T + ph / 2})">{escape(ylabel)}</text>')  # fmt: skip
    base = [0.0] * len(cats)
    for j, (name, vals) in enumerate(series.items()):
        c = PALETTE[j % len(PALETTE)]
        out.append(f'<rect x="{L + pw + 10}" y="{T + 14 * j}" width="10" height="10" fill="{c}"/>')
        out.append(f'<text x="{L + pw + 24}" y="{T + 9 + 14 * j}">{escape(name)}</text>')
        for i, v in enumerate(vals):
            h = ph * v / ymax
            y = T + ph - ph * base[i] / ymax - h
            out.append(f'<rect x="{L + gw * i + gw * 0.15:.1f}" y="{y:.1f}" width="{gw * 0.7:.1f}" '
                       f'height="{h:.1f}" fill="{c}"/>')  # fmt: skip
            base[i] += v
    for i, cat in enumerate(cats):
        x = L + gw * i + gw / 2
        out.append(f'<text x="{x:.1f}" y="{T + ph + 14}" text-anchor="middle">{escape(cat)}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"
