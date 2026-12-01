"""In-process stack sampler: py-spy's idea without attaching from outside (no sudo).

py-spy cannot attach to the python.org interpreter on macOS (hardened runtime blocks
task_for_pid even for root), so this samples from inside the API process instead: a daemon thread
reads ``sys._current_frames()`` every ``1/rate`` s and counts each thread's stack.

Outputs (``write``):
  stacks_all.folded     every thread, every sample (wall clock, includes idle threads)
  stacks_busy.folded    only stacks that contain app code (requests in progress)
  flame_busy.svg        flame graph of stacks_busy (open in a browser)
  flame_all.svg         flame graph of stacks_all
The .folded files are Brendan Gregg's collapsed format; speedscope.app opens them directly.

Cost: one dictionary walk per thread per sample while holding the GIL (about 1-3 % at 100 Hz
with ~40 threads). Frames are recorded as ``file:function`` with paths shortened to
``backend/app/...`` or ``pkg/module.py``.
"""

from __future__ import annotations

import collections
import html
import os
import sys
import threading
import time
from pathlib import Path

OUR = os.sep + "app" + os.sep


def _short(filename: str) -> str:
    if OUR in filename and "site-packages" not in filename:
        return "app/" + filename.split(OUR, 1)[1]
    if "site-packages" + os.sep in filename:
        return filename.split("site-packages" + os.sep, 1)[1]
    return os.path.basename(filename)


class StackSampler:
    def __init__(self, rate_hz: float = 100.0):
        self.interval = 1.0 / rate_hz
        self.counts: collections.Counter[str] = collections.Counter()
        self.samples = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.started = self.stopped = 0.0

    def start(self) -> None:
        self.counts.clear()
        self.samples = 0
        self._stop.clear()
        self.started = time.time()
        self._thread = threading.Thread(target=self._run, name="stack-sampler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        self.stopped = time.time()

    def _run(self) -> None:
        me = threading.get_ident()
        names = {}
        while not self._stop.is_set():
            t0 = time.perf_counter()
            for t in threading.enumerate():
                names[t.ident] = t.name
            for ident, frame in sys._current_frames().items():
                if ident == me:
                    continue
                parts = []
                f = frame
                while f is not None:
                    code = f.f_code
                    parts.append(f"{_short(code.co_filename)}:{code.co_name}")
                    f = f.f_back
                parts.reverse()
                kind = "worker" if names.get(ident, "").startswith(("AnyIO", "anyio")) else \
                    ("main" if names.get(ident) == "MainThread" else "other")
                self.counts[f"thread:{kind};" + ";".join(parts)] += 1
            self.samples += 1
            time.sleep(max(0.0, self.interval - (time.perf_counter() - t0)))

    def write(self, out: Path, prefix: str = "") -> dict:
        out.mkdir(parents=True, exist_ok=True)
        busy = collections.Counter({k: v for k, v in self.counts.items() if ";app/" in k})
        for name, data in (("all", self.counts), ("busy", busy)):
            (out / f"{prefix}stacks_{name}.folded").write_text(
                "\n".join(f"{k} {v}" for k, v in data.most_common()) + "\n")
            flame_svg(data, out / f"{prefix}flame_{name}.svg",
                      f"{'Requests in progress' if name == 'busy' else 'All threads'} - "
                      f"{self.samples} samples at {1 / self.interval:.0f} Hz over "
                      f"{self.stopped - self.started:.0f} s")
        info = {"samples": self.samples, "stacks_all": sum(self.counts.values()),
                "stacks_busy": sum(busy.values()), "seconds": self.stopped - self.started}
        return info


def flame_svg(counts: collections.Counter, path: Path, title: str, width: int = 1600,
              row: int = 16, min_px: float = 0.6) -> None:
    """Minimal flame graph (root at the bottom, width = share of samples)."""
    tree: dict = {"n": 0, "c": {}}
    for stack, n in counts.items():
        node = tree
        node["n"] += n
        for frame in stack.split(";"):
            node = node["c"].setdefault(frame, {"n": 0, "c": {}})
            node["n"] += n
    total = tree["n"] or 1

    def depth(node):
        return 1 + max((depth(c) for c in node["c"].values()), default=0)

    levels = depth(tree)
    height = levels * row + 60
    rects = []

    def colour(frame: str) -> str:
        if frame.startswith("app/"):
            return "#e3734f"
        if frame.startswith(("sqlalchemy", "psycopg")):
            return "#5b8fd6"
        if frame.startswith(("torch", "sentence_transformers", "transformers", "numpy")):
            return "#8e6cc8"
        if frame.startswith("thread:"):
            return "#9aa5b1"
        return "#e8b64c"

    def draw(node, x, level):
        for frame, child in sorted(node["c"].items(), key=lambda t: -t[1]["n"]):
            w = width * child["n"] / total
            if w >= min_px:
                y = height - 30 - (level + 1) * row
                label = html.escape(frame)
                share = 100 * child["n"] / total
                text = label if w > 7 * len(frame) else (label[: int(w / 7) - 1] + "…"
                                                        if w > 30 else "")
                rects.append(
                    f'<g><title>{label} ({child["n"]} samples, {share:.1f} %)</title>'
                    f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="{row - 1}" '
                    f'fill="{colour(frame)}" rx="1"/>'
                    f'<text x="{x + 3:.1f}" y="{y + row - 4}" font-size="11">{text}</text></g>')
                draw(child, x, level + 1)
            x += w

    draw(tree, 0.0, 0)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'font-family="Menlo,monospace"><rect width="100%" height="100%" fill="#fff"/>'
           f'<text x="8" y="20" font-size="14" font-family="Arial">{html.escape(title)}</text>'
           f'<text x="8" y="{height - 8}" font-size="11" font-family="Arial">orange = app code, '
           f'blue = SQLAlchemy/psycopg, purple = torch/encoder, yellow = other libraries; '
           f'hover a bar for its share</text>' + "".join(rects) + "</svg>")
    path.write_text(svg)
