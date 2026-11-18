"""Check a local copy of the BrandBridge freeze v1 data (Parquet export).

Run before any training, from anywhere:
    python check_freeze_data.py                    # uses BB_DATA, else ~/brandbridge_data
    python check_freeze_data.py D:/path/to/brandbridge_data

Needs only:  pip install pyarrow
Works on Windows and macOS. Read-only: it never changes any file.
Exit code 0 = all checks passed, 1 = something failed (do not train on this copy).
"""

import hashlib
import json
import os
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

try:
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
except ImportError:
    sys.exit("pyarrow is missing: run  pip install pyarrow  and try again.")

# ---- frozen values for brandbridge-freeze:v1 (do not edit) ---------------------------------
SPLITS_SHA256 = "6a159db8ec6a5e874665e6468297567c2faf42d1510023ff723c065999d444e8"
DUMP_SHA256 = "5184e6491494de587a75aea4a5b4c3eb1dc889ba44b26d7ad7206e1e8d5c3af9"
T0 = datetime(2026, 11, 6, 21, 21, 12, tzinfo=UTC)
EXPECTED = {
    "campaigns": {"train": 397, "validation": 87, "test": 164},
    "brands": {"train": 231, "validation": 51, "test": 44},
    "requirements": {"train": 364, "validation": 78, "test": 155},
    "draft": {"train": 33, "validation": 9, "test": 9},
    "creators": {"pool": 1475, "test_only": 173},
}
# planned schedule dates may lie after T0 (they are plans, not history)
DATE_EXEMPT = {("campaigns", "starts_on"), ("campaigns", "ends_on"),
               ("creator_availability", "start_date"), ("creator_availability", "end_date")}
SPLITS = ("train", "validation", "test")
# --------------------------------------------------------------------------------------------

results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def find_data_dir():
    if len(sys.argv) > 1:
        return Path(sys.argv[1]).expanduser()
    return Path(os.environ.get("BB_DATA", Path.home() / "brandbridge_data")).expanduser()


def main():
    data = find_data_dir()
    print(f"BrandBridge freeze v1 data check\ndata folder: {data}\n")
    P, S = data / "parquet", data / "splits"
    if not (P / "_parquet_manifest.json").exists() or not (S / "splits_v1.json").exists():
        sys.exit("Not a freeze v1 data folder: expected parquet/ and splits/ inside it. "
                 "Set BB_DATA or pass the folder path.")

    # 1. file integrity -----------------------------------------------------------------------
    manifest = json.loads((P / "_parquet_manifest.json").read_text(encoding="utf-8"))
    bad = [f for f, v in manifest["files"].items()
           if not (P / f).exists() or sha256(P / f) != v["sha256"]]
    check("Parquet files match _parquet_manifest.json", not bad,
          f"{len(manifest['files'])} files" + (f"; bad: {bad}" if bad else ""))
    check("splits_v1.json hash", sha256(S / "splits_v1.json") == SPLITS_SHA256, SPLITS_SHA256[:12] + "…")
    check("Manifest belongs to freeze v1",
          manifest.get("splits_sha256") == SPLITS_SHA256 and manifest.get("freeze_dump_sha256") == DUMP_SHA256)

    if not all(results):
        print("\nFILES ARE DAMAGED OR NOT FREEZE v1 - re-download / re-copy the data folder; do not train on it.")
        return 1

    pq_files = {f: v for f, v in manifest["files"].items() if f.endswith(".parquet")}
    tables = {f[:-8]: pq.read_table(P / f) for f in pq_files}
    rows_bad = [f for f, v in pq_files.items() if tables[f[:-8]].num_rows != v["rows"]]
    check("Row counts match manifest", not rows_bad,
          f"{sum(t.num_rows for t in tables.values()):,} rows in {len(tables)} tables")

    # 2. splits --------------------------------------------------------------------------------
    sj = json.loads((S / "splits_v1.json").read_text(encoding="utf-8"))
    camp, brands = tables["campaigns"], tables["brand_profiles"]
    reqs, creators = tables["campaign_requirements"], tables["creator_profiles"]

    def tally(t, col):
        return dict(Counter(t[col].to_pylist()))

    check("Campaign split 397 / 87 / 164", tally(camp, "split") == EXPECTED["campaigns"], str(tally(camp, "split")))
    check("Brand split 231 / 51 / 44", tally(brands, "split") == EXPECTED["brands"], str(tally(brands, "split")))
    check("Requirements split 364 / 78 / 155", tally(reqs, "split") == EXPECTED["requirements"],
          str(tally(reqs, "split")))
    check("Creators 1,475 pool / 173 test_only", tally(creators, "creator_role") == EXPECTED["creators"],
          str(tally(creators, "creator_role")))

    c_split = dict(zip(camp["id"].to_pylist(), camp["split"].to_pylist(), strict=False))
    b_split = dict(zip(brands["id"].to_pylist(), brands["split"].to_pylist(), strict=False))
    json_c = {i: s for s in SPLITS for i in sj[s]["campaign_ids"]}
    json_b = {i: s for s in SPLITS for i in sj[s]["brand_ids"]}
    check("Campaign labels match splits_v1.json", c_split == json_c)
    check("Brand labels match splits_v1.json", b_split == json_b)

    ids = {s: {i for i, x in c_split.items() if x == s} for s in SPLITS}
    check("No campaign in two splits",
          not (ids["train"] & ids["validation"] or ids["train"] & ids["test"] or ids["validation"] & ids["test"]))

    owner_ok = all(b_split.get(b) == s for b, s in zip(camp["brand_profile_id"].to_pylist(),
                                                      camp["split"].to_pylist(), strict=False))
    check("Every campaign is in its brand's split (no brand leak)", owner_ok)
    req_ok = all(c_split.get(c) == s for c, s in zip(reqs["campaign_id"].to_pylist(), reqs["split"].to_pylist(), strict=False))
    check("Every requirement is in its campaign's split", req_ok)

    have_req = set(reqs["campaign_id"].to_pylist())
    no_req = Counter(s for i, s in c_split.items() if i not in have_req)
    drafts = Counter(s for s, st in zip(camp["split"].to_pylist(), camp["status"].to_pylist(), strict=False) if st == "DRAFT")
    check("Campaigns without requirements = DRAFT campaigns (33 / 9 / 9)",
          dict(no_req) == EXPECTED["draft"] == dict(drafts), str(dict(no_req)))

    pl_path = data / "eval" / "pair_labels.json"
    if pl_path.exists():
        labels = json.loads(pl_path.read_text(encoding="utf-8"))["pair_labels"]
        in_test = all(c_split.get(p["campaign_id"]) == "test" for p in labels)
        check("Human pair labels are all on test campaigns", in_test, f"{len(labels)} labels")

    # 3. leak guards ---------------------------------------------------------------------------
    late = []
    for name, t in tables.items():
        for f in t.schema:
            if pa.types.is_timestamp(f.type):
                n = pc.sum(pc.greater(t[f.name], pa.scalar(T0, f.type))).as_py() or 0
            elif pa.types.is_date(f.type) and (name, f.name) not in DATE_EXEMPT:
                n = pc.sum(pc.greater(t[f.name], pa.scalar(T0.date(), f.type))).as_py() or 0
            else:
                continue
            if n:
                late.append(f"{name}.{f.name}={n}")
    check("Nothing dated after the freeze (T0 2026-11-06 21:21:12 UTC)", not late, ", ".join(late))

    emails = tables["users"]["email"].to_pylist()
    check("All accounts anonymised (@frozen.local)", all(str(e).endswith("@frozen.local") for e in emails),
          f"{len(emails)} users")
    secret_cols = [f"{n}.{c}" for n, t in tables.items() for c in t.column_names
                   if any(w in c.lower() for w in ("password", "token", "secret", "api_key"))]
    check("No password / token / secret columns", not secret_cols, ", ".join(secret_cols))

    # summary ----------------------------------------------------------------------------------
    print("\nfingerprint for experiment logs:")
    print(json.dumps({"data": "brandbridge-freeze:v1", "splits_sha256": SPLITS_SHA256,
                      "freeze_dump_sha256": DUMP_SHA256, "t0": "2026-11-06T21:21:12Z"}, indent=2))
    passed = sum(results)
    if passed == len(results):
        print(f"\nALL {passed} CHECKS PASSED - this copy is safe to train on.")
        return 0
    print(f"\n{len(results) - passed} of {len(results)} CHECKS FAILED - do not train on this copy; tell Harsh.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
