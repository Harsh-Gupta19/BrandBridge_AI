"""System CPU sampler for the idle profile: one sample per second while a step runs.

    python cpu_sampler.py run FILE          # appends "<epoch s> <cpu %>" lines until FILE.stop exists
    python cpu_sampler.py stats FILE        # prints "mean max n" (one decimal)

psutil.cpu_percent(interval=1) is the whole machine (all 4 logical CPUs), as in the pre-flight.
The run loop also stops after 12 h (the driver touches FILE.stop after each step, then kills it).
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

MAX_S = 12 * 3600


def run(path: Path) -> None:
    import psutil

    stop = path.with_name(path.name + ".stop")
    psutil.cpu_percent(interval=None)
    started = time.time()
    with path.open("a", encoding="utf-8") as f:
        while not stop.exists() and time.time() - started < MAX_S:
            v = psutil.cpu_percent(interval=1)
            f.write(f"{time.time():.0f} {v}\n")
            f.flush()


def stats(path: Path) -> str:
    vals = [float(x.split()[1]) for x in path.read_text(encoding="utf-8").splitlines()
            if len(x.split()) == 2] if path.is_file() else []
    if not vals:
        return "nan nan 0"
    return f"{sum(vals) / len(vals):.1f} {max(vals):.1f} {len(vals)}"


if __name__ == "__main__":
    cmd, target = sys.argv[1], Path(sys.argv[2])
    if cmd == "run":
        run(target)
    else:
        print(stats(target))
