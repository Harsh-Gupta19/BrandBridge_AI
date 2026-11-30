"""Time the matching screens on a running API (A3 post-deploy check). Read-only: GET requests only.

    BB_API_BASE=https://<api host> BB_TOKEN=<a BRAND user's access token> \\
      python -m scripts.ops.measure_matching_latency --campaign <id> [--campaign <id>] \\
        [--creator <id>]... [--repeat 3] [--label before|after]

Per campaign it times, in this order:
  E01  GET /campaigns/{id}/recommendations?limit=20
  E03  GET /campaigns/{id}/exclusions?suggest=false        (the page: counts + list)
  E03s GET /campaigns/{id}/exclusions/suggestions          (1st call = cold, later = cached)
  E03a GET /campaigns/{id}/exclusions                      (the old shape, with suggestions)
  E04  GET /campaigns/{id}/creators/{creator}              (each --creator, ideally ranked below
                                                            the stored top 200 so it is scored live)
  E02  GET /matches/{id}/{creator}
The token and the host are read from the environment and never printed. Prints a table and
writes the same rows as JSON to --out (default: stdout only).
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.request


def timed(base: str, token: str, path: str) -> tuple[float, int]:
    request = urllib.request.Request(base.rstrip("/") + path,
                                     headers={"Authorization": f"Bearer {token}"})
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            response.read()
            status = response.status
    except urllib.error.HTTPError as exc:
        status = exc.code
    return time.perf_counter() - started, status


def plan(campaigns: list[str], creators: list[str]) -> list[tuple[str, str]]:
    steps = []
    for c in campaigns:
        prefix = f"/api/v1/campaigns/{c}"
        steps += [("E01", f"{prefix}/recommendations?limit=20"),
                  ("E03", f"{prefix}/exclusions?suggest=false"),
                  ("E03s", f"{prefix}/exclusions/suggestions"),
                  ("E03a", f"{prefix}/exclusions")]
        for k in creators:
            steps += [("E04", f"{prefix}/creators/{k}"), ("E02", f"/api/v1/matches/{c}/{k}")]
    return steps


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m scripts.ops.measure_matching_latency")
    p.add_argument("--campaign", action="append", required=True)
    p.add_argument("--creator", action="append", default=[])
    p.add_argument("--repeat", type=int, default=3)
    p.add_argument("--label", default="run")
    p.add_argument("--out")
    args = p.parse_args(argv)
    base, token = os.environ.get("BB_API_BASE", ""), os.environ.get("BB_TOKEN", "")
    if not base or not token:
        print("Set BB_API_BASE and BB_TOKEN in the environment (a brand user's token).")
        return 2
    rows = []
    for name, path in plan(args.campaign, args.creator):
        times, statuses = [], set()
        for _ in range(args.repeat):
            seconds, status = timed(base, token, path)
            times.append(seconds)
            statuses.add(status)
        rows.append({"label": args.label, "screen": name, "target": path.split("/api/v1/")[1][:60],
                     "first_s": round(times[0], 2), "warm_median_s": round(
                         statistics.median(times[1:] or times), 2),
                     "max_s": round(max(times), 2), "status": sorted(statuses)})
    print(f"{'screen':6} {'first':>7} {'warm':>7} {'max':>7}  status  target")
    for r in rows:
        print(f"{r['screen']:6} {r['first_s']:7.2f} {r['warm_median_s']:7.2f} {r['max_s']:7.2f}  "
              f"{r['status']}  {r['target']}")
    if args.out:
        with open(args.out, "w") as handle:
            json.dump(rows, handle, indent=2)
    return 0 if all(s == 200 for r in rows for s in r["status"]) else 1


if __name__ == "__main__":
    sys.exit(main())
