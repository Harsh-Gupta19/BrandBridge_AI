"""Prompt 0: bounded, read-only source audit; no encoders, training or captions.

The five-head eligibility export is provisional until gate preprocessing is implemented.
Every source value is preserved; this does not change the annotation database.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import re
import subprocess
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
HEADS = ("category", "subcategory", "subject_tags", "editorial_format", "intent")
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def truth(value: Any) -> bool:
    return str(value).strip().lower() in {"yes", "true", "1"}


def supplied(value: Any) -> bool:
    """Nonempty prior topic annotation, not merely a mapping placeholder."""
    if isinstance(value, str):
        return value.strip().lower() not in {"", "null", "none", "[]"}
    return isinstance(value, (list, dict)) and bool(value)


def eligibility(row: dict[str, Any], ai_run: str) -> dict[str, Any]:
    meta = row["field_metadata"] or {}
    mapping = row["mapping_metadata"] or {}
    ai = meta.get("completion", {}).get("state") == "ai_finalized"
    if ai and row["run_id"] != ai_run:
        raise ValueError("Unrecognized AI-finalized run; explicit binding required")
    workbook = truth(mapping.get("finalized"))
    finalized = workbook or ai
    category = bool(row["category_id"])
    # A nonempty historical topics annotation establishes has_topics. An explicit
    # completed semantic tag assessment establishes completeness even when empty.
    tag_meta = meta.get("subject_tags", {})
    direct_tags = (
        ai
        and tag_meta.get("source") == "AI_DIRECT_SEMANTIC"
        and isinstance(row["subject_tag_ids"], list)
    )
    has_topics = supplied(row["prior_topics"])
    # Owner clarified that empty fields in all effective-finalized rows were
    # assessed and none apply, including the imported baseline's empty topics.
    tags_known = category and (finalized or has_topics or direct_tags)
    formats = row["editorial_format_ids"]
    format_known = category and (finalized or bool(formats))
    parent_trainable = category and row["category_id"] != "unclear"
    out = {
        "workbook_finalized": workbook,
        "ai_finalized": ai,
        "effective_finalized": finalized,
        "has_topics_evidence": has_topics,
        "direct_tag_assessment": direct_tags,
        "category_known": category,
        "subcategory_known": parent_trainable and bool(row["subcategory_id"]),
        "subject_tags_known": tags_known,
        "editorial_format_known": format_known,
        "intent_known": bool(row["intent_id"]),
        "subcategory_assessed": finalized or bool(row["subcategory_id"]),
        "intent_assessed": finalized or bool(row["intent_id"]),
        "category_trainable_before_gate": parent_trainable,
        "gate_status": "not_executed_prompt_0",
        "tag_completeness_reason": (
            "owner_confirmed_finalized_assessment"
            if finalized
            else "nonempty_historical_topic_annotation"
            if has_topics
            else "unknown"
        ),
    }
    out["all_five_known"] = all(out[h + "_known"] for h in HEADS)
    return out


def workbook_sheets(root: Path) -> dict[str, str]:
    workbook = ET.parse(root / "xl/workbook.xml").getroot()
    rels = ET.parse(root / "xl/_rels/workbook.xml.rels").getroot()
    targets = {r.attrib["Id"]: r.attrib["Target"] for r in rels}
    result = {}
    for sheet in workbook.find(NS + "sheets"):
        rid = sheet.attrib[
            "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        ]
        target = targets[rid]
        path = (
            Path(target.lstrip("/")) if target.startswith("/") else Path("xl") / target
        )
        full = (root / path).resolve()
        if not full.is_relative_to(root.resolve()):
            raise ValueError("Workbook relationship leaves declared source root")
        result[sheet.attrib["name"]] = str(full.relative_to(root.resolve()))
    return result


def xml_rows(path: Path) -> list[list[str]]:
    """Small definition sheets only; never execute formulas or read post sheets."""
    result = []
    for row in ET.parse(path).getroot().iter(NS + "row"):
        values = {}
        for cell in row:
            if cell.attrib.get("t") == "s":
                raise ValueError("Shared-string workbook requires a verified decoder")
            col = 0
            for ch in re.sub(r"[0-9]", "", cell.attrib["r"]):
                col = col * 26 + ord(ch) - 64
            values[col - 1] = "".join(
                x.text or "" for x in cell.iter() if x.tag in {NS + "t", NS + "v"}
            )
        if values:
            result.append([values.get(i, "") for i in range(max(values) + 1)])
    return result


def appendices_map(terms: list[dict], appendix: str) -> tuple[dict, list[str]]:
    """Bind the requested integer ordering by exact names/IDs, never slug guessing."""
    look = {(t["kind"], t["name"]): t for t in terms}
    by_id = {(t["kind"], t["id"]): t for t in terms}
    cat_names = {t["id"]: t["name"] for t in terms if t["kind"] == "category"}
    result, errors = {}, []
    patterns = {
        "category": r"### 3\.1.*?```\n(.*?)```",
        "subcategory": r"### 3\.2.*?```\n(.*?)```",
        "subject_tag": r"### 3\.3.*?```\n(.*?)```",
        "editorial_format": r"### 3\.4.*?```\n(.*?)```",
        "intent": r"### 3\.5.*?```\n(.*?)```",
    }
    for kind, pattern in patterns.items():
        match = re.search(pattern, appendix, re.DOTALL)
        if not match:
            raise ValueError(f"Missing appendix label list: {kind}")
        rows = []
        for line in match[1].strip().splitlines():
            idx, value = line.strip().split(maxsplit=1)
            if kind == "subject_tag":
                term = by_id.get((kind, value.split()[0]))
            elif kind == "subcategory":
                parent, name = value.split(" > ", 1)
                candidates = [
                    t
                    for t in terms
                    if t["kind"] == kind
                    and t["name"] == name
                    and cat_names.get(t["parent_id"]) == parent
                ]
                term = candidates[0] if len(candidates) == 1 else None
            else:
                term = look.get((kind, value))
            if not term:
                errors.append(f"{kind} index {idx}: {value}")
            rows.append(
                {
                    "index": int(idx),
                    "requested": value,
                    "id": term["id"] if term else None,
                }
            )
        result[kind] = rows
    return result, errors


def main() -> None:
    import psycopg
    import yaml
    from psycopg.rows import dict_row

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", type=Path, default=HERE / "configs/prompt_0.yaml")
    args = ap.parse_args()
    config = yaml.safe_load(args.config.read_text())
    paths = {
        k: Path(os.environ[v]).expanduser().resolve()
        for k, v in config["roots"].items()
    }
    holder, taxonomy_root, output_root = (
        paths["holder_env"],
        paths["taxonomy_env"],
        paths["output_env"],
    )
    if output_root == holder or output_root.is_relative_to(holder):
        raise ValueError("Audit outputs must be separate from source holder")
    src = config["source"]
    manifest = json.loads((holder / src["manifest_file"]).read_text())
    checks = {}
    for rel in [src["taxonomy_file"], src["selection_file"]]:
        checks[rel] = digest(holder / rel)
        if checks[rel] != manifest["files"][rel]:
            raise ValueError(f"Source hash differs from holder manifest: {rel}")
    tax = json.loads((holder / src["taxonomy_file"]).read_text())
    if tax["id"] != src["taxonomy_id"]:
        raise ValueError("Taxonomy release differs")
    sheets = workbook_sheets(taxonomy_root)
    definitions = {}
    for number, rows in tax["sheets"].items():
        rel = f"xl/worksheets/sheet{number}.xml"
        definitions[rel] = xml_rows(taxonomy_root / rel) == rows
    if not all(definitions.values()):
        raise ValueError("Unpacked workbook definitions differ from imported taxonomy")
    appendix = (
        ROOT / "docs/ml/output_01/reference_specification_original.txt"
    ).read_text()
    label_map, discrepancies = appendices_map(tax["terms"], appendix)
    asset_path = ROOT / config["taxonomy_asset"]
    asset = json.loads(asset_path.read_text())
    if (
        asset["taxonomy_id"] != tax["id"]
        or asset["terms"] != tax["terms"]
        or asset["label_indexes"] != label_map
    ):
        raise ValueError(
            "Tracked taxonomy asset differs from the verified source binding"
        )
    # Credentials are never recorded or used as an application DATABASE_URL fallback.
    credentials = {}
    for line in (holder / src["credential_file"]).read_text().splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            credentials[key.strip()] = value.strip().strip("\"'")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    out = output_root / ("prompt0_" + stamp)
    out.mkdir(parents=True, exist_ok=False)
    counts = Counter()
    baseline_counts = Counter()
    breakdown = defaultdict(Counter)
    creators, identity_splits, creator_splits, caption_splits = (
        set(),
        defaultdict(set),
        defaultdict(set),
        defaultdict(set),
    )
    state_hash = hashlib.sha256()
    sql = (HERE / "source_audit.sql").read_text()
    with psycopg.connect(
        host=src["host"],
        port=src["port"],
        dbname=src["database"],
        user=src["user"],
        password=credentials[src["password_key"]],
        row_factory=dict_row,
    ) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        read_only = conn.execute("SHOW transaction_read_only").fetchone()[
            "transaction_read_only"
        ]
        version = conn.execute(
            "SELECT id, display_version, source_sha256 FROM annotation.content_taxonomy_versions WHERE id=%s",
            (src["taxonomy_id"],),
        ).fetchone()
        db_terms = conn.execute(
            "SELECT taxonomy_id,kind,id,name,parent_id,definition,rules FROM annotation.content_taxonomy_terms WHERE taxonomy_id=%s ORDER BY kind,id",
            (src["taxonomy_id"],),
        ).fetchall()
        if canonical(sorted(db_terms, key=lambda t: (t["kind"], t["id"]))) != canonical(
            sorted(tax["terms"], key=lambda t: (t["kind"], t["id"]))
        ):
            raise ValueError("Live taxonomy differs from verified holder taxonomy")
        all_posts = conn.execute(
            "SELECT count(*) n FROM public.creator_content_items"
        ).fetchone()["n"]
        with (
            (out / "eligibility_before_gate.csv").open("x", newline="") as stream,
            conn.cursor(name="output01_prompt0_audit") as cursor,
        ):
            writer = None
            cursor.execute(sql)
            for row in cursor:
                if (
                    row["taxonomy_id"] != src["taxonomy_id"]
                    or row["partition"] not in config["policy"]["permitted_partitions"]
                ):
                    raise ValueError(
                        "Unexpected taxonomy or partition; no fallback allowed"
                    )
                known = eligibility(row, src["ai_finalized_run"])
                mapping = row["mapping_metadata"] or {}
                baseline = {
                    "category": bool(mapping.get("category_v1")),
                    "subcategory": bool(mapping.get("subcategory_v1")),
                    "subject_tags": bool(mapping.get("category_v1"))
                    and (
                        truth(mapping.get("finalized")) or supplied(row["prior_topics"])
                    ),
                    "editorial_format": bool(mapping.get("category_v1"))
                    and (
                        truth(mapping.get("finalized"))
                        or bool(mapping.get("content_formats"))
                    ),
                    "intent": bool(mapping.get("intent")),
                }
                for head, value in baseline.items():
                    baseline_counts[head + "_known"] += int(value)
                baseline_counts["all_five_known"] += int(all(baseline.values()))
                baseline_counts["workbook_finalized"] += int(
                    truth(mapping.get("finalized"))
                )
                record = {
                    k: row[k]
                    for k in (
                        "post_id",
                        "creator_id",
                        "platform",
                        "partition",
                        "data_provenance",
                        "run_id",
                        "status",
                    )
                }
                record.update(known)
                if writer is None:
                    writer = csv.DictWriter(stream, fieldnames=list(record))
                    writer.writeheader()
                writer.writerow(record)
                counts["posts"] += 1
                creators.add(row["creator_id"])
                for key, value in known.items():
                    if isinstance(value, bool):
                        counts[key] += int(value)
                        breakdown[row["platform"] + "/" + row["partition"]][key] += int(
                            value
                        )
                breakdown[row["platform"] + "/" + row["partition"]]["posts"] += 1
                creator_splits[row["creator_id"]].add(row["partition"])
                identity_splits[row["identity_group"]].add(row["partition"])
                caption_splits[row["caption_sha256"]].add(row["partition"])
                state_hash.update((canonical(row) + "\n").encode())
        integrity = {
            "creator_cross_partition": sum(len(v) > 1 for v in creator_splits.values()),
            "identity_cross_partition": sum(
                len(v) > 1 for v in identity_splits.values()
            ),
            "exact_caption_hash_cross_partition": sum(
                len(v) > 1 for v in caption_splits.values()
            ),
        }
    assert read_only == "on"
    assert counts["posts"] == all_posts == src["expected_posts"]
    assert len(creators) == src["expected_creators"]
    assert not any(integrity.values()), integrity
    report = {
        "experiment_family": config["experiment_family"],
        "stage": config["stage"],
        "created_at": stamp,
        "source": {
            "holder": str(holder),
            "taxonomy_root": str(taxonomy_root),
            "database": src["database"],
            "port": src["port"],
            "user": src["user"],
            "transaction_read_only": read_only,
        },
        "verified_input_hashes": checks,
        "taxonomy_asset_sha256": digest(asset_path),
        "taxonomy_release": version,
        "definition_sheets_match": definitions,
        "workbook_sheets": sheets,
        "taxonomy_counts": dict(Counter(t["kind"] for t in tax["terms"])),
        "counts": dict(counts),
        "selected_import_baseline": dict(baseline_counts),
        "ordered_source_rows_sha256": state_hash.hexdigest(),
        "creators": len(creators),
        "platform_partition": dict(breakdown),
        "split_integrity": integrity,
        "test_available": False,
        "appendix_discrepancies": discrepancies,
        "eligibility_before_gate_only": True,
        "raw_captions_exported": False,
        "model_executed": False,
        "python": platform.python_version(),
        "git_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "git_dirty": bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"], cwd=ROOT, text=True
            ).strip()
        ),
        "config_sha256": digest(args.config),
        "sql_sha256": digest(HERE / "source_audit.sql"),
        "audit_code_sha256": digest(Path(__file__)),
    }
    for name, value in [
        ("source_audit.json", report),
        ("label_index_candidates.json", label_map),
        ("resolved_config.json", config),
    ]:
        (out / name).write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    (out / "manifest.json").write_text(
        json.dumps({p.name: digest(p) for p in sorted(out.iterdir())}, indent=2) + "\n"
    )
    print(
        json.dumps(
            {
                "output": str(out),
                "counts": counts,
                "taxonomy_counts": report["taxonomy_counts"],
                "appendix_discrepancies": discrepancies,
                "split_integrity": integrity,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
