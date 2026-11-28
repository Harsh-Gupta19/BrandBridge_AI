"""Intra-rater agreement of the 25-item self-recheck of the error coding (D131, D147).

    python -m app.ml.training.content_understanding.experiments.phase6.recheck \
        --first <error_sheet_v1_coded.csv> --recheck <error_sheet_v1_recheck_coded.csv> \
        --key data/content_understanding/phase6/error_sheet_v1_recheck_key_LOCAL.csv

Each recheck row is matched to the first coding through the local key (recheck_id -> sheet_id).
Primary code = the first code written in a row. Reports percent agreement and Cohen's kappa on
the primary code and on G1 vs not-G1 (the split behind the noise-adjusted estimates, D146), with
row-bootstrap 95% intervals, plus exact agreement on the full code set. The sheets
stay outside git; only counts and agreement are written. Disagreements (row ids and code pairs,
no text) are printed for the project owner and never written to a committed file.
"""

import argparse
import json
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments.phase3 import ROOT

N_BOOT = 2000
SEED = 20261128
OUT = ROOT / "data/content_understanding/phase6/recheck_agreement.json"


def codes_of(cell: Any) -> list[str]:
    """Codes in written order: 'G1; M1' -> ['G1', 'M1']; blank -> []."""
    if cell is None or (isinstance(cell, float) and np.isnan(cell)):
        return []
    return [c for c in re.split(r"[;,\s]+", str(cell).strip().upper()) if c]


def kappa(a: np.ndarray, b: np.ndarray) -> float:
    """Cohen's kappa for two label vectors (nan when chance agreement is 1)."""
    labels = np.union1d(a, b)
    po = float(np.mean(a == b))
    pe = float(sum(np.mean(a == lab) * np.mean(b == lab) for lab in labels))
    return float("nan") if pe >= 1.0 else (po - pe) / (1.0 - pe)


def with_ci(a: np.ndarray, b: np.ndarray, n_boot: int = N_BOOT, seed: int = SEED) -> dict:
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(a), size=(n_boot, len(a)))
    agree = np.array([np.mean(a[i] == b[i]) for i in idx])
    kap = np.array([kappa(a[i], b[i]) for i in idx])
    kap = kap[~np.isnan(kap)]

    def ci(v: np.ndarray) -> list[float]:
        return (
            [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))]
            if len(v)
            else [np.nan, np.nan]
        )

    return {
        "agreement": float(np.mean(a == b)),
        "agreement_ci95": ci(agree),
        "kappa": kappa(a, b),
        "kappa_ci95": ci(kap),
        "boot_kappa_defined": int(len(kap)),
    }


def match(first: pd.DataFrame, recheck: pd.DataFrame, key: pd.DataFrame) -> pd.DataFrame:
    m = recheck[["recheck_id", "head", "codes"]].merge(
        key, on="recheck_id", how="left", validate="one_to_one"
    )
    if m.sheet_id.isna().any():
        raise SystemExit("a recheck row has no key entry")
    m = m.merge(first[["sheet_id", "head", "codes"]], on="sheet_id", how="left", suffixes=("_recheck", "_first"),
                validate="one_to_one")  # fmt: skip
    if m.codes_first.isna().all() or (m.head_recheck != m.head_first).any():
        raise SystemExit(
            "recheck rows do not match the first coding (head mismatch or missing rows)"
        )
    m["first"] = m.codes_first.map(codes_of)
    m["second"] = m.codes_recheck.map(codes_of)
    if (m["first"].map(len) == 0).any() or (m["second"].map(len) == 0).any():
        raise SystemExit("a matched row has no code")
    return m


def agreement(m: pd.DataFrame) -> dict:
    p1 = m["first"].map(lambda c: c[0]).to_numpy()
    p2 = m["second"].map(lambda c: c[0]).to_numpy()
    g1 = m["first"].map(lambda c: "G1" if "G1" in c else "not_G1").to_numpy()
    g2 = m["second"].map(lambda c: "G1" if "G1" in c else "not_G1").to_numpy()
    same_set = (m["first"].map(frozenset) == m["second"].map(frozenset)).to_numpy()
    return {
        "items": len(m),
        "primary_code": with_ci(p1, p2),
        "g1_vs_not_g1": with_ci(g1, g2)
        | {"g1_first": int((g1 == "G1").sum()), "g1_recheck": int((g2 == "G1").sum())},
        "exact_code_set_agreement": float(same_set.mean()),
        "n_boot": N_BOOT,
        "primary_code_rule": "first code written in the row",
    }


def disagreements(m: pd.DataFrame) -> list[dict]:
    """Row ids and code pairs only (no text)."""
    rows = []
    for r in m.itertuples(index=False):
        if r.first[0] != r.second[0] or ("G1" in r.first) != ("G1" in r.second):
            rows.append({"recheck_id": r.recheck_id, "sheet_id": r.sheet_id, "head": r.head_recheck,
                         "first": ";".join(r.first), "recheck": ";".join(r.second)})  # fmt: skip
    return rows


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--first", type=Path, required=True)
    p.add_argument("--recheck", type=Path, required=True)
    p.add_argument("--key", type=Path, required=True)
    a = p.parse_args(argv)
    read = lambda f: pd.read_csv(f, encoding="utf-8-sig")  # noqa: E731
    m = match(read(a.first), read(a.recheck), read(a.key))
    res = agreement(m)
    OUT.write_text(json.dumps(res, indent=1, default=float) + "\n")
    print(json.dumps(res, indent=1, default=float))
    print(json.dumps({"disagreements_not_written": disagreements(m)}, indent=1))


if __name__ == "__main__":
    main()
