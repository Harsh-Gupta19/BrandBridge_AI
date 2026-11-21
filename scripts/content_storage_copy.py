"""One-off local copy of content-understanding data into the squashed schema (storage Phase 1).

Reads the pre-squash local database (0019 layout: ml_model_versions, *_intent_predictions,
creator_output_snapshots, content_item_embeddings, ...) and writes the new layout
(cu_0001_content_understanding plus the local research tree). Localhost only: it refuses any
other host, so it can never reach Supabase. UUID primary keys are preserved.

Mapping (docs/storage_review/PHASE1_PLAN.md section 3):
- model text -> content_model_versions UUID; hex input hash -> 32-byte bytea;
- Output02/03 display names -> taxonomy ids; Output02 evidence = class probabilities only;
  Output03 evidence = script shares, review reason and ISO warning;
- snapshot summaries: Output02/03 labels -> ids, typed evidence computed from the summary;
- embeddings and the review queue -> research schema.

Usage (main tables are copied first with pg_dump/pg_restore, see PHASE1_RESULT.md):
  python scripts/content_storage_copy.py --source-url URL --target-url URL copy
  python scripts/content_storage_copy.py --source-url URL --target-url URL verify
"""

import argparse
import copy
import itertools
import json
import random
import sys
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

import psycopg
from app.core import taxonomy
from app.core.content_schema import CONTENT_HEAD
from app.services.content_aggregate import OUTPUTS, typed_evidence
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from sqlalchemy.engine import make_url

OLD_CONTENT = (
    "ml_model_versions",
    "content_item_predictions",
    "content_item_commercial_intent_predictions",
    "content_item_language_predictions",
    "content_item_human_labels",
    "creator_content_analysis",
    "creator_output_snapshots",
    "content_processing_jobs",
    "content_item_embeddings",
    "content_item_review_queue",
)
NEW_CONTENT = (
    "taxonomy_terms",
    "content_model_versions",
    "content_item_predictions",
    "content_item_commercial_predictions",
    "content_item_language_predictions",
    "content_item_human_labels",
    "creator_content_snapshots",
    "content_processing_jobs",
)
PAIRS = (  # (old table, new table)
    ("ml_model_versions", "content_model_versions"),
    ("content_item_predictions", "content_item_predictions"),
    ("content_item_commercial_intent_predictions", "content_item_commercial_predictions"),
    ("content_item_language_predictions", "content_item_language_predictions"),
    ("content_item_human_labels", "content_item_human_labels"),
    ("creator_output_snapshots", "creator_content_snapshots"),
    ("content_processing_jobs", "content_processing_jobs"),
    ("content_item_embeddings", "research.content_item_embeddings"),
    ("content_item_review_queue", "research.content_item_review_queue"),
)
O3_EVIDENCE = ("script_shares", "review_reason", "iso_mapping_warning")
BATCH = 2000


# ---- Connection guard ----


def conninfo(url):
    """Localhost only; returns a psycopg connection string."""
    u = make_url(url)
    if u.host not in ("127.0.0.1", "localhost") or not u.database:
        raise ValueError("Local PostgreSQL URL required; hosted databases are refused")
    return u.set(drivername="postgresql").render_as_string(hide_password=False)


# ---- Pure row mappings (unit tested) ----


def hash_bytes(value):
    if value is None:
        return None
    raw = bytes.fromhex(value)
    if len(raw) != 32:
        raise ValueError("Input hash must be 32 bytes")
    return raw


def map_model(row, identity):
    return {
        "id": identity,
        "model_version": row["model_version"],
        "task": row["task"],
        "status": row["status"],
        "taxonomy_version": row["taxonomy_version"],
        "preprocessing_version": row["preprocessing_version"],
        "output_schema_version": row["output_schema_version"],
        "encoder_id": row["encoder_id"],
        "encoder_revision": row["encoder_revision"],
        "manifest_sha256": row["manifest_hash"],
        "storage_uri": row["storage_uri"],
        "unavailable_label_ids": list(row["unavailable_tag_ids"] or []),
        "metrics": Jsonb(row["metrics_json"] or {}),
        "created_at": row["created_at"],
        "activated_at": row["activated_at"],
        "retired_at": row["retired_at"],
    }


def map_output01(row, models):
    return {
        "id": row["id"],
        "content_item_id": row["content_item_id"],
        "model_version_id": models[row["model_version"]],
        "input_sha256": hash_bytes(row["input_hash"]),
        "input_index": row["input_index"],
        "status": row["status"],
        "error_code": row["error_code"],
        "gate_reason": row["gate_reason"],
        "head_execution_status": Jsonb(row["head_execution_status"]),
        "category_id": row["category_id"],
        "category_score": row["category_score"],
        "category_top3": Jsonb(row["category_top3"]),
        "subcategory_id": row["subcategory_id"],
        "subcategory_score": row["subcategory_score"],
        "subject_tags": Jsonb(row["subject_tags"]),
        "editorial_formats": Jsonb(row["editorial_format"]),
        "intent_id": row["intent_id"],
        "intent_score": row["intent_score"],
        "truncated": row["truncated"],
        "original_token_count": row["original_token_count"],
        "review_flags": Jsonb(row["review_flags"]),
        "predicted_at": row["predicted_at"],
    }


def _shared(row, models):
    return {
        "id": row["id"],
        "content_item_id": row["content_item_id"],
        "model_version_id": models[row["model_version"]],
        "input_sha256": hash_bytes(row["input_hash"]),
        "input_index": row["input_index"],
        "status": row["status"],
        "error_code": row["error_code"],
        "needs_review": row["needs_review"],
        "score": row["score"],
        "predicted_at": row["predicted_at"],
    }


def commercial_evidence(payload):
    """Approved: only the four class probabilities, keyed by taxonomy id."""
    probabilities = (payload or {}).get("probabilities") or {}
    if not probabilities:
        return {}
    return {
        "probabilities": {
            taxonomy.to_id("commercial_intent", k): float(v) for k, v in probabilities.items()
        }
    }


def language_evidence(payload):
    evidence = (payload or {}).get("evidence") or {}
    return {k: evidence[k] for k in O3_EVIDENCE if k in evidence}


def to_id(kind, value):
    return None if value is None else taxonomy.to_id(kind, value)


def map_output02(row, models):
    value = _shared(row, models)
    value.update(
        commercial_intent_id=to_id("commercial_intent", row["commercial_intent"]),
        confidence_band=row["confidence_band"],
        decided_by=row["decided_by"],
        rule_name=row["rule_name"],
        sponsored_candidate=row["organic_or_sponsored_candidate"],
        dependency_prediction_id=row["dependency_prediction_id"],
        evidence=Jsonb(commercial_evidence(row["payload"])),
    )
    return value


def map_output03(row, models):
    value = _shared(row, models)
    value.update(
        language_group_id=to_id("language", row["language_group"]),
        script=row["script"],
        iso_codes=list(row["iso_languages"] or []),
        label_source=row["label_source"],
        rule_name=row["rule_name"],
        evidence=Jsonb(language_evidence(row["payload"])),
    )
    return value


HUMAN_KIND = {"commercial_intent": "commercial_intent", "language_group": "language"}


def map_human(row):
    refs = [
        (column, table)
        for column, table in (
            ("prediction_id", "output01"),
            ("commercial_prediction_id", "output02"),
            ("language_prediction_id", "output03"),
        )
        if row[column] is not None
    ]
    if len(refs) != 1:
        raise ValueError("A human label must review exactly one prediction")
    column, table = refs[0]
    label = row["label_value"]
    if row["head"] in HUMAN_KIND:
        label = taxonomy.to_id(HUMAN_KIND[row["head"]], label)
    return {
        "id": row["id"],
        "content_item_id": row["content_item_id"],
        "prediction_table": table,
        "prediction_id": row[column],
        "input_sha256": hash_bytes(row["input_hash"]),
        "head": row["head"],
        "label_value": Jsonb(label),
        "labelled_by": row["labelled_by"],
        "labelled_at": row["labelled_at"],
        "source": row["source"],
        "supersedes_id": row["supersedes_id"],
    }


def map_summary(summary):
    """Output02/03 labels become taxonomy ids, re-sorted exactly as `distribution` sorts."""
    result = copy.deepcopy(summary)
    for output, field, kind in (
        ("02", "commercial_intent", "commercial_intent"),
        ("03", "language_group", "language"),
    ):
        mix = result["outputs"][output].get(field)
        if not mix:
            continue
        for label in mix["labels"]:
            label["id"] = taxonomy.to_id(kind, label["id"])
        mix["labels"].sort(key=lambda label: (-label["count"], label["id"]))
    return result


def map_snapshot(row, models):
    summary = map_summary(row["summary"])
    return {
        "id": row["id"],
        "creator_id": row["creator_id"],
        "contract_hash": row["contract_hash"],
        "input_digest": row["input_digest"],
        "policy_version": row["policy_version"],
        "model_version_ids": [models[row["model_versions"][o]] for o in OUTPUTS],
        "summary": Jsonb(summary),
        "computed_at": row["computed_at"],
        **typed_evidence(summary),
    }


def map_embedding(row, encoder_models):
    return {
        "id": row["id"],
        "content_item_id": row["content_item_id"],
        "model_version_id": encoder_models[(row["encoder_id"], row["encoder_revision"])],
        "input_sha256": hash_bytes(row["input_hash"]),
        "embedding": row["embedding"],
        "created_at": row["created_at"],
    }


def map_queue(row):
    return {**row, "reasons": Jsonb(row["reasons"])}


# ---- Copy ----


def stream(source, sql, name):
    with source.cursor(name=name, row_factory=dict_row) as cur:
        cur.itersize = BATCH
        cur.execute(sql)
        yield from cur


def write(target, table, rows):
    """COPY rows into the target table; row triggers and constraints still apply."""
    rows = iter(rows)
    first = next(rows, None)
    if first is None:
        return 0
    columns = list(first)
    written = 0
    with target.cursor() as cur, cur.copy(
        "COPY " + table + " (" + ",".join(columns) + ") FROM STDIN"
    ) as copy_in:
        for row in itertools.chain([first], rows):
            copy_in.write_row([row[c] for c in columns])
            written += 1
    return written


def check_target(target):
    head = target.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    if head != CONTENT_HEAD:
        raise ValueError("Target must be at " + CONTENT_HEAD)
    if target.execute("SELECT to_regclass('research.content_item_embeddings')").fetchone()[0] is None:
        raise ValueError("Run the research tree on the target first")
    for table in NEW_CONTENT[1:] + ("research.content_item_embeddings",):
        if target.execute("SELECT count(*) FROM " + table).fetchone()[0]:
            raise ValueError(table + " is not empty; refusing to copy twice")


def run_copy(source, target):
    from uuid import uuid4

    check_target(target)
    counts = {}
    models = {}
    rows = []
    for row in stream(source, "SELECT * FROM ml_model_versions ORDER BY created_at", "m"):
        models[row["model_version"]] = uuid4()
        rows.append(map_model(row, models[row["model_version"]]))
    counts["content_model_versions"] = write(target, "content_model_versions", rows)
    by_version = {r["model_version"]: r for r in rows}
    # Per-row versions in Output02/03 must equal the registry before they are dropped.
    for old in ("content_item_commercial_intent_predictions", "content_item_language_predictions"):
        for version, tax, pre, out in source.execute(
            "SELECT DISTINCT model_version, taxonomy_version, preprocessing_version, "
            "output_schema_version FROM " + old
        ):
            m = by_version[version]
            if (tax, pre, out) != (
                m["taxonomy_version"],
                m["preprocessing_version"],
                m["output_schema_version"],
            ):
                raise ValueError("Per-row versions differ from the registry in " + old)
    counts["content_item_predictions"] = write(
        target,
        "content_item_predictions",
        (map_output01(r, models) for r in stream(
            source, "SELECT * FROM content_item_predictions ORDER BY id", "o1")),
    )
    counts["content_item_commercial_predictions"] = write(
        target,
        "content_item_commercial_predictions",
        (map_output02(r, models) for r in stream(
            source, "SELECT * FROM content_item_commercial_intent_predictions ORDER BY id", "o2")),
    )
    counts["content_item_language_predictions"] = write(
        target,
        "content_item_language_predictions",
        (map_output03(r, models) for r in stream(
            source, "SELECT * FROM content_item_language_predictions ORDER BY id", "o3")),
    )
    # Supersedes chains need parents first.
    counts["content_item_human_labels"] = write(
        target,
        "content_item_human_labels",
        (map_human(r) for r in stream(
            source, "SELECT * FROM content_item_human_labels ORDER BY labelled_at, id", "h")),
    )
    counts["creator_content_snapshots"] = write(
        target,
        "creator_content_snapshots",
        (map_snapshot(r, models) for r in stream(
            source, "SELECT * FROM creator_output_snapshots ORDER BY computed_at, id", "s")),
    )
    counts["content_processing_jobs"] = write(
        target,
        "content_processing_jobs",
        (dict(r, result=Jsonb(r["result"])) for r in stream(
            source, "SELECT * FROM content_processing_jobs ORDER BY id", "j")),
    )
    encoder_models = {
        (m["encoder_id"], m["encoder_revision"]): m["id"]
        for m in rows
        if m["task"] == "output01_caption"
    }
    counts["research.content_item_embeddings"] = write(
        target,
        "research.content_item_embeddings",
        (map_embedding(r, encoder_models) for r in stream(
            source,
            "SELECT id, content_item_id, encoder_id, encoder_revision, input_hash, "
            "embedding::text AS embedding, created_at FROM content_item_embeddings ORDER BY id",
            "e")),
    )
    counts["research.content_item_review_queue"] = write(
        target,
        "research.content_item_review_queue",
        (map_queue(r) for r in stream(
            source, "SELECT * FROM content_item_review_queue ORDER BY id", "q")),
    )
    target.commit()
    return counts


# ---- Verify ----


def public_tables(conn):
    return {
        r[0]
        for r in conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='public' AND table_type='BASE TABLE'"
        )
    }


def count(conn, table):
    return conn.execute("SELECT count(*) FROM " + table).fetchone()[0]


def distribution(conn, sql):
    return Counter({k: n for k, n in conn.execute(sql)})


def mapped(counter, kind):
    out = Counter()
    for k, n in counter.items():
        out[to_id(kind, k)] += n
    return out


def normalise(value):
    """Comparable plain values (Jsonb wrappers unwrapped, numerics as float, bytes kept)."""
    if isinstance(value, Jsonb):
        return value.obj
    if isinstance(value, Decimal):
        return float(value)
    return value


def same(expected, stored):
    """Names of the fields where the stored row differs from the expected mapped row."""
    return [k for k, v in expected.items() if normalise(v) != normalise(stored[k])]


DISTRIBUTIONS = (
    # (name, old SQL, new SQL, kind to map old names, or None)
    ("output01.status",
     "SELECT status, count(*) FROM content_item_predictions GROUP BY 1",
     "SELECT status, count(*) FROM content_item_predictions GROUP BY 1", None),
    ("output01.category",
     "SELECT category_id, count(*) FROM content_item_predictions GROUP BY 1",
     "SELECT category_id, count(*) FROM content_item_predictions GROUP BY 1", None),
    ("output01.subcategory",
     "SELECT subcategory_id, count(*) FROM content_item_predictions GROUP BY 1",
     "SELECT subcategory_id, count(*) FROM content_item_predictions GROUP BY 1", None),
    ("output01.intent",
     "SELECT intent_id, count(*) FROM content_item_predictions GROUP BY 1",
     "SELECT intent_id, count(*) FROM content_item_predictions GROUP BY 1", None),
    ("output01.subject_tags",
     "SELECT x->>'id', count(*) FROM content_item_predictions, jsonb_array_elements(subject_tags) x GROUP BY 1",
     "SELECT x->>'id', count(*) FROM content_item_predictions, jsonb_array_elements(subject_tags) x GROUP BY 1",
     None),
    ("output01.editorial_formats",
     "SELECT x->>'id', count(*) FROM content_item_predictions, jsonb_array_elements(editorial_format) x GROUP BY 1",
     "SELECT x->>'id', count(*) FROM content_item_predictions, jsonb_array_elements(editorial_formats) x GROUP BY 1",
     None),
    ("output02.status",
     "SELECT status, count(*) FROM content_item_commercial_intent_predictions GROUP BY 1",
     "SELECT status, count(*) FROM content_item_commercial_predictions GROUP BY 1", None),
    ("output02.commercial_intent",
     "SELECT commercial_intent, count(*) FROM content_item_commercial_intent_predictions GROUP BY 1",
     "SELECT commercial_intent_id, count(*) FROM content_item_commercial_predictions GROUP BY 1",
     "commercial_intent"),
    ("output02.confidence_band",
     "SELECT confidence_band, count(*) FROM content_item_commercial_intent_predictions GROUP BY 1",
     "SELECT confidence_band, count(*) FROM content_item_commercial_predictions GROUP BY 1", None),
    ("output02.sponsored_candidate",
     "SELECT organic_or_sponsored_candidate, count(*) FROM content_item_commercial_intent_predictions GROUP BY 1",
     "SELECT sponsored_candidate, count(*) FROM content_item_commercial_predictions GROUP BY 1", None),
    ("output02.with_probabilities",
     "SELECT payload->'probabilities' <> '{}'::jsonb, count(*) FROM content_item_commercial_intent_predictions GROUP BY 1",
     "SELECT evidence ? 'probabilities', count(*) FROM content_item_commercial_predictions GROUP BY 1",
     None),
    ("output03.status",
     "SELECT status, count(*) FROM content_item_language_predictions GROUP BY 1",
     "SELECT status, count(*) FROM content_item_language_predictions GROUP BY 1", None),
    ("output03.language_group",
     "SELECT language_group, count(*) FROM content_item_language_predictions GROUP BY 1",
     "SELECT language_group_id, count(*) FROM content_item_language_predictions GROUP BY 1",
     "language"),
    ("output03.script",
     "SELECT script, count(*) FROM content_item_language_predictions GROUP BY 1",
     "SELECT script, count(*) FROM content_item_language_predictions GROUP BY 1", None),
    ("output03.iso_codes",
     "SELECT x, count(*) FROM content_item_language_predictions, jsonb_array_elements_text(iso_languages) x GROUP BY 1",
     "SELECT x, count(*) FROM content_item_language_predictions, unnest(iso_codes) x GROUP BY 1",
     None),
)


def fetch_one(conn, sql, value):
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(sql, (value,)).fetchone()


def run_verify(source, target, *, samples=20, seed=20261121):
    report = {"counts": {}, "main_tables": {}, "distributions": {}, "samples": [], "problems": []}
    problems = report["problems"]
    # 1) Row counts: content pairs and every main table.
    for old, new in PAIRS:
        a, b = count(source, old), count(target, new)
        report["counts"][new] = {"old": a, "new": b}
        if a != b:
            problems.append("count " + new)
    report["counts"]["taxonomy_terms"] = {"new": count(target, "taxonomy_terms")}
    main_old = public_tables(source) - set(OLD_CONTENT) - {"alembic_version"}
    main_new = public_tables(target) - set(NEW_CONTENT) - {"alembic_version"}
    if main_old != main_new:
        problems.append("main table sets differ: " + str(sorted(main_old ^ main_new)))
    for table in sorted(main_old & main_new):
        a, b = count(source, table), count(target, table)
        report["main_tables"][table] = a
        if a != b:
            problems.append("main count " + table)
    # 2) Label distributions per id (old names mapped).
    for name, old_sql, new_sql, kind in DISTRIBUTIONS:
        a = distribution(source, old_sql)
        if kind:
            a = mapped(a, kind)
        b = distribution(target, new_sql)
        report["distributions"][name] = {str(k): n for k, n in sorted(b.items(), key=str)}
        if a != b:
            problems.append("distribution " + name)
    # 3) Random posts compared field by field across all three outputs.
    models = {
        r[1]: r[0] for r in target.execute("SELECT id, model_version FROM content_model_versions")
    }
    ids = [
        r[0]
        for r in source.execute(
            "SELECT DISTINCT content_item_id FROM content_item_predictions ORDER BY 1"
        )
    ]
    picked = random.Random(seed).sample(ids, min(samples, len(ids)))
    checks = (
        ("output01", "content_item_predictions", "content_item_predictions", map_output01),
        ("output02", "content_item_commercial_intent_predictions",
         "content_item_commercial_predictions", map_output02),
        ("output03", "content_item_language_predictions",
         "content_item_language_predictions", map_output03),
    )
    for item in picked:
        entry = {"content_item_id": str(item)}
        for output, old, new, mapper in checks:
            with source.cursor(row_factory=dict_row) as cur:
                old_rows = cur.execute(
                    "SELECT * FROM " + old + " WHERE content_item_id=%s ORDER BY id", (item,)
                ).fetchall()
            with target.cursor(row_factory=dict_row) as cur:
                new_rows = cur.execute(
                    "SELECT * FROM " + new + " WHERE content_item_id=%s ORDER BY id", (item,)
                ).fetchall()
            diffs = []
            if len(old_rows) != len(new_rows):
                diffs.append("row count")
            for o, n in zip(old_rows, new_rows, strict=False):
                diffs += same(mapper(o, models), n)
            entry[output] = {"rows": len(new_rows), "differences": diffs}
            if diffs:
                problems.append("sample " + str(item) + " " + output + " " + ",".join(diffs))
        report["samples"].append(entry)
    # 4) Snapshots: mapped summaries and typed evidence equal what was stored.
    differing = 0
    for row in stream(source, "SELECT * FROM creator_output_snapshots ORDER BY id", "sv"):
        stored = fetch_one(
            target, "SELECT * FROM creator_content_snapshots WHERE id=%s", row["id"]
        )
        expected = map_snapshot(row, models)
        if stored is None or same(expected, stored):
            differing += 1
    report["snapshots_differing"] = differing
    if differing:
        problems.append("snapshots differing: " + str(differing))
    # 5) Output02 dependencies resolve to the same post and input revision.
    report["dependency_mismatches"] = target.execute(
        "SELECT count(*) FROM content_item_commercial_predictions c "
        "JOIN content_item_predictions p ON p.id = c.dependency_prediction_id "
        "WHERE p.content_item_id <> c.content_item_id OR p.input_sha256 <> c.input_sha256"
    ).fetchone()[0]
    if report["dependency_mismatches"]:
        problems.append("dependency mismatches")
    report["status"] = "verified" if not problems else "problems"
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--source-url", required=True)
    p.add_argument("--target-url", required=True)
    p.add_argument("--report-dir", default=str(ROOT / ".local/storage_squash"))
    p.add_argument("action", choices=["copy", "verify"])
    args = p.parse_args()
    source_info, target_info = conninfo(args.source_url), conninfo(args.target_url)
    if source_info == target_info:
        raise SystemExit("Source and target must differ")
    with (
        psycopg.connect(source_info) as source,
        psycopg.connect(target_info) as target,
    ):
        source.read_only = True
        if args.action == "copy":
            result = {"counts": run_copy(source, target)}
        else:
            result = run_verify(source, target)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = Path(args.report_dir) / ("copy_" + args.action + "_" + stamp + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2, default=str) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k not in ("samples", "main_tables")},
                     indent=2, default=str))
    print("report:", path)
    if result.get("status") == "problems":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
