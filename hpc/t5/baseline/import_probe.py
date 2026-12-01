"""Worker import cost: import what one worker tick loads, under ``python -X importtime``.

    cd backend
    C:/bb_t5_runtimes/worker_py312/Scripts/python -X importtime ../hpc/t5/baseline/import_probe.py \
        2> ../hpc/t5/reports/data/baseline_f_importtime.txt
    hpc/t5/.venv/Scripts/python hpc/t5/baseline/import_probe.py --parse <that file>

The tick entry point (scripts.content_intelligence) plus the modules it imports lazily during a
tick (config, content worker and runtimes, pinned content encoder, Output01 runtime, Output02/03
client, repositories, content models, clusters/signals) and the ML stack those load (torch,
transformers, sentence-transformers). The root .env stays hidden as in the harness; no database
connection is made. --parse prints the top modules by cumulative import time.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

T5 = Path(__file__).resolve().parents[1]

TICK_MODULES = (
    "scripts.content_intelligence",
    "app.core.config",
    "app.services.content_worker",
    "app.services.content_analysis_runs",
    "app.services.content_models",
    "app.repositories.content_intelligence_repo",
    "app.repositories.content_worker_repo",
    "app.ml.inference.content_encoder",
    "app.ml.inference.output01",
    "app.ml.inference.output01_ac_runtime",
    "app.ml.inference.output02_03",
    "app.services.content_signals",
    "app.services.content_clusters",
    "torch",
    "transformers",
    "sentence_transformers",
)


def probe() -> None:
    import importlib

    sys.path.insert(0, str(T5 / "flows"))
    import harness as H

    with H.dotenv_hidden():
        for name in TICK_MODULES:
            importlib.import_module(name)


def parse(path: Path, top: int = 10) -> dict:
    """importtime lines: 'import time: self [us] | cumulative | imported package'."""
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith("import time:") or "self [us]" in line:
            continue
        self_us, cum_us, name = line[len("import time:"):].split("|", 2)
        depth = (len(name) - len(name.lstrip()) - 1) // 2  # one space, then 2 per level
        rows.append({"module": name.strip(), "depth": depth,
                     "self_s": int(self_us.strip()) / 1e6,
                     "cumulative_s": int(cum_us.strip()) / 1e6})
    top_level = [r for r in rows if r["depth"] == 0]
    return {"modules": len(rows), "total_s": round(sum(r["cumulative_s"] for r in top_level), 3),
            "top_cumulative": sorted(rows, key=lambda r: -r["cumulative_s"])[:top],
            "top_self": sorted(rows, key=lambda r: -r["self_s"])[:top]}


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--parse":
        print(json.dumps(parse(Path(sys.argv[2])), indent=1))
    else:
        probe()
