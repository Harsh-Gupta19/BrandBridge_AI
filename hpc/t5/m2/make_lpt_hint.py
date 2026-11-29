"""The order hint for T5_WORKERS (LPT): each campaign's serial seconds in the after_m1c idle run.

    python hpc/t5/m2/make_lpt_hint.py [--tag after_m1c]

Median over the three dry runs (reports/data/<tag>_a_dry_r{1,2,3}.json, per_campaign_seconds)
-> hpc/t5/m2/lpt_<tag>.json {"source": ..., "seconds": {campaign_id: s}}. Campaign IDs and
seconds only.
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

T5 = Path(__file__).resolve().parents[1]
DATA = T5 / "reports" / "data"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tag", default="after_m1c")
    a = p.parse_args()
    runs = [json.loads((DATA / f"{a.tag}_a_dry_r{r}.json").read_text(encoding="utf-8"))
            for r in (1, 2, 3)]
    per = [r["run"]["per_campaign_seconds"] for r in runs]
    ids = sorted(set().union(*per))
    seconds = {c: round(statistics.median(x[c] for x in per if c in x), 3) for c in ids}
    out = {"source": f"{a.tag}_a_dry_r1..3 per_campaign_seconds, median",
           "campaigns": len(seconds), "total_s": round(sum(seconds.values()), 2),
           "max_s": max(seconds.values()), "min_s": min(seconds.values()),
           "seconds": dict(sorted(seconds.items(), key=lambda kv: -kv[1]))}
    target = T5 / "m2" / f"lpt_{a.tag}.json"
    target.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "seconds"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
