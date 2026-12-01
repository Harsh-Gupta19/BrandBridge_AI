"""Summarise the cProfile of one campaign: top 30 by cumulative time, plus scored vs excluded.

    python hpc/t5/baseline/cprof.py profiles/cprofile/baseline_c_cprofile.prof \
        --spans profiles/spans/<run_id>.jsonl --label c_cprofile

Top frames: function, file:line, primitive / total calls, tottime, cumtime. Pair counts come from
the match.score span's sub-timer attributes (excluded_n = excluded pairs; weighted_sum_n =
scored pairs), next to the call counts of pair_engine.score and the rule / feature functions.
Writes hpc/t5/reports/data/<label>.json and a plain-text top 30 next to it.
"""

from __future__ import annotations

import argparse
import io
import json
import pstats
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "reports" / "data"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("prof", type=Path)
    p.add_argument("--spans", type=Path, required=True)
    p.add_argument("--label", required=True)
    p.add_argument("--top", type=int, default=30)
    a = p.parse_args()
    st = pstats.Stats(str(a.prof))
    total = st.total_tt
    rows = []
    for (file, line, fn), (cc, nc, tt, ct, _callers) in st.stats.items():
        rows.append({"function": fn, "where": f"{Path(file).name}:{line}", "file": file,
                     "primitive_calls": cc, "calls": nc, "tottime_s": round(tt, 4),
                     "cumtime_s": round(ct, 4)})
    top = [{k: v for k, v in r.items() if k != "file"}
           for r in sorted(rows, key=lambda r: -r["cumtime_s"])[: a.top]]

    def calls(name: str, file_part: str) -> int:
        return sum(r["calls"] for r in rows if r["function"] == name and file_part in r["file"])

    pairs = {"scored": 0, "excluded": 0, "match_score_spans": 0}
    for line in a.spans.read_text(encoding="utf-8").splitlines():
        s = json.loads(line)
        if s.get("type") == "span" and s.get("span") == "match.score":
            at = s.get("attrs") or {}
            pairs["match_score_spans"] += 1
            pairs["scored"] += int(at.get("weighted_sum_n") or 0)
            pairs["excluded"] += int(at.get("excluded_n") or 0)
            pairs["rules_n"] = pairs.get("rules_n", 0) + int(at.get("rules_n") or 0)
    out = {"label": a.label, "prof": str(a.prof).replace("\\", "/"), "total_s": round(total, 3),
           "pairs": pairs,
           "call_counts": {"pair_engine.score": calls("score", "pair_engine"),
                           "pair_scoring.score_campaign": calls("score_campaign", "pair_scoring")},
           "top_cumulative": top}
    (DATA / f"{a.label}.json").write_text(json.dumps(out, indent=1) + "\n",
                                                   encoding="utf-8")
    buf = io.StringIO()
    pstats.Stats(str(a.prof), stream=buf).sort_stats("cumulative").print_stats(a.top)
    text = buf.getvalue().replace(str(Path.home()), "~")
    (DATA / f"{a.label}_top30.txt").write_text(text + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "top_cumulative"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
