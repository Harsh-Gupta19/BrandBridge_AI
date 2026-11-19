"""Finalize 81 public + 9,919 synthetic Instagram captions in the training database.

Semantic labels are authored by AI assistants reading each caption; this module only does
selection, batching, validation, review sampling, deterministic fields, versioned database
commits and reports. It never generates semantic labels from keywords, never calls a paid
API and writes only to the local training database (localhost:5436).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
import re
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from data import TAXONOMY, script_of

HOLDER = Path(
    "/Users/mohitgupta1989/Documents/00. ePGD AI and DS/06. AI in Practise/"
    "BrandBridge_Taxonomy_Database_v1_Final_Holder"
)
CONTAINER = "brandbridge_taxonomy_training_v1"
DATABASE = "brandbridge_annotation_training"
PORT = 5436
RUN_ID = "ai_caption_ig10k_20261118_v1"
RUN_SOURCE = "AI_DIRECT_SEMANTIC"
RUN_DIR = HOLDER / "annotation_runs" / "2026-11-18_instagram_10k_ai_caption_v1"
SEED = "brandbridge_ig10k_20261118"
GUIDE = HERE / "caption_finalization_guide.md"
EXPECTED = {"PUBLIC_OBSERVABLE": 81, "SYNTHETIC": 9919}
BATCH_SIZE = 500
PART_SIZE = 250
REVIEW_FRACTION = 0.05
EXPANDED_REVIEW_FRACTION = 0.15
SYSTEMATIC_ERROR_RATE = 0.10
MIN_FREE_BYTES = 1 << 30  # refuse database writes/backups below 1 GiB free on the host
ANNOTATOR = (
    "Legacy Claude drafts and resumed Codex assistants; per-post authorship recorded"
)

PURPOSES = {
    "teach": "teach",
    "inform": "inform",
    "review": "inform",
    "entertain": "entertain",
    "share_experience": "share_experience",
    "inspire": "inspire",
    "engage": "engage",
    "promote": None,
    "unclear": "unclear",
}
STYLES = {
    "instructional",
    "narrative",
    "analytical",
    "promotional",
    "descriptive",
    "conversational",
    "humorous",
    "performance",
    "poetic",
    "news_report",
    "abstract",
    "unclear",
}
CAT_CHECKS = {"consistent", "conflict", "insufficient_text"}
CONFIDENCE = {"high", "medium", "low"}
FLAGS = {
    "category_conflict",
    "possible_undisclosed_promotion",
    "disclosure_present",
    "multi_topic",
    "relies_on_unseen_media",
    "ambiguous_language",
    "unusual",
}
FIELDS = [
    "post_id",
    "sha",
    "cat_check",
    "cap_cat",
    "sub",
    "sec_cat",
    "sec_sub",
    "tags",
    "topics",
    "formats",
    "purpose",
    "commercial",
    "comm_status",
    "lang",
    "lang_detail",
    "style",
    "audience",
    "conf",
    "uncertain",
    "flags",
    "evidence",
    "note",
]

ELIGIBLE_SQL = """
SELECT p.id::text AS post_id, p.creator_id::text AS creator_id, p.caption,
       p.organic_or_sponsored::text AS organic_or_sponsored,
       d.data_provenance, d.partition, a.id AS prior_annotation_id, a.run_id AS prior_run_id,
       a.status AS prior_status, a.caption_sha256, a.category_id AS ref_cat
FROM public.creator_content_items p
JOIN public.social_accounts s ON s.id = p.social_account_id
JOIN annotation.dataset_membership d ON d.post_id = p.id
JOIN annotation.current_post_annotations a ON a.post_id = p.id
JOIN splits.creator_role r ON r.creator_id = p.creator_id
WHERE s.platform = 'INSTAGRAM' AND r.role = 'pool' AND a.status = 'imported_partial'
  AND NOT EXISTS (
    SELECT 1 FROM annotation.content_post_annotations o
    WHERE o.post_id = p.id AND (o.run_id <> a.run_id
      OR o.status IN ('model_prediction', 'human_reviewed')))
ORDER BY p.id
"""

BASELINE_SQL = {
    "posts": "SELECT count(*) FROM public.creator_content_items",
    "creators": "SELECT count(DISTINCT creator_id) FROM public.creator_content_items",
    "annotation_rows_by_status": """SELECT status || '/' || is_current, count(*)
        FROM annotation.content_post_annotations GROUP BY 1 ORDER BY 1""",
    "instagram_current": """SELECT d.data_provenance || '/' || a.status, count(*)
        FROM public.creator_content_items p
        JOIN public.social_accounts s ON s.id = p.social_account_id
        JOIN annotation.dataset_membership d ON d.post_id = p.id
        JOIN annotation.current_post_annotations a ON a.post_id = p.id
        JOIN splits.creator_role r ON r.creator_id = p.creator_id
        WHERE s.platform = 'INSTAGRAM' AND r.role = 'pool' GROUP BY 1 ORDER BY 1""",
    "runs": "SELECT id, count(*) FROM annotation.content_annotation_runs GROUP BY 1",
}

INTEGRITY_SQL = {
    "captions": """SELECT md5(string_agg(id::text || ':' ||
        encode(sha256(convert_to(coalesce(caption, ''), 'UTF8')), 'hex'), ',' ORDER BY id))
        FROM public.creator_content_items""",
    "source_items": """SELECT md5(string_agg(md5(row(c.*)::text), ',' ORDER BY id))
        FROM public.creator_content_items c""",
    "creator_profiles": """SELECT md5(string_agg(md5(row(c.*)::text), ',' ORDER BY id))
        FROM public.creator_profiles c""",
    "social_accounts": """SELECT md5(string_agg(md5(row(c.*)::text), ',' ORDER BY id))
        FROM public.social_accounts c""",
    "creator_role": """SELECT md5(string_agg(md5(row(c.*)::text), ','
        ORDER BY md5(row(c.*)::text))) FROM splits.creator_role c""",
    "dataset_membership": """SELECT md5(string_agg(md5(row(m.*)::text), ',' ORDER BY post_id))
        FROM annotation.dataset_membership m""",
    "taxonomy_versions": """SELECT md5(string_agg(md5(row(t.*)::text), ',' ORDER BY id))
        FROM annotation.content_taxonomy_versions t""",
    "taxonomy_terms": """SELECT md5(string_agg(md5(row(t.*)::text), ','
        ORDER BY kind, id)) FROM annotation.content_taxonomy_terms t""",
    "import_rows_payload": """SELECT md5(string_agg(md5((row(a.id, a.post_id, a.run_id,
        a.caption_sha256, a.category_id, a.subcategory_id, a.subject_tag_ids,
        a.editorial_format_ids, a.topics, a.hashtags, a.intent_id, a.commercial_intent_id,
        a.language_id, a.status, a.field_metadata, a.original_labels,
        a.mapping_metadata))::text), ',' ORDER BY a.id))
        FROM annotation.content_post_annotations a WHERE a.run_id <> %(run)s""",
}


# ---------------------------------------------------------------- helpers


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def key(*parts: str) -> str:
    return sha256_text(":".join((SEED, *parts)))


def canonical(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path.name}:{number}: invalid JSON ({exc})") from exc
    return rows


def write_new(path: Path, text: str) -> None:
    """Write once; identical content is idempotent, different content is refused."""
    if path.exists():
        if path.read_text(encoding="utf-8") != text:
            raise RuntimeError(f"Refusing to change immutable file {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_replaceable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def jsonl(rows) -> str:
    return "".join(
        json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows
    )


def extract_hashtags(text: str) -> list[str]:
    """Same rule as caption_annotation.contracts.extract_hashtags (kept dependency-free)."""
    clean = re.sub(r"(?:https?://|www\.)\S+", " ", text, flags=re.IGNORECASE)
    tags, index = [], 0
    while index < len(clean):
        if clean[index] != "#":
            index += 1
            continue
        start = index
        index += 1
        if index == len(clean) or not (
            clean[index] == "_" or unicodedata.category(clean[index])[0] in {"L", "N"}
        ):
            continue
        while index < len(clean) and (
            clean[index] == "_"
            or unicodedata.category(clean[index])[0] in {"L", "N", "M"}
        ):
            index += 1
        tags.append(clean[start:index])
    return tags


def env_values(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip("\"'")
    return values


def connect(admin: bool = False):
    import psycopg

    secret = env_values(HOLDER / ".env.training")
    user, password = (
        ("postgres", secret["POSTGRES_PASSWORD"])
        if admin
        else ("training_reader", secret["TRAINING_READER_PASSWORD"])
    )
    conn = psycopg.connect(
        host="127.0.0.1", port=PORT, user=user, password=password, dbname=DATABASE
    )
    if conn.execute("SELECT current_database()").fetchone()[0] != DATABASE:
        raise RuntimeError("Unexpected database")
    return conn


# ---------------------------------------------------------------- taxonomy


def load_vocabulary(conn) -> dict:
    rows = conn.execute(
        """SELECT kind, id, name, parent_id, definition, rules
        FROM annotation.content_taxonomy_terms WHERE taxonomy_id = %s ORDER BY kind, id""",
        (TAXONOMY,),
    ).fetchall()
    terms = [
        {"kind": k, "id": i, "name": n, "parent_id": p, "definition": d, "rules": r}
        for k, i, n, p, d, r in rows
    ]
    file_terms = json.loads((HOLDER / "inputs/taxonomy.json").read_text())["terms"]
    simple = sorted((t["kind"], t["id"], t["name"], t["parent_id"]) for t in terms)
    if simple != sorted(
        (t["kind"], t["id"], t["name"], t["parent_id"]) for t in file_terms
    ):
        raise RuntimeError("Database taxonomy terms differ from inputs/taxonomy.json")
    counts = Counter(t["kind"] for t in terms)
    expected = {
        "category": 15,
        "subcategory": 74,
        "subject_tag": 90,
        "editorial_format": 16,
        "intent": 7,
        "commercial_intent": 4,
        "language": 5,
    }
    if dict(counts) != expected:
        raise RuntimeError(f"Unexpected taxonomy counts {dict(counts)}")
    return vocabulary_from_terms(terms)


def vocabulary_from_terms(terms: list[dict]) -> dict:
    by_kind = defaultdict(dict)
    for t in terms:
        by_kind[t["kind"]][t["id"]] = t
    return {
        "terms": terms,
        "category": set(by_kind["category"]),
        "subcategory": {i: t["parent_id"] for i, t in by_kind["subcategory"].items()},
        "subject_tag": {i: t["parent_id"] for i, t in by_kind["subject_tag"].items()},
        "editorial_format": set(by_kind["editorial_format"]),
        "intent": set(by_kind["intent"]),
        "commercial_intent": set(by_kind["commercial_intent"]),
        "language": set(by_kind["language"]),
    }


def vocabulary_markdown(vocab: dict) -> str:
    terms = vocab["terms"]
    out = [f"# Controlled vocabulary for {TAXONOMY} (generated from the database)\n"]
    cats = [t for t in terms if t["kind"] == "category"]
    out.append("## Categories (`ref_cat`, `cap_cat`, `sec_cat`)\n")
    for t in cats:
        out.append(f"- `{t['id']}` {t['name']}: {t['definition']}")
    out.append("\n## Subcategories (`sub`, `sec_sub`) by parent\n")
    for c in cats:
        subs = [
            t for t in terms if t["kind"] == "subcategory" and t["parent_id"] == c["id"]
        ]
        if subs:
            out.append(f"- {c['name']}: " + ", ".join(f"`{s['id']}`" for s in subs))
    out.append("\n## Subject tags (`tags`) by home category\n")
    for c in [*cats, {"id": None, "name": "Cross-cutting (any category)"}]:
        tags = [
            t for t in terms if t["kind"] == "subject_tag" and t["parent_id"] == c["id"]
        ]
        if tags:
            out.append(f"- {c['name']}: " + ", ".join(f"`{s['id']}`" for s in tags))
    for kind, title in [
        ("editorial_format", "Editorial formats (`formats`, max 2)"),
        ("commercial_intent", "Commercial intent (`commercial`)"),
        ("language", "Language groups (`lang`)"),
        ("intent", "Intent (derived by code from `purpose`)"),
    ]:
        out.append(f"\n## {title}\n")
        for t in terms:
            if t["kind"] == kind:
                gloss = f": {t['definition']}" if t["definition"] else ""
                out.append(f"- `{t['id']}` {t['name']}{gloss}")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- selection


def select_synthetic(rows: list[dict], quota: int) -> list[dict]:
    """Proportional by reference category, round-robin across creators, seeded hash order."""
    by_cat = defaultdict(list)
    for r in rows:
        by_cat[r["ref_cat"]].append(r)
    total = len(rows)
    exact = {c: quota * len(v) / total for c, v in by_cat.items()}
    alloc = {c: math.floor(x) for c, x in exact.items()}
    remainder = quota - sum(alloc.values())
    for c in sorted(exact, key=lambda c: (-(exact[c] - alloc[c]), key("cat", c)))[
        :remainder
    ]:
        alloc[c] += 1
    chosen = []
    for c, items in sorted(by_cat.items()):
        per_creator = defaultdict(list)
        for r in items:
            per_creator[r["creator_id"]].append(r)
        ranked = []
        for creator, posts in per_creator.items():
            posts.sort(key=lambda r: key("post", r["post_id"]))
            ranked += [
                (rank, key("rr", creator, str(rank)), r) for rank, r in enumerate(posts)
            ]
        ranked.sort(key=lambda x: (x[0], x[1]))
        chosen += [r for _, _, r in ranked[: alloc[c]]]
    if len(chosen) != quota or len({r["post_id"] for r in chosen}) != quota:
        raise RuntimeError("Synthetic selection size mismatch")
    return chosen


def snapshot(conn) -> dict:
    out = {}
    for name, sql in BASELINE_SQL.items():
        rows = conn.execute(sql).fetchall()
        out[name] = rows[0][0] if len(rows[0]) == 1 else {str(k): v for k, v in rows}
    for name, sql in INTEGRITY_SQL.items():
        params = {"run": RUN_ID} if "%(run)s" in sql else None
        out.setdefault("integrity", {})[name] = conn.execute(sql, params).fetchone()[0]
    return out


def cmd_select(args) -> None:
    sel_dir = RUN_DIR / "selection"
    with connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        vocab = load_vocabulary(conn)
        baseline = snapshot(conn)
        cur = conn.execute(ELIGIBLE_SQL)
        names = [d.name for d in cur.description]
        eligible = [dict(zip(names, r)) for r in cur.fetchall()]
    for r in eligible:
        if sha256_text(r["caption"]) != r["caption_sha256"]:
            raise RuntimeError(f"Stored caption hash differs for {r['post_id']}")
    by_prov = defaultdict(list)
    for r in eligible:
        by_prov[r["data_provenance"]].append(r)
    available = {k: len(v) for k, v in by_prov.items()}
    print("eligible:", available)
    if available.get("PUBLIC_OBSERVABLE") != EXPECTED["PUBLIC_OBSERVABLE"]:
        raise RuntimeError(f"Public count discrepancy: {available}")
    if available.get("SYNTHETIC", 0) < EXPECTED["SYNTHETIC"]:
        raise RuntimeError(f"Not enough synthetic captions: {available}")
    public = sorted(
        by_prov["PUBLIC_OBSERVABLE"], key=lambda r: key("post", r["post_id"])
    )
    synthetic = select_synthetic(by_prov["SYNTHETIC"], EXPECTED["SYNTHETIC"])
    synthetic.sort(key=lambda r: key("order", r["post_id"]))
    batches = [("b001", public)] + [
        (f"b{n + 2:03d}", synthetic[i : i + BATCH_SIZE])
        for n, i in enumerate(range(0, len(synthetic), BATCH_SIZE))
    ]
    selection = []
    for batch_id, rows in batches:
        for r in rows:
            selection.append(
                {
                    "post_id": r["post_id"],
                    "batch_id": batch_id,
                    "data_provenance": r["data_provenance"],
                    "creator_id": r["creator_id"],
                    "partition": r["partition"],
                    "ref_cat": r["ref_cat"],
                    "caption_sha256": r["caption_sha256"],
                    "prior_annotation_id": r["prior_annotation_id"],
                    "prior_run_id": r["prior_run_id"],
                    "prior_status": r["prior_status"],
                    "organic_or_sponsored": r["organic_or_sponsored"],
                }
            )
    guide_dir = RUN_DIR / "guide"
    write_new(guide_dir / "guide.md", GUIDE.read_text(encoding="utf-8"))
    write_new(guide_dir / "vocabulary.md", vocabulary_markdown(vocab))
    write_new(sel_dir / "selection.jsonl", jsonl(selection))
    captions = {r["post_id"]: r["caption"] for r in eligible}
    for batch_id, rows in batches:
        bdir = RUN_DIR / "batches" / batch_id
        inputs = [
            {
                "post_id": r["post_id"],
                "sha": r["caption_sha256"],
                "ref_cat": r["ref_cat"],
                "caption": captions[r["post_id"]],
            }
            for r in rows
        ]
        for p, start in enumerate(range(0, len(inputs), PART_SIZE), 1):
            write_new(
                bdir / f"input/part_{p:02d}.jsonl",
                jsonl(inputs[start : start + PART_SIZE]),
            )
    creators = Counter(r["creator_id"] for r in synthetic)
    manifest = {
        "run_id": RUN_ID,
        "created_at": now(),
        "selection_method": (
            "All eligible PUBLIC_OBSERVABLE. SYNTHETIC: proportional quotas per reference "
            "category (largest remainder, seeded ties); within each category round-robin "
            "across creators, ordering each creator's posts and each round by seeded SHA-256."
        ),
        "eligibility": ELIGIBLE_SQL.strip(),
        "seed": SEED,
        "taxonomy_id": TAXONOMY,
        "taxonomy_json_sha256": sha256_file(HOLDER / "inputs/taxonomy.json"),
        "taxonomy_zip_sha256": json.loads(
            (HOLDER / "inputs/taxonomy.json").read_text()
        )["source_sha256"],
        "guide_sha256": sha256_file(guide_dir / "guide.md"),
        "vocabulary_sha256": sha256_file(guide_dir / "vocabulary.md"),
        "selection_sha256": sha256_file(sel_dir / "selection.jsonl"),
        "eligible_counts": available,
        "selected_counts": dict(Counter(r["data_provenance"] for r in selection)),
        "synthetic_creators": len(creators),
        "synthetic_max_per_creator": max(creators.values()),
        "synthetic_by_category": dict(
            sorted(Counter(r["ref_cat"] for r in synthetic).items())
        ),
        "batches": {b: len(rows) for b, rows in batches},
        "baseline": baseline,
    }
    old = sel_dir / "selection_manifest.json"
    if old.exists():
        prev = json.loads(old.read_text())
        same = all(
            prev[k] == manifest[k]
            for k in ["selection_sha256", "guide_sha256", "vocabulary_sha256", "seed"]
        )
        if not same:
            raise RuntimeError("Existing selection differs; refusing to change it")
        print("Selection already saved and identical; nothing changed.")
        return
    write_new(old, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    print(
        json.dumps(
            {
                k: manifest[k]
                for k in [
                    "selected_counts",
                    "synthetic_creators",
                    "synthetic_max_per_creator",
                    "batches",
                ]
            },
            indent=1,
        )
    )


# ---------------------------------------------------------------- validation


def load_selection() -> dict[str, dict]:
    manifest = json.loads((RUN_DIR / "selection/selection_manifest.json").read_text())
    path = RUN_DIR / "selection/selection.jsonl"
    if sha256_file(path) != manifest["selection_sha256"]:
        raise RuntimeError("selection.jsonl changed after it was saved")
    return {r["post_id"]: r for r in read_jsonl(path)}


def batch_inputs(batch_id: str) -> list[dict]:
    rows = []
    for p in sorted((RUN_DIR / "batches" / batch_id / "input").glob("part_*.jsonl")):
        rows += read_jsonl(p)
    return rows


def validate_row(row: dict, inp: dict, vocab: dict) -> list[str]:
    e = []
    missing = [f for f in FIELDS if f not in row]
    extra = [f for f in row if f not in FIELDS]
    if missing or extra:
        return [f"fields missing={missing} extra={extra}"]
    if row["post_id"] != inp["post_id"] or row["sha"] != inp["sha"]:
        e.append("post_id/sha differs from input")
    ref = inp["ref_cat"]
    subs, tags = vocab["subcategory"], vocab["subject_tag"]
    if row["cat_check"] not in CAT_CHECKS:
        e.append("cat_check")
    if row["cap_cat"] not in vocab["category"]:
        e.append("cap_cat unknown")
    if row["cat_check"] == "consistent" and row["cap_cat"] != ref:
        e.append("consistent requires cap_cat == ref_cat")
    if row["cat_check"] == "conflict":
        if row["cap_cat"] in (ref, "unclear"):
            e.append("conflict requires a different, clear cap_cat")
        if row["sub"] is not None:
            e.append("conflict requires sub null (cross-category rule)")
        if row["sec_cat"] != row["cap_cat"]:
            e.append("conflict requires sec_cat == cap_cat")
        if "category_conflict" not in row["flags"]:
            e.append("conflict requires category_conflict flag")
    if row["cat_check"] == "insufficient_text" and (
        row["cap_cat"] != "unclear" or row["sub"]
    ):
        e.append("insufficient_text requires cap_cat unclear and sub null")
    if row["sub"] is not None and subs.get(row["sub"]) != ref:
        e.append(f"sub {row['sub']} not under {ref}")
    if row["sec_cat"] is not None and (
        row["sec_cat"] not in vocab["category"] or row["sec_cat"] in (ref, "unclear")
    ):
        e.append("sec_cat invalid")
    if row["sec_sub"] is not None and (
        row["sec_cat"] is None or subs.get(row["sec_sub"]) != row["sec_cat"]
    ):
        e.append("sec_sub not under sec_cat")
    if not isinstance(row["tags"], list) or len(set(row["tags"])) != len(row["tags"]):
        e.append("tags must be a unique list")
    else:
        for t in row["tags"]:
            if t not in tags:
                e.append(f"unknown tag {t}")
            elif tags[t] not in (None, ref):
                e.append(f"tag {t} out of scope for {ref}")
    if (
        not isinstance(row["topics"], list)
        or len(row["topics"]) > 3
        or any(
            not isinstance(t, str) or not t.strip() or len(t) > 60
            for t in row["topics"]
        )
    ):
        e.append("topics must be up to 3 short strings")
    f = row["formats"]
    if (
        not isinstance(f, list)
        or len(f) > 2
        or len(set(f)) != len(f)
        or any(x not in vocab["editorial_format"] for x in f)
    ):
        e.append("formats invalid (max 2 controlled)")
    if row["purpose"] not in PURPOSES:
        e.append("purpose")
    elif row["purpose"] == "review" and "review" not in (f or []):
        e.append("purpose review requires the review format")
    if (
        row["commercial"] is not None
        and row["commercial"] not in vocab["commercial_intent"]
    ):
        e.append("commercial unknown")
    if row["comm_status"] not in ("assigned", "unresolved"):
        e.append("comm_status")
    elif (row["comm_status"] == "assigned") != (row["commercial"] is not None):
        e.append("comm_status must match commercial presence")
    if row["lang"] not in vocab["language"]:
        e.append("lang unknown")
    if not isinstance(row["lang_detail"], str) or not row["lang_detail"].strip():
        e.append("lang_detail required")
    if row["style"] not in STYLES:
        e.append("style")
    if row["audience"] is not None and (
        not isinstance(row["audience"], str) or not row["audience"].strip()
    ):
        e.append("audience must be text or null")
    if row["conf"] not in CONFIDENCE:
        e.append("conf")
    if not isinstance(row["uncertain"], bool) or (
        row["conf"] != "high" and not row["uncertain"]
    ):
        e.append("uncertain must be true unless conf is high")
    if not isinstance(row["flags"], list) or any(x not in FLAGS for x in row["flags"]):
        e.append("flags")
    caption = inp["caption"]
    ev = row["evidence"]
    if not isinstance(ev, str) or not ev.strip() or len(ev) > 120 or ev not in caption:
        e.append("evidence must be an exact caption substring")
    needs_note = (
        row["uncertain"] is True
        or row["cat_check"] != "consistent"
        or row["sub"] is None
        or row["comm_status"] == "unresolved"
    )
    if needs_note and (not isinstance(row["note"], str) or not row["note"].strip()):
        e.append("note required")
    return e


def review_reasons(row: dict, sel: dict) -> list[str]:
    reasons = []
    if row["uncertain"] or row["conf"] != "high":
        reasons.append("uncertain")
    if row["cat_check"] != "consistent":
        reasons.append(row["cat_check"])
    if row["flags"]:
        reasons.append("flags")
    if row["sub"] is None:
        reasons.append("subcategory_unassigned")
    if row["comm_status"] == "unresolved":
        reasons.append("commercial_unresolved")
    if row["commercial"] in (
        "brand_sponsored",
        "affiliate_marketplace",
        "self_promotion",
    ):
        reasons.append("commercial_non_organic")
    if row["purpose"] == "unclear" or row["lang"] == "unclear":
        reasons.append("unclear_value")
    if row["lang"] == "other_indian_languages_and_dialects":
        reasons.append("other_language")
    if sel["organic_or_sponsored"] == "SPONSORED" and row["commercial"] == "organic":
        reasons.append("conflicts_source_sponsored_field")
    return reasons


def bind_sha(row: dict, inputs: dict[str, dict]) -> dict:
    """Fill an omitted caption hash from the immutable input row (guide addendum 01)."""
    if isinstance(row, dict) and "sha" not in row and row.get("post_id") in inputs:
        row = {"post_id": row["post_id"], "sha": inputs[row["post_id"]]["sha"], **row}
    return row


def guide_hashes() -> dict[str, str]:
    """Copy repository guide addenda into the run (write-once) and hash every guide file."""
    for path in sorted(HERE.glob("caption_finalization_guide_addendum_*.md")):
        name = path.name.replace("caption_finalization_guide_", "")
        write_new(RUN_DIR / "guide" / name, path.read_text(encoding="utf-8"))
    return {p.name: sha256_file(p) for p in sorted((RUN_DIR / "guide").glob("*.md"))}


def load_drafts(batch_id: str) -> list[dict]:
    inputs = {r["post_id"]: r for r in batch_inputs(batch_id)}
    rows = []
    for p in sorted((RUN_DIR / "batches" / batch_id / "draft").rglob("*.jsonl")):
        rows += [bind_sha(r, inputs) for r in read_jsonl(p)]
    return rows


def check_rows(rows: list[dict], inputs: list[dict], vocab: dict) -> dict:
    by_input = {r["post_id"]: r for r in inputs}
    ids = [r.get("post_id") for r in rows]
    errors = {}
    dupes = [i for i, n in Counter(ids).items() if n > 1]
    unknown = [i for i in ids if i not in by_input]
    missing = sorted(set(by_input) - set(ids))
    for r in rows:
        if r.get("post_id") in by_input:
            problems = validate_row(r, by_input[r["post_id"]], vocab)
            if problems:
                errors[r["post_id"]] = problems
    return {
        "rows": len(rows),
        "expected": len(inputs),
        "duplicates": dupes,
        "unknown_ids": unknown,
        "missing": missing,
        "row_errors": errors,
        "ok": not (dupes or unknown or missing or errors),
    }


def cmd_validate(args) -> None:
    """Validate drafts; on success write the immutable review request."""
    with connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        vocab = load_vocabulary(conn)
    selection = load_selection()
    guides = guide_hashes()
    bdir = RUN_DIR / "batches" / args.batch
    inputs = batch_inputs(args.batch)
    drafts = load_drafts(args.batch)
    report = check_rows(drafts, inputs, vocab)
    write_replaceable(
        bdir / "draft_validation.json", json.dumps(report, indent=1) + "\n"
    )
    print(
        json.dumps(
            {
                k: (v if k != "row_errors" else dict(list(v.items())[:30]))
                for k, v in report.items()
            },
            indent=1,
            ensure_ascii=False,
        )[:6000]
    )
    if not report["ok"]:
        sys.exit(1)
    by_input = {r["post_id"]: r for r in inputs}
    order = {r["post_id"]: n for n, r in enumerate(inputs)}
    drafts.sort(key=lambda r: order[r["post_id"]])
    write_new(bdir / "draft_frozen.jsonl", jsonl(drafts))
    flagged, clear = [], []
    for r in drafts:
        reasons = review_reasons(r, selection[r["post_id"]])
        (flagged if reasons else clear).append((r, reasons))
    n_sample = max(1, math.ceil(REVIEW_FRACTION * len(clear))) if clear else 0
    clear.sort(key=lambda x: key("review", args.batch, x[0]["post_id"]))
    sample = clear[:n_sample]
    request = [
        {
            "post_id": r["post_id"],
            "sha": r["sha"],
            "ref_cat": by_input[r["post_id"]]["ref_cat"],
            "caption": by_input[r["post_id"]]["caption"],
            "draft": r,
            "reasons": reasons,
        }
        for r, reasons in flagged
    ]
    request += [
        {
            "post_id": r["post_id"],
            "sha": r["sha"],
            "ref_cat": by_input[r["post_id"]]["ref_cat"],
            "caption": by_input[r["post_id"]]["caption"],
            "draft": r,
            "reasons": ["random_clear_sample"],
        }
        for r, _ in sample
    ]
    meta = {
        "batch_id": args.batch,
        "draft_sha256": sha256_file(bdir / "draft_frozen.jsonl"),
        "flagged": len(flagged),
        "clear": len(clear),
        "clear_sampled": len(sample),
        "sample_rule": f"ceil({REVIEW_FRACTION}*clear) by seeded SHA-256 order",
        "requested": len(request),
        "guide_files": guides,
    }
    write_new(bdir / "review/request.jsonl", jsonl(request))
    write_new(bdir / "review/request_meta.json", json.dumps(meta, indent=1) + "\n")
    print(json.dumps(meta))


def cmd_expand_review(args) -> None:
    """Add a further seeded clear-row sample after systematic errors were found."""
    bdir = RUN_DIR / "batches" / args.batch
    meta = json.loads((bdir / "review/request_meta.json").read_text())
    requested = {r["post_id"] for r in read_jsonl(bdir / "review/request.jsonl")}
    inputs = {r["post_id"]: r for r in batch_inputs(args.batch)}
    selection = load_selection()
    drafts = read_jsonl(bdir / "draft_frozen.jsonl")
    clear = [r for r in drafts if not review_reasons(r, selection[r["post_id"]])]
    clear.sort(key=lambda r: key("review", args.batch, r["post_id"]))
    full = getattr(args, "full", False)
    target = len(clear) if full else math.ceil(EXPANDED_REVIEW_FRACTION * len(clear))
    extra = [r for r in clear[:target] if r["post_id"] not in requested]
    rows = [
        {
            "post_id": r["post_id"],
            "sha": r["sha"],
            "ref_cat": inputs[r["post_id"]]["ref_cat"],
            "caption": inputs[r["post_id"]]["caption"],
            "draft": r,
            "reasons": ["expanded_clear_sample"],
        }
        for r in extra
    ]
    write_new(bdir / "review/request_expanded.jsonl", jsonl(rows))
    meta["expanded_clear_sampled"] = len(rows)
    meta["expanded_rule"] = (
        "all remaining clear rows after systematic drift"
        if full
        else f"ceil({EXPANDED_REVIEW_FRACTION}*clear) by the same seeded order"
    )
    write_new(
        bdir / "review/request_expanded_meta.json", json.dumps(meta, indent=1) + "\n"
    )
    print(json.dumps(meta))


def cmd_finalize(args) -> None:
    """Apply resolved review corrections and write the validated final batch."""
    with connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        vocab = load_vocabulary(conn)
    bdir = RUN_DIR / "batches" / args.batch
    inputs = batch_inputs(args.batch)
    by_input = {r["post_id"]: r for r in inputs}
    drafts = {r["post_id"]: r for r in read_jsonl(bdir / "draft_frozen.jsonl")}
    requests = read_jsonl(bdir / "review/request.jsonl")
    if (bdir / "review/request_expanded.jsonl").exists():
        requests += read_jsonl(bdir / "review/request_expanded.jsonl")
    req = {r["post_id"]: r for r in requests}
    reviews = []
    for p in sorted((bdir / "review/output").rglob("*.jsonl")):
        reviews += read_jsonl(p)
    for r in reviews:
        if isinstance(r.get("corrected"), dict):
            r["corrected"] = bind_sha(r["corrected"], by_input)
        if "sha" not in r and r.get("post_id") in by_input:
            r["sha"] = by_input[r["post_id"]]["sha"]
    rev = {}
    problems = []
    for r in reviews:
        pid = r.get("post_id")
        if pid not in req or pid in rev:
            problems.append(f"unexpected or duplicate review {pid}")
            continue
        if r.get("sha") != req[pid]["sha"] or r.get("decision") not in (
            "agree",
            "correct",
        ):
            problems.append(f"bad review header {pid}")
        if not str(r.get("note", "")).strip():
            problems.append(f"review note missing {pid}")
        if r.get("decision") == "correct":
            fixed = r.get("corrected")
            if not isinstance(fixed, dict):
                problems.append(f"correction missing {pid}")
            else:
                errs = validate_row(fixed, by_input[pid], vocab)
                if errs:
                    problems.append(f"invalid correction {pid}: {errs}")
        rev[pid] = r
    missing = sorted(set(req) - set(rev))
    if missing:
        problems.append(f"{len(missing)} requested reviews missing")
    if problems:
        write_replaceable(
            bdir / "review/finalize_problems.json",
            json.dumps(problems, indent=1) + "\n",
        )
        print("\n".join(problems[:40]))
        sys.exit(1)
    sample_ids = [
        p
        for p, r in req.items()
        if set(r["reasons"]) & {"random_clear_sample", "expanded_clear_sample"}
    ]
    sample_corrections = [p for p in sample_ids if rev[p]["decision"] == "correct"]
    rate = len(sample_corrections) / len(sample_ids) if sample_ids else 0.0
    expanded = (bdir / "review/request_expanded.jsonl").exists()
    if getattr(args, "dry_run", False):
        print(
            json.dumps(
                {
                    "reviews": len(rev),
                    "requested": len(req),
                    "problems": 0,
                    "corrections": sum(
                        r["decision"] == "correct" for r in rev.values()
                    ),
                    "clear_sample": len(sample_ids),
                    "clear_sample_corrected": len(sample_corrections),
                    "needs_expanded_review": rate > SYSTEMATIC_ERROR_RATE
                    and not expanded,
                }
            )
        )
        return
    if rate > SYSTEMATIC_ERROR_RATE and not expanded:
        print(
            f"Clear-sample correction rate {rate:.0%} exceeds threshold; run expand-review."
        )
        sys.exit(2)
    final = []
    for inp in inputs:
        pid = inp["post_id"]
        row = dict(drafts[pid])
        review = None
        if pid in rev:
            r = rev[pid]
            review = {
                "selected": True,
                "reasons": req[pid]["reasons"],
                "decision": r["decision"],
                "note": r["note"],
            }
            if r["decision"] == "correct":
                review["draft_before_correction"] = row
                row = dict(r["corrected"])
        errs = validate_row(row, inp, vocab)
        if errs:
            raise RuntimeError(f"{pid}: {errs}")
        final.append({"annotation": row, "review": review or {"selected": False}})
    summary = {
        "batch_id": args.batch,
        "rows": len(final),
        "reviewed": len(rev),
        "corrected": sum(1 for r in rev.values() if r["decision"] == "correct"),
        "clear_sample": len(sample_ids),
        "clear_sample_corrected": len(sample_corrections),
        "clear_sample_correction_rate": round(rate, 4),
        "expanded_review": expanded,
        "draft_sha256": sha256_file(bdir / "draft_frozen.jsonl"),
        "review_outputs_sha256": sha256_text(
            canonical(sorted(reviews, key=lambda r: r["post_id"]))
        ),
        "correction_resolution": "reviewer corrections accepted after schema/taxonomy validation",
        "finalized_at": now(),
    }
    write_new(bdir / "final.jsonl", jsonl(final))
    summary["final_sha256"] = sha256_file(bdir / "final.jsonl")
    write_new(bdir / "final_summary.json", json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary))


# ---------------------------------------------------------------- database commit


def final_paths(bdir: Path) -> tuple[Path, Path]:
    """Select an audited revision without replacing the immutable original final."""
    pointer = bdir / "active_final_revision.json"
    if not pointer.exists():
        return bdir / "final.jsonl", bdir / "final_summary.json"
    revision = json.loads(pointer.read_text())
    if sha256_file(bdir / "final.jsonl") != revision["original_final_sha256"]:
        raise RuntimeError("Original finalized batch changed")
    paths = []
    for key in ("final", "summary"):
        path = (bdir / revision[key]["path"]).resolve()
        if not path.is_relative_to((bdir / "final_revisions").resolve()):
            raise RuntimeError("Final revision path escapes its batch")
        if sha256_file(path) != revision[key]["sha256"]:
            raise RuntimeError("Final revision hash differs")
        paths.append(path)
    return paths[0], paths[1]


@lru_cache(maxsize=32)
def batch_authorship(batch_id: str) -> dict:
    """An immutable roster distinguishes preserved drafts from resumed authors."""
    path = RUN_DIR / "batches" / batch_id / "authorship.json"
    if not path.exists():
        raise RuntimeError(f"Missing per-post authorship for {batch_id}")
    return json.loads(path.read_text())["records"]


def authorship_record(batch_id: str, post_id: str) -> dict:
    roster = batch_authorship(batch_id)
    if post_id not in roster:
        raise RuntimeError("Post missing from authorship roster")
    return roster[post_id]


def db_values(
    entry: dict, sel: dict, caption: str, prior: dict, batch_id: str, manifest: dict
) -> dict:
    a, review = entry["annotation"], entry["review"]
    guide_files = manifest["guide_files"]
    intent = PURPOSES[a["purpose"]]
    ai = {
        "source": RUN_SOURCE,
        "human_verified": False,
        "ai_reviewed": review["selected"],
    }
    conflicts = []
    if a["cat_check"] == "conflict":
        conflicts.append("caption_category_conflicts_with_preserved_reference")
    if prior["language_id"] and prior["language_id"] != a["lang"]:
        conflicts.append("language_differs_from_workbook_mapping")
    if sel["organic_or_sponsored"] == "SPONSORED" and a["commercial"] == "organic":
        conflicts.append("organic_judgement_vs_source_sponsored_field")
    if sel["organic_or_sponsored"] == "ORGANIC" and a["commercial"] in (
        "brand_sponsored",
        "affiliate_marketplace",
    ):
        conflicts.append("sponsored_judgement_vs_source_organic_field")
    unassigned = {}
    if a["sub"] is None:
        unassigned["subcategory"] = a["note"] or a["cat_check"]
    if a["comm_status"] == "unresolved":
        unassigned["commercial_intent"] = "unresolved: " + a["note"]
    if intent is None:
        unassigned["intent"] = (
            "purpose promote: belongs to commercial intent (workbook rule)"
        )
    if a["audience"] is None:
        unassigned["intended_audience"] = "not indicated by the caption text"
    meta = {
        "category": {
            "source": "PRESERVED_REFERENCE",
            "human_verified": False,
            "prior_source": prior["field_metadata"].get("category", {}).get("source"),
            "caption_check": a["cat_check"],
            "caption_supported_category": a["cap_cat"],
        },
        "subcategory": ai,
        "secondary_category": ai,
        "subject_tags": ai,
        "topics": ai,
        "editorial_formats": ai,
        "purpose": ai,
        "intent": {**ai, "derived_from": "purpose via workbook intent rule"},
        "commercial_intent": {**ai, "status": a["comm_status"]},
        "language_group": ai,
        "language_detail": ai,
        "style": ai,
        "intended_audience": ai,
        "hashtags": {"source": "DETERMINISTIC_RULE", "human_verified": False},
        "script": {"source": "UNICODE_RULE", "human_verified": False},
        "completion": {
            "state": "ai_finalized",
            "run_id": RUN_ID,
            "batch_id": batch_id,
            "annotator": authorship_record(batch_id, a["post_id"]),
            "independent_ai_review": review,
            "batch_review_rule": "all uncertain/conflicting/unusual rows + seeded >=5% clear sample",
            "human_verified": False,
            "guide_files": guide_files,
            "vocabulary_sha256": manifest["vocabulary_sha256"],
        },
        "confidence": a["conf"],
        "uncertain": a["uncertain"],
        "flags": a["flags"],
        "evidence": a["evidence"],
        "annotator_note": a["note"],
        "conflicts": conflicts,
        "unassigned_reasons": unassigned,
        "population": sel["data_provenance"],
        "previous_annotation": {
            "id": prior["id"],
            "run_id": prior["run_id"],
            "status": prior["status"],
        },
    }
    return {
        "post_id": sel["post_id"],
        "run_id": RUN_ID,
        "taxonomy_id": TAXONOMY,
        "caption_sha256": sel["caption_sha256"],
        "category_id": prior["category_id"],
        "subcategory_id": a["sub"],
        "secondary_category_id": a["sec_cat"],
        "secondary_subcategory_id": a["sec_sub"],
        "subject_tag_ids": a["tags"],
        "editorial_format_ids": a["formats"],
        "topics": a["topics"],
        "hashtags": extract_hashtags(caption),
        "intent_id": intent,
        "commercial_intent_id": a["commercial"],
        "language_id": a["lang"],
        "language_detail": a["lang_detail"],
        "script": script_of(caption),
        "original_style": a["style"],
        "original_purpose": a["purpose"],
        "intended_audience": a["audience"],
        "status": "model_prediction",
        "field_metadata": meta,
        "original_labels": prior["original_labels"],
        "mapping_metadata": prior["mapping_metadata"],
    }


JSON_COLUMNS = {
    "subject_tag_ids",
    "editorial_format_ids",
    "topics",
    "hashtags",
    "field_metadata",
    "original_labels",
    "mapping_metadata",
}


def ensure_run(conn, manifest: dict) -> None:
    from psycopg.types.json import Jsonb

    config = {
        "purpose": "Finalize 81 PUBLIC_OBSERVABLE + 9,919 SYNTHETIC Instagram captions",
        "method": "direct semantic AI annotation with independent AI review; no paid API",
        "annotator": ANNOTATOR,
        "human_verified": False,
        "seed": SEED,
        "selection_sha256": manifest["selection_sha256"],
        "guide_sha256": manifest["guide_sha256"],
        "vocabulary_sha256": manifest["vocabulary_sha256"],
        "taxonomy_json_sha256": manifest["taxonomy_json_sha256"],
        "status_semantics": "status model_prediction + field_metadata.completion.state ai_finalized",
        "run_folder": str(RUN_DIR),
    }
    existing = conn.execute(
        "SELECT taxonomy_id, source, config FROM annotation.content_annotation_runs WHERE id=%s",
        (RUN_ID,),
    ).fetchone()
    if existing:
        if (
            existing[0] != TAXONOMY
            or existing[1] != RUN_SOURCE
            or existing[2] != config
        ):
            raise RuntimeError("Existing run record differs")
        return
    conn.execute(
        "INSERT INTO annotation.content_annotation_runs (id, taxonomy_id, source, config) "
        "VALUES (%s, %s, %s, %s)",
        (RUN_ID, TAXONOMY, RUN_SOURCE, Jsonb(config)),
    )


def require_free_space(purpose: str) -> None:
    import shutil

    free = shutil.disk_usage(HOLDER).free
    if free < MIN_FREE_BYTES:
        raise SystemExit(
            f"Refusing {purpose}: only {free / 2**20:.0f} MiB free on the host disk "
            f"(need {MIN_FREE_BYTES / 2**30:.0f} GiB). Free space first; nothing was written."
        )


def cmd_check_draft(args) -> None:
    """Self-check for one annotator's part: validates draft/part_XX against input/part_XX."""
    with connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        vocab = load_vocabulary(conn)
    bdir = RUN_DIR / "batches" / args.batch
    inputs = read_jsonl(bdir / f"input/part_{args.part}.jsonl")
    by_input = {r["post_id"]: r for r in inputs}
    rows = []
    for path in sorted((bdir / f"draft/part_{args.part}").glob("*.jsonl")):
        rows += [bind_sha(r, by_input) for r in read_jsonl(path)]
    report = check_rows(rows, inputs, vocab)
    report["missing"] = len(report["missing"])
    print(json.dumps(report, indent=1, ensure_ascii=False)[:8000])


def cmd_commit(args) -> None:
    from psycopg.types.json import Jsonb

    require_free_space("database commit")

    bdir = RUN_DIR / "batches" / args.batch
    final_path, summary_path = final_paths(bdir)
    summary = json.loads(summary_path.read_text())
    if sha256_file(final_path) != summary["final_sha256"]:
        raise RuntimeError("final.jsonl changed after finalization")
    manifest = json.loads((RUN_DIR / "selection/selection_manifest.json").read_text())
    selection = load_selection()
    request_meta = json.loads((bdir / "review/request_meta.json").read_text())
    manifest = {**manifest, "guide_files": request_meta["guide_files"]}
    if summary.get("guide_files"):
        manifest["guide_files"] = summary["guide_files"]
    final = read_jsonl(final_path)
    ids = [e["annotation"]["post_id"] for e in final]
    if sorted(ids) != sorted(
        p for p, s in selection.items() if s["batch_id"] == args.batch
    ):
        raise RuntimeError("final batch IDs differ from the saved selection")
    with connect(admin=True) as conn, conn.transaction():
        vocab = load_vocabulary(conn)
        inputs = {r["post_id"]: r for r in batch_inputs(args.batch)}
        for e in final:
            errs = validate_row(
                e["annotation"], inputs[e["annotation"]["post_id"]], vocab
            )
            if errs:
                raise RuntimeError(errs)
        ensure_run(conn, manifest)
        cur = conn.execute(
            """SELECT a.post_id::text, a.id, a.run_id, a.status, a.is_current, a.category_id,
                   a.language_id, a.field_metadata, a.original_labels, a.mapping_metadata,
                   p.caption FROM annotation.content_post_annotations a
                   JOIN public.creator_content_items p ON p.id = a.post_id
                   WHERE a.post_id = ANY(%s::uuid[]) ORDER BY a.id FOR UPDATE OF a""",
            (ids,),
        )
        names = [d.name for d in cur.description]
        rows = defaultdict(list)
        for r in cur.fetchall():
            rows[r[0]].append(dict(zip(names, r)))
        inserts, retire, skipped = [], [], 0
        for e in final:
            pid = e["annotation"]["post_id"]
            sel = selection[pid]
            versions = rows[pid]
            prior = next(v for v in versions if v["id"] == sel["prior_annotation_id"])
            caption = versions[0]["caption"]
            if sha256_text(caption) != sel["caption_sha256"]:
                raise RuntimeError(f"caption changed for {pid}")
            values = db_values(e, sel, caption, prior, args.batch, manifest)
            mine = [v for v in versions if v["run_id"] == RUN_ID]
            if mine:
                if (
                    not mine[0]["is_current"]
                    or mine[0]["field_metadata"] != values["field_metadata"]
                ):
                    raise RuntimeError(
                        f"{pid} already committed with different content"
                    )
                skipped += 1
                continue
            if not prior["is_current"] or prior["status"] != "imported_partial":
                raise RuntimeError(f"{pid}: current annotation changed since selection")
            inserts.append(values)
            retire.append(prior["id"])
        if retire:
            n = conn.execute(
                "UPDATE annotation.content_post_annotations SET is_current=false "
                "WHERE id = ANY(%s) AND is_current",
                (retire,),
            ).rowcount
            if n != len(retire):
                raise RuntimeError("retire count mismatch")
            cols = list(inserts[0])
            sql = (
                f"INSERT INTO annotation.content_post_annotations ({', '.join(cols)}, is_current) "
                f"VALUES ({', '.join(['%s'] * len(cols))}, true)"
            )
            with conn.cursor() as c:
                c.executemany(
                    sql,
                    [
                        [Jsonb(v[k]) if k in JSON_COLUMNS else v[k] for k in cols]
                        for v in inserts
                    ],
                )
        check = conn.execute(
            """SELECT count(*) FROM annotation.current_post_annotations
                WHERE post_id = ANY(%s::uuid[]) AND run_id = %s""",
            (ids, RUN_ID),
        ).fetchone()[0]
        if check != len(ids):
            raise RuntimeError(f"current rows {check} != {len(ids)}")
    record = {
        "batch_id": args.batch,
        "inserted": len(inserts),
        "already_committed": skipped,
        "current_for_run": check,
        "final_sha256": summary["final_sha256"],
        "status": "model_prediction",
        "completion_state": "ai_finalized",
    }
    path = bdir / "commit.json"
    if not path.exists():
        record["committed_at"] = now()
        write_new(path, json.dumps(record, indent=1) + "\n")
    print(json.dumps(record))


# ---------------------------------------------------------------- status and reports


PROGRESS_SQL = """SELECT d.data_provenance, count(*) FROM annotation.current_post_annotations a
    JOIN annotation.dataset_membership d ON d.post_id = a.post_id
    WHERE a.run_id = %s AND a.status = 'model_prediction'
      AND a.field_metadata->'completion'->>'state' = 'ai_finalized' GROUP BY 1"""


def cmd_status(args) -> None:
    with connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        done = dict(conn.execute(PROGRESS_SQL, (RUN_ID,)).fetchall())
    batches = {}
    for b in sorted((RUN_DIR / "batches").iterdir()):
        stage = "input"
        for name, marker in [
            ("draft_validated", "draft_frozen.jsonl"),
            ("finalized", "final.jsonl"),
            ("committed", "commit.json"),
        ]:
            if (b / marker).exists():
                stage = name
        batches[b.name] = stage
    total = sum(done.values())
    state = {
        "updated_at": now(),
        "finalized_in_database": done,
        "total_finalized": total,
        "target": EXPECTED,
        "batches": batches,
    }
    write_replaceable(
        RUN_DIR / "progress/progress.json", json.dumps(state, indent=1) + "\n"
    )
    print(json.dumps(state, indent=1))


def cmd_verify(args) -> None:
    """Completion checks against the saved baseline and selection."""
    manifest = json.loads((RUN_DIR / "selection/selection_manifest.json").read_text())
    selection = load_selection()
    ids = list(selection)
    with connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        after = snapshot(conn)
        done = dict(conn.execute(PROGRESS_SQL, (RUN_ID,)).fetchall())
        current = dict(
            conn.execute(
                "SELECT post_id::text, run_id FROM annotation.current_post_annotations "
                "WHERE post_id = ANY(%s::uuid[])",
                (ids,),
            ).fetchall()
        )
        prior_kept = conn.execute(
            "SELECT count(*) FROM annotation.content_post_annotations WHERE id = ANY(%s) "
            "AND NOT is_current AND status='imported_partial'",
            ([s["prior_annotation_id"] for s in selection.values()],),
        ).fetchone()[0]
        outside = conn.execute(
            "SELECT count(*) FROM annotation.content_post_annotations WHERE run_id=%s "
            "AND NOT (post_id = ANY(%s::uuid[]))",
            (RUN_ID, ids),
        ).fetchone()[0]
        per_post = conn.execute(
            "SELECT count(*) FROM (SELECT post_id FROM annotation.content_post_annotations "
            "WHERE run_id=%s GROUP BY post_id HAVING count(*)>1) x",
            (RUN_ID,),
        ).fetchone()[0]
    base = manifest["baseline"]["integrity"]
    unchanged = {k: base[k] == after["integrity"][k] for k in base}
    result = {
        "verified_at": now(),
        "finalized_by_population": done,
        "expected": EXPECTED,
        "counts_exact": done == EXPECTED,
        "all_selected_current_in_run": all(current.get(i) == RUN_ID for i in ids),
        "previous_versions_retained_not_current": prior_kept,
        "selected": len(ids),
        "rows_outside_selection": outside,
        "posts_with_duplicate_run_rows": per_post,
        "integrity_unchanged": unchanged,
        "posts_after": after["posts"],
        "instagram_current_after": after["instagram_current"],
        "annotation_rows_after": after["annotation_rows_by_status"],
    }
    result["passed"] = (
        result["counts_exact"]
        and result["all_selected_current_in_run"]
        and prior_kept == len(ids)
        and outside == 0
        and per_post == 0
        and all(unchanged.values())
    )
    write_replaceable(
        RUN_DIR / "reports/verification.json", json.dumps(result, indent=1) + "\n"
    )
    print(json.dumps(result, indent=1))
    if not result["passed"]:
        sys.exit(1)


def cmd_export(args) -> None:
    selection = load_selection()
    entries = {}
    for b in sorted((RUN_DIR / "batches").iterdir()):
        if (b / "commit.json").exists():
            for e in read_jsonl(final_paths(b)[0]):
                entries[e["annotation"]["post_id"]] = (b.name, e)
    with connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        cur = conn.execute(
            """SELECT a.post_id::text, a.id, a.category_id, a.subcategory_id,
            a.secondary_category_id, a.secondary_subcategory_id, a.subject_tag_ids,
            a.editorial_format_ids, a.topics, a.hashtags, a.intent_id, a.commercial_intent_id,
            a.language_id, a.language_detail, a.script, a.original_style, a.original_purpose,
            a.intended_audience, a.status, a.field_metadata, a.caption_sha256, p.caption,
            d.partition, d.data_provenance
            FROM annotation.current_post_annotations a
            JOIN public.creator_content_items p ON p.id = a.post_id
            JOIN annotation.dataset_membership d ON d.post_id = a.post_id
            WHERE a.run_id = %s ORDER BY d.data_provenance, a.post_id""",
            (RUN_ID,),
        )
        names = [d.name for d in cur.description]
        rows = [dict(zip(names, r)) for r in cur.fetchall()]
    out = RUN_DIR / "exports"
    flat = []
    for r in rows:
        fm = r["field_metadata"]
        review = fm["completion"]["independent_ai_review"]
        flat.append(
            {
                "post_id": r["post_id"],
                "annotation_id": r["id"],
                "batch_id": fm["completion"]["batch_id"],
                "data_provenance": r["data_provenance"],
                "partition": r["partition"],
                "caption_sha256": r["caption_sha256"],
                "caption": r["caption"],
                "category_id": r["category_id"],
                "caption_category_check": fm["category"]["caption_check"],
                "caption_supported_category": fm["category"][
                    "caption_supported_category"
                ],
                "subcategory_id": r["subcategory_id"],
                "secondary_category_id": r["secondary_category_id"],
                "secondary_subcategory_id": r["secondary_subcategory_id"],
                "subject_tag_ids": r["subject_tag_ids"],
                "editorial_format_ids": r["editorial_format_ids"],
                "topics": r["topics"],
                "hashtags": r["hashtags"],
                "intent_id": r["intent_id"],
                "original_purpose": r["original_purpose"],
                "commercial_intent_id": r["commercial_intent_id"],
                "commercial_status": fm["commercial_intent"]["status"],
                "language_id": r["language_id"],
                "language_detail": r["language_detail"],
                "script": r["script"],
                "original_style": r["original_style"],
                "intended_audience": r["intended_audience"],
                "confidence": fm["confidence"],
                "uncertain": fm["uncertain"],
                "flags": fm["flags"],
                "conflicts": fm["conflicts"],
                "unassigned_reasons": fm["unassigned_reasons"],
                "evidence": fm["evidence"],
                "annotator_note": fm["annotator_note"],
                "ai_reviewed": review["selected"],
                "review_decision": review.get("decision"),
                "review_reasons": review.get("reasons"),
                "review_note": review.get("note"),
                "status": r["status"],
                "completion_state": fm["completion"]["state"],
                "human_verified": False,
            }
        )
    write_replaceable(out / "finalized_posts.jsonl", jsonl(flat))
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=list(flat[0]))
    writer.writeheader()
    for r in flat:
        cells = {}
        for k, v in r.items():
            v = json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
            if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
                v = "'" + v
            cells[k] = v
        writer.writerow(cells)
    write_replaceable(out / "finalized_posts.csv", buf.getvalue())
    agg = {}
    for prov in ["PUBLIC_OBSERVABLE", "SYNTHETIC", "ALL"]:
        part = [r for r in flat if prov == "ALL" or r["data_provenance"] == prov]
        c = defaultdict(Counter)
        for r in part:
            for f in [
                "category_id",
                "caption_category_check",
                "subcategory_id",
                "secondary_category_id",
                "intent_id",
                "original_purpose",
                "commercial_intent_id",
                "commercial_status",
                "language_id",
                "script",
                "original_style",
                "confidence",
                "ai_reviewed",
                "review_decision",
                "partition",
            ]:
                c[f][str(r[f])] += 1
            for f in ["subject_tag_ids", "editorial_format_ids", "flags", "conflicts"]:
                c[f].update(r[f])
                c[f + "_count_per_post"][str(len(r[f]))] += 1
            c["hashtags_per_post"][
                str(min(len(r["hashtags"]), 10))
                + ("+" if len(r["hashtags"]) >= 10 else "")
            ] += 1
            # unassigned_reasons maps field -> reason; count fields, not reason strings
            c["unassigned_fields"].update(list(r["unassigned_reasons"] or []))
        agg[prov] = {
            "posts": len(part),
            **{k: dict(v.most_common()) for k, v in c.items()},
        }
    write_replaceable(
        out / "aggregate_feature_counts.json",
        json.dumps(agg, indent=1, ensure_ascii=False) + "\n",
    )
    review_rows = [
        {
            k: r[k]
            for k in [
                "post_id",
                "batch_id",
                "data_provenance",
                "review_reasons",
                "review_decision",
                "review_note",
            ]
        }
        for r in flat
        if r["ai_reviewed"]
    ]
    write_replaceable(out / "ai_review_decisions.jsonl", jsonl(review_rows))
    summaries = [
        json.loads(final_paths(b)[1].read_text())
        for b in sorted((RUN_DIR / "batches").iterdir())
        if (b / "final_summary.json").exists()
    ]
    review_report = {
        "note": "Independent AI review by a different assistant; not human verification.",
        "batches": summaries,
        "totals": {
            k: sum(s[k] for s in summaries)
            for k in [
                "rows",
                "reviewed",
                "corrected",
                "clear_sample",
                "clear_sample_corrected",
            ]
        },
    }
    write_replaceable(
        out / "review_report.json", json.dumps(review_report, indent=1) + "\n"
    )
    unresolved = [
        {
            k: r[k]
            for k in [
                "post_id",
                "data_provenance",
                "category_id",
                "caption_supported_category",
                "conflicts",
                "unassigned_reasons",
                "annotator_note",
                "review_note",
            ]
        }
        for r in flat
        if r["conflicts"]
        or r["unassigned_reasons"].get("commercial_intent")
        or r["caption_category_check"] != "consistent"
    ]
    write_replaceable(out / "adjudication_queue.jsonl", jsonl(unresolved))
    missing = set(selection) - {r["post_id"] for r in flat}
    print(
        json.dumps(
            {
                "exported": len(flat),
                "missing_from_selection": len(missing),
                "adjudication_queue": len(unresolved),
                "review_totals": review_report["totals"],
            }
        )
    )


def cmd_backup(args) -> None:
    require_free_space("backup")
    secret = env_values(HOLDER / ".env.training")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = (
        HOLDER
        / "backups"
        / f"brandbridge_annotation_training_{stamp}_after_{RUN_ID}.dump"
    )
    inside = f"/tmp/{target.name}"
    env = ["-e", f"PGPASSWORD={secret['POSTGRES_PASSWORD']}"]
    subprocess.run(
        [
            "docker",
            "exec",
            *env,
            CONTAINER,
            "pg_dump",
            "-h",
            "127.0.0.1",
            "-U",
            "postgres",
            "-d",
            DATABASE,
            "-Fc",
            "-f",
            inside,
        ],
        check=True,
    )
    subprocess.run(["docker", "cp", f"{CONTAINER}:{inside}", str(target)], check=True)
    subprocess.run(["docker", "exec", CONTAINER, "rm", "-f", inside], check=True)
    listing = subprocess.run(
        ["docker", "exec", "-i", CONTAINER, "pg_restore", "-l"],
        input=target.read_bytes(),
        capture_output=True,
        check=True,
    ).stdout.decode()
    toc = [line for line in listing.splitlines() if " TABLE DATA " in line]
    record = {
        "file": target.name,
        "sha256": sha256_file(target),
        "bytes": target.stat().st_size,
        "created_at": now(),
        "format": "pg_dump custom (-Fc)",
        "pg_restore_list_ok": True,
        "table_data_entries": len(toc),
        "contains_annotation_rows": any("content_post_annotations" in x for x in toc),
    }
    write_replaceable(
        RUN_DIR / "reports/backup.json", json.dumps(record, indent=1) + "\n"
    )
    print(json.dumps(record))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ["select", "status", "verify", "export", "backup"]:
        sub.add_parser(name)
    for name in ["validate", "finalize", "commit", "check-review"]:
        sub.add_parser(name).add_argument("--batch", required=True)
    expanded = sub.add_parser("expand-review")
    expanded.add_argument("--batch", required=True)
    expanded.add_argument("--full", action="store_true")
    check = sub.add_parser("check-draft")
    check.add_argument("--batch", required=True)
    check.add_argument("--part", required=True)
    args = parser.parse_args()
    if args.cmd == "check-review":
        args.dry_run = True
    {
        "select": cmd_select,
        "status": cmd_status,
        "verify": cmd_verify,
        "export": cmd_export,
        "backup": cmd_backup,
        "validate": cmd_validate,
        "expand-review": cmd_expand_review,
        "finalize": cmd_finalize,
        "commit": cmd_commit,
        "check-review": cmd_finalize,
        "check-draft": cmd_check_draft,
    }[args.cmd](args)


if __name__ == "__main__":
    main()
