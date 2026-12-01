"""Bit-identity check: every pair's Sb, Sc, Sr and coverage as exact floats (float.hex), status
and rank, from a generate-all dry run of the 46 pinned campaigns.

    cd backend
    DATABASE_URL=<throwaway> .venv/Scripts/python ../hpc/t5/m1/bits.py dump bits_off
    DATABASE_URL=<throwaway> [T5_...=1] .venv/Scripts/python ../hpc/t5/m1/bits.py dump bits_m1c0
    .venv/Scripts/python ../hpc/t5/m1/bits.py compare bits_off bits_m1c0

The same_* checks compare scores at 5 dp (what is stored); this one compares the full float, so
a vectorised sum that changes a last bit (and could reorder a near-tie in rank_key) is caught.
The per-pair lines (campaign and creator ids, no personal data) are kept outside the repo; the
repo gets a JSON with the pair count and the sha256 of the sorted lines.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

T5 = Path(__file__).resolve().parents[1]
DATA = T5 / "reports" / "data"
OUT = Path(r"C:\bb_t5_runtimes\bits")


def _hex(x) -> str:
    return "none" if x is None else float(x).hex()


def dump(label: str) -> int:
    sys.path[:0] = [str(T5 / "checks"), str(T5)]
    import instrument  # noqa: F401  (paths)
    from capture import run_generate_all
    from common import app_db, load_pin, subset

    pin = load_pin()
    with app_db(read_only=True):
        _, cap = run_generate_all(subset(pin, 46), pin["as_of_date"], keep=True)
    lines = []
    for scored in cap.campaign_sets:
        for rank, r in enumerate(scored.results):
            cov = r.components.coverage if r.components is not None else None
            lines.append("\t".join([
                str(r.campaign_id), str(r.creator_id), str(r.status), str(rank),
                _hex(r.brand_side_score), _hex(r.creator_side_score), _hex(r.reciprocal_score),
                _hex(cov.brand) if cov else "none", _hex(cov.creator) if cov else "none"]))
    lines.sort()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{label}.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    digest = hashlib.sha256("\n".join(lines).encode()).hexdigest()
    out = {"label": label, "campaigns": len(cap.campaign_sets), "pairs": len(lines),
           "sha256": digest}
    (DATA / f"{label}.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out))
    return 0


def compare(a: str, b: str) -> int:
    la = (OUT / f"{a}.tsv").read_text(encoding="utf-8").splitlines()
    lb = (OUT / f"{b}.tsv").read_text(encoding="utf-8").splitlines()
    diff = [(x, y) for x, y in zip(la, lb, strict=False) if x != y]
    out = {"a": a, "b": b, "pairs_a": len(la), "pairs_b": len(lb),
           "identical": la == lb, "differing_lines": len(diff) + abs(len(la) - len(lb))}
    (DATA / f"bits_compare_{a}_vs_{b}.json").write_text(json.dumps(out, indent=1) + "\n",
                                                       encoding="utf-8")
    print(json.dumps(out))
    return 0 if out["identical"] else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=["dump", "compare"])
    p.add_argument("labels", nargs="+")
    a = p.parse_args()
    raise SystemExit(dump(a.labels[0]) if a.cmd == "dump" else compare(*a.labels[:2]))
