"""Counts of the coded error sheet (D131): per head and code. Only counts leave the sheet; the
sheet itself (public caption text) stays local / on the private Drive.

    python -m app.ml.training.content_understanding.experiments.phase6.error_codes <coded.csv>

Buckets (one per row): "both wrong" = G1 together with M1; "O: below threshold" / "O: low
threshold" = code O with that note (decision-rule cases, D141); otherwise the row's code set as
written (e.g. "G1", "G2;C1"). Code counts: rows mentioning each code (a row can count twice).
"""

import argparse
import json
import re
import sys
from pathlib import Path

import pandas as pd

from app.ml.training.content_understanding.experiments.phase3 import ROOT
from app.ml.training.content_understanding.experiments.phase6.run import CODEBOOK

DOCS = ROOT / "docs/ml/content-understanding"


def codes_of(cell) -> list[str]:
    return [t.strip().upper() for t in re.split(r"[;,/+\s]+", str(cell or "")) if t.strip()]


def bucket(codes: list[str], note) -> str:
    note = str(note or "").lower()
    s = set(codes)
    if {"G1", "M1"} <= s:
        return "both wrong (G1 + M1)"
    if "O" in s and "below threshold" in note:
        return "O: below threshold"
    if "O" in s and "low threshold" in note:
        return "O: low threshold"
    return ";".join(codes) if codes else "(blank)"


def summarise(sheet: pd.DataFrame) -> dict:
    sheet = sheet.assign(_codes=sheet.codes.map(codes_of))
    sheet = sheet.assign(
        _bucket=[bucket(c, n) for c, n in zip(sheet._codes, sheet.notes, strict=True)]
    )
    unknown = sorted({c for cs in sheet._codes for c in cs} - set(CODEBOOK))
    per_code = {
        h: {c: int(g._codes.map(lambda cs, c=c: c in cs).sum()) for c in CODEBOOK}
        for h, g in sheet.groupby("head")
    }
    per_bucket = sheet.groupby(["head", "_bucket"]).size().unstack(fill_value=0)
    by_platform = sheet.groupby(["head", "platform", "_bucket"]).size()
    return {
        "rows": int(len(sheet)),
        "unknown_codes": unknown,
        "per_code": per_code,
        "per_bucket": {h: {b: int(v) for b, v in r.items() if v} for h, r in per_bucket.iterrows()},
        "per_bucket_by_platform": {
            f"{h} / {p}": {
                b: int(n) for (hh, pp, b), n in by_platform.items() if hh == h and pp == p
            }
            for h, p in sorted({(h, p) for h, p, _ in by_platform.index})
        },
        "totals_per_code": {c: int(sum(v[c] for v in per_code.values())) for c in CODEBOOK},
    }


def markdown(res: dict) -> str:
    heads = list(res["per_code"])
    L = [
        "# Phase 6 — coded error sheet: counts",
        "",
        f"{res['rows']} validation errors coded by the project owner (one coder; the 25-item "
        "self-recheck is reported separately). Counts only — the sheet stays local / on the "
        "private Drive. A row can carry several codes.",
        "",
        "## Rows mentioning each code",
        "",
        "| Code | Meaning | " + " | ".join(heads) + " | Total |",
        "|---|---|" + "---|" * (len(heads) + 1),
    ]
    for c, meaning in CODEBOOK.items():
        vals = [res["per_code"][h][c] for h in heads]
        L.append(f"| {c} | {meaning} | " + " | ".join(map(str, vals)) + f" | {sum(vals)} |")
    buckets = sorted({b for v in res["per_bucket"].values() for b in v})
    L += ["", "## One bucket per row", "",
          "\"both wrong\" = gold wrong and the model also wrong (G1 + M1); \"O: below / low "
          "threshold\" = tag decisions explained by the per-label thresholds (D141).", "",
          "| Bucket | " + " | ".join(heads) + " | Total |", "|---|" + "---|" * (len(heads) + 1)]  # fmt: skip
    for b in buckets:
        vals = [res["per_bucket"][h].get(b, 0) for h in heads]
        L.append(f"| {b} | " + " | ".join(map(str, vals)) + f" | {sum(vals)} |")
    if res["unknown_codes"]:
        L += ["", f"Codes outside the codebook: {', '.join(res['unknown_codes'])}"]
    return "\n".join(L) + "\n"


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("coded", type=Path)
    a = p.parse_args(argv)
    res = summarise(pd.read_csv(a.coded, encoding="utf-8-sig"))
    (DOCS / "phase6_error_codes.md").write_text(markdown(res))
    json.dump(res, sys.stdout, indent=1)


if __name__ == "__main__":
    main()
