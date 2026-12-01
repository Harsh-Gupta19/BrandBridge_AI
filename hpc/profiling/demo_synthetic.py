"""SYNTHETIC span demo: fixed sleeps + in-memory SQLite, no real database, no LLM, no encoder.

    hpc/t5/.venv/Scripts/python hpc/profiling/demo_synthetic.py [--out-dir profiles] [--run-id ID]

Shape follows the planned campaign flow (parse -> generate -> explain) so the waterfall looks like
the real one will, but every duration is a time.sleep and every LLM / encoder figure is passed to
the helpers by hand (the fake LLM's fixed 1.85 s is scaled down to 0.185 s). Prints the run id.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hpc.profiling import spans
from hpc.profiling.spans import count_rows, encode_call, llm_attempt, mark_idle, span

FAKE_LLM_S = 0.185  # 1/10 of the shared fake LLM's fixed 1.85 s


def run(out_dir: Path, run_id: str | None = None) -> str:
    import sqlalchemy as sa

    rid = run_id or spans.new_run_id("P2-synthetic")
    spans.configure(enabled=True, out_dir=out_dir, run_id=rid, profile_span=None)
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE creators (id INTEGER PRIMARY KEY, score REAL)"))
        conn.execute(sa.text("INSERT INTO creators (score) VALUES (:s)"),
                     [{"s": i / 100} for i in range(200)])

    with span("campaign.synthetic", synthetic=True, n_creators=200):
        with span("campaign.parse"):
            time.sleep(0.02)
            llm_attempt("fake", 1, 20.0, "timeout")  # the 0.02 s above
            mark_idle(0.01)
            time.sleep(0.01)  # backoff
            llm_attempt("fake", 2, FAKE_LLM_S * 1000, "ok")
            time.sleep(FAKE_LLM_S)
        with span("campaign.generate"):
            with span("campaign.generate.load_facts"), engine.connect() as conn:
                rows = conn.execute(sa.text("SELECT id, score FROM creators")).all()
                count_rows(len(rows))
                time.sleep(0.03)
            with span("campaign.generate.eligibility"):
                time.sleep(0.015)
                count_rows(180)
            with span("campaign.generate.score"):
                time.sleep(0.06)
                encode_call(32, 12.5)
                encode_call(32, 12.1)
                count_rows(180)
            with span("campaign.generate.replace_scores"), engine.begin() as conn:
                conn.execute(sa.text("DELETE FROM creators WHERE score < 0.2"))
                conn.execute(sa.text("UPDATE creators SET score = score + 0.01"))
                time.sleep(0.025)
                count_rows(180)
        with span("campaign.explain"):
            llm_attempt("fake", 1, FAKE_LLM_S * 1000, "ok")
            time.sleep(FAKE_LLM_S)
    engine.dispose()
    spans.flush()
    return rid


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out-dir", type=Path, default=spans.REPO_ROOT / "profiles")
    p.add_argument("--run-id")
    args = p.parse_args(argv)
    print(run(args.out_dir, args.run_id))
    return 0


if __name__ == "__main__":
    sys.exit(main())
