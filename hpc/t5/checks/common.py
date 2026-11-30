"""Shared harness for the T5 matching checks (P3.0 fixed date, P3.1 same_* scripts).

No app code is changed. Everything here wraps the code on main from the outside:
  * frozen_date(as_of): freezegun freezes the *date* (datetime.now / date.today in every loaded
    module, Python only: the matching code has no SQL CURRENT_DATE/now(), see P3_checks.md) and
    puts the real high-resolution timers back (freezegun's fake perf_counter/monotonic cost
    ~15-17 us per call on this laptop, which would distort spans and the 10 s deadline).
  * app_db(url, read_only=True): checks the URL with hpc/t5/db/guard.py and, for dry runs, adds
    default_transaction_read_only=on so the database itself refuses any write.
  * dump / compare of a pandas frame as parquet with metadata (manifest SHA, git SHA, as_of,
    campaigns), and a compare report with per-column tolerances.

Creator IDs never go into a dump: they are replaced by creator_key = sha256(id)[:16]. Evidence and
exclusion JSON are stored as sha256 digests (they can hold handles or captions).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
T5 = HERE.parent
REPO = T5.parents[1]
BACKEND = REPO / "backend"
REF_DIR = HERE / "ref"
PIN_PATH = T5 / "flows" / "workload_pin.json"
SUBSET_SIZE = 3  # campaigns used by the P3 checks; the full 46 is for P6

for p in (str(T5 / "db"), str(BACKEND)):
    if p not in sys.path:
        sys.path.insert(0, p)

from guard import assert_safe_db, describe  # noqa: E402

# ---- pin ------------------------------------------------------------------------------------

def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def creator_key(creator_id: Any) -> str:
    """Stable, non-reversible stand-in for a creator ID in a dump."""
    return sha256_text(str(creator_id))[:16]


def load_pin(path: Path = PIN_PATH) -> dict:
    from workload_counts import load_pin as _load

    return _load(path)


def subset(pin: dict, n: int = SUBSET_SIZE) -> list[str]:
    """The n pinned campaigns with the smallest sha256(id): fixed, and not chosen by size."""
    return sorted(pin["campaign_ids"], key=sha256_text)[:n]


# ---- clock ----------------------------------------------------------------------------------

_REAL_TIMERS = ("monotonic", "monotonic_ns", "perf_counter", "perf_counter_ns")
# Libraries with lazy module attributes: freezegun's start-up scan would import them under the
# frozen clock, and pydantic then fails on FakeDatetime fields. None of them decides a date.
_NOT_FROZEN = ("langchain", "langsmith", "langgraph", "openai", "groq", "transformers",
               "huggingface_hub", "sentence_transformers", "torch")


@contextlib.contextmanager
def frozen_date(as_of: date | str, clock: str = "12:00:00") -> Iterator[None]:
    """datetime.now()/date.today() report ``as_of`` (from ``clock`` UTC, ticking in real time);
    time.monotonic/perf_counter stay real."""
    import freezegun
    import freezegun.api as fapi

    day = as_of.isoformat() if isinstance(as_of, date) else as_of
    env = {"T5_FROZEN_AS_OF": day, "T5_FROZEN_CLOCK": clock}  # for M2 workers (m2/worker_hook)
    old_env = {k: os.environ.get(k) for k in env}
    with freezegun.freeze_time(f"{day}T{clock}+00:00", tick=True, ignore=list(_NOT_FROZEN)):
        saved = {n: getattr(time, n) for n in _REAL_TIMERS}
        for n in _REAL_TIMERS:
            setattr(time, n, getattr(fapi, f"real_{n}"))
        os.environ.update(env)
        try:
            yield
        finally:
            for n, fn in saved.items():
                setattr(time, n, fn)
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


# ---- database -------------------------------------------------------------------------------

def guarded_url(url: str | None = None) -> str:
    url = url or os.environ.get("DATABASE_URL", "")
    assert_safe_db(url)
    return url


def read_only_url(url: str) -> str:
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}options={quote('-c default_transaction_read_only=on')}"


@contextlib.contextmanager
def app_db(url: str | None = None, *, read_only: bool = True) -> Iterator[str]:
    """Point the app (DATABASE_URL, settings cache) at a guarded URL for the block."""
    url = guarded_url(url)
    target = describe(assert_safe_db(url))
    old = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = read_only_url(url) if read_only else url
    _clear_settings_cache()
    try:
        yield target
    finally:
        if old is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = old
        _clear_settings_cache()


def _clear_settings_cache() -> None:
    mod = sys.modules.get("app.core.config")
    fn = getattr(mod, "get_settings", None) if mod else None
    if fn is not None and hasattr(fn, "cache_clear"):
        fn.cache_clear()


# ---- provenance ------------------------------------------------------------------------------

def git_sha() -> str:
    try:
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True,
                             text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "backend"], cwd=REPO,
                               capture_output=True, text=True, check=True).stdout.strip()
        return sha + ("+backend-dirty" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


# ---- dump / compare --------------------------------------------------------------------------

@dataclass
class Spec:
    """How a check's frame is compared: key columns identify a row; float columns compare with
    ``tol`` (absolute); every other column must be equal."""

    name: str
    keys: Sequence[str]
    floats: Sequence[str] = ()
    tol: float = 0.0
    gates: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


def ref_path(name: str, ref_dir: Path = REF_DIR) -> Path:
    return ref_dir / f"{name}.parquet"


def write_dump(df, spec: Spec, path: Path, meta: dict[str, Any]) -> dict[str, Any]:
    import pyarrow as pa
    import pyarrow.parquet as pq

    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pandas(df.reset_index(drop=True), preserve_index=False)
    info = {"check": spec.name, "rows": len(df), "keys": list(spec.keys),
            "floats": list(spec.floats), "tol": spec.tol, **meta}
    table = table.replace_schema_metadata({b"t5": json.dumps(info, default=str).encode()})
    pq.write_table(table, path)
    info["parquet_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_suffix(".json").write_text(json.dumps(info, indent=2, default=str) + "\n",
                                         encoding="utf-8")
    return info


def read_dump(path: Path):
    import pyarrow.parquet as pq

    table = pq.read_table(path)
    meta = json.loads((table.schema.metadata or {}).get(b"t5", b"{}"))
    return table.to_pandas(), meta


def compare_frames(ref, new, spec: Spec, max_examples: int = 5) -> dict[str, Any]:
    """{"ok", "rows_ref", "rows_new", "missing", "extra", "mismatches": {col: n},
    "max_abs_diff": {col: x}, "examples": [...]} - keys appear in examples, no other values."""
    import pandas as pd

    keys = list(spec.keys)
    out: dict[str, Any] = {"check": spec.name, "rows_ref": len(ref), "rows_new": len(new),
                           "tol": spec.tol}
    dup = int(ref.duplicated(keys).sum() + new.duplicated(keys).sum())
    merged = ref.merge(new, on=keys, how="outer", suffixes=("_ref", "_new"), indicator=True)
    out["missing"] = int((merged["_merge"] == "left_only").sum())
    out["extra"] = int((merged["_merge"] == "right_only").sum())
    both = merged[merged["_merge"] == "both"]
    ignore = set(spec.meta.get("ignore", ()))  # compared by the check's own ``post``
    cols = [c for c in ref.columns if c not in keys and c not in ignore]
    mismatches, max_diff, examples = {}, {}, []
    for col in cols:
        a, b = both[f"{col}_ref"], both[f"{col}_new"]
        if col in spec.floats:
            an, bn = pd.to_numeric(a), pd.to_numeric(b)
            diff = (an - bn).abs()
            bad = (diff > spec.tol + 1e-12) | (an.isna() != bn.isna())
            max_diff[col] = float(diff.max()) if len(diff.dropna()) else 0.0
        else:
            bad = ~((a == b) | (a.isna() & b.isna()))
        n = int(bad.sum())
        if n:
            mismatches[col] = n
            for _, row in both[bad].head(max_examples - len(examples)).iterrows():
                examples.append({**{k: row[k] for k in keys}, "column": col,
                                 "ref": _plain(row[f"{col}_ref"]),
                                 "new": _plain(row[f"{col}_new"])})
    out.update(duplicates=dup, mismatches=mismatches, max_abs_diff=max_diff,
               examples=examples[:max_examples])
    out["ok"] = not (out["missing"] or out["extra"] or mismatches or dup)
    return out


def _plain(v: Any) -> Any:
    if hasattr(v, "item"):
        try:
            return v.item()
        except (ValueError, AttributeError):
            pass
    return v if isinstance(v, (int, float, str, bool, type(None))) else str(v)


def tamper(df, spec: Spec):
    """A copy with ONE value changed (the deliberate-fail demo): the first float column moves
    by 10x the tolerance + 1e-5, else the first non-key column gets a marker."""
    out = df.copy()
    cols = [c for c in spec.floats if c in out.columns and out[c].notna().any()]
    if cols:
        col = cols[0]
        i = out.index[out[col].notna()][0]
        delta = spec.meta.get("tamper_delta") or (max(10 * spec.tol, 0.0) + 1e-5)
        out.loc[i, col] = float(out.loc[i, col]) + delta
    else:
        col = next(c for c in out.columns if c not in spec.keys)
        i = out.index[0]
        out[col] = out[col].astype(object)
        out.loc[i, col] = f"{out.loc[i, col]}#tampered"
    return out, {"column": col, "row": int(i)}


# ---- CLI -------------------------------------------------------------------------------------

def instrument_if_timers() -> dict[str, Any] | None:
    """PIPELINE_TIMERS=1: apply hpc/t5/instrument.py (the harness spans) before the run, so a
    compare proves the instrumented code gives the same results. Returns what was wrapped."""
    if os.environ.get("PIPELINE_TIMERS") != "1":
        return None
    if str(T5) not in sys.path:
        sys.path.insert(0, str(T5))
    import instrument

    from hpc.profiling import spans

    applied = instrument.apply()
    spans.configure(run_id=spans.new_run_id("check"))
    return {"wrapped": len(applied.wrapped), "missing": applied.missing,
            "run_id": spans.run_id()}


def run_cli(spec: Spec, build, argv: Sequence[str] | None = None, post=None) -> int:
    """dump  -> write ref/<name>.parquet (or --out)
    compare -> build a new frame and compare with --ref (exit 1 on a difference)
    --tamper changes one value of the new frame before comparing (the deliberate-fail demo).
    ``build(args) -> (frame, meta)`` does the run; ``post(old, new, result)`` (optional) may add
    to the compare result and clear ``ok``."""
    import argparse

    p = argparse.ArgumentParser(prog=spec.name, description=build.__doc__)
    p.add_argument("command", choices=["dump", "compare"])
    p.add_argument("--pin", type=Path, default=PIN_PATH)
    p.add_argument("--campaigns", type=int, default=SUBSET_SIZE,
                   help="first N pinned campaigns by sha256(id) (default 3; 46 = all, for P6)")
    p.add_argument("--manifest-sha", default=os.environ.get("T5_MANIFEST_SHA", ""))
    p.add_argument("--ref", type=Path, default=None, help="reference parquet")
    p.add_argument("--out", type=Path, default=None, help="where dump writes / compare saves")
    p.add_argument("--tamper", action="store_true", help="compare: change one value (demo)")
    p.add_argument("--report", type=Path, default=None, help="compare: write the JSON report")
    args = p.parse_args(argv)
    ref = args.ref or ref_path(spec.name)
    instrumented = instrument_if_timers()
    started = time.perf_counter()
    df, meta = build(args)
    meta = {**meta, "manifest_sha256": args.manifest_sha, "git_sha": git_sha(),
            "build_s": round(time.perf_counter() - started, 3),
            "pipeline_timers": instrumented}
    if args.command == "dump":
        info = write_dump(df, spec, args.out or ref, meta)
        print(json.dumps({"dump": str((args.out or ref).relative_to(REPO)), **info}, indent=2,
                         default=str))
        return 0
    old, old_meta = read_dump(ref)
    tampered = None
    if args.tamper:
        df, tampered = tamper(df, spec)
    if args.out:
        write_dump(df, spec, args.out, meta)
    result = compare_frames(old, df, spec)
    if post is not None:
        post(old, df, result)
    result.update(ref=str(ref.relative_to(REPO)), ref_git_sha=old_meta.get("git_sha"),
                  new_git_sha=meta["git_sha"], ref_manifest=old_meta.get("manifest_sha256"),
                  new_manifest=meta["manifest_sha256"], tampered=tampered,
                  build_s=meta["build_s"], pipeline_timers=instrumented)
    text = json.dumps(result, indent=2, default=str)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"{spec.name}: {'PASS' if result['ok'] else 'FAIL'}")
    return 0 if result["ok"] else 1
