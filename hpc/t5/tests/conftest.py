"""Rule A: T5 tests run with a dead local DATABASE_URL, so nothing can reach a real database
(port 1 on 127.0.0.1 has no server). Set before any test module is imported."""

import os
import sys
from pathlib import Path

DEAD_DATABASE_URL = "postgresql+psycopg://dead:dead@127.0.0.1:1/bb_t5_dead"
os.environ["DATABASE_URL"] = DEAD_DATABASE_URL

os.environ.pop("PIPELINE_TIMERS", None)  # tests switch timers on explicitly (spans.configure)
os.environ.pop("PIPELINE_PROFILE", None)

T5_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = T5_ROOT.parents[1]
sys.path.insert(0, str(T5_ROOT))
sys.path.insert(1, str(REPO_ROOT))  # hpc.profiling
