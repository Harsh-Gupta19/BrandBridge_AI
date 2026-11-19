"""Read-only, caption-free verification of database completion evidence."""

import argparse
import gzip
import json
from collections import Counter
from pathlib import Path

import yaml

from experiments.output_01.step1.sources import database

HOLDER = Path(
    "/Users/mohitgupta1989/Documents/00. ePGD AI and DS/06. AI in Practise/BrandBridge_Taxonomy_Database_v1_Final_Holder"
)
ROOT = Path(__file__).resolve().parents[3]
AI_RUN = "ai_caption_ig10k_20261118_v1"


def verified_flag(row):
    imported = str(row["database_mapping_finalized"] or "").strip().lower()
    if imported not in ("", "false", "no", "0", "true", "yes", "1"):
        raise ValueError("unexpected database mapping finalized value")
    ai = row["completion_state"] == "ai_finalized"
    if ai and row["run_id"] != AI_RUN:
        raise ValueError("unrecognized completed AI annotation run")
    return imported in ("true", "yes", "1") or ai


def verify(output):
    from experiments.output_01.portable.brandbridge_output01.val_io import seal

    output = Path(output).resolve()
    if not output.is_relative_to(ROOT / ".local/output_01/annotation_v11"):
        raise ValueError("explicit private v1.1 output root required")
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    source = yaml.safe_load(
        (ROOT / "experiments/output_01/configs/prompt_0.yaml").read_text()
    )["source"]
    counts = Counter()
    with database(source, HOLDER) as conn:
        columns = conn.execute(
            "SELECT column_name,data_type FROM information_schema.columns WHERE table_schema='annotation' AND table_name='current_post_annotations' ORDER BY ordinal_position"
        ).fetchall()
        with (
            gzip.open(output / "database_completion_records.jsonl.gz", "wt") as f,
            conn.cursor(name="completion_metadata_only") as cursor,
        ):
            cursor.execute("""SELECT a.post_id::text, a.run_id, a.status,
                a.category_id, a.subcategory_id, a.subject_tag_ids, a.editorial_format_ids, a.intent_id,
                a.mapping_metadata->>'finalized' AS database_mapping_finalized,
                a.field_metadata->'completion'->>'state' AS completion_state
                FROM annotation.current_post_annotations a
                JOIN public.creator_content_items p ON p.id=a.post_id
                JOIN splits.creator_role r ON r.creator_id=p.creator_id
                WHERE r.role='pool' ORDER BY a.post_id""")
            for row in cursor:
                row["detailed_finalized"] = verified_flag(row)
                counts["rows"] += 1
                counts["detailed_finalized"] += row["detailed_finalized"]
                counts["category_filled"] += bool(row["category_id"])
                counts["database_imported_finalized"] += str(
                    row["database_mapping_finalized"] or ""
                ).lower() in ("true", "yes", "1")
                counts["database_ai_finalized"] += (
                    row["completion_state"] == "ai_finalized"
                )
                counts["both_markers"] += row[
                    "completion_state"
                ] == "ai_finalized" and str(
                    row["database_mapping_finalized"] or ""
                ).lower() in ("true", "yes", "1")
                f.write(json.dumps(row, default=str, ensure_ascii=False) + "\n")
        readonly = conn.execute("SHOW transaction_read_only").fetchone()[
            "transaction_read_only"
        ]
    result = {
        "source": {k: source[k] for k in ("host", "port", "database", "user")},
        "transaction_read_only": readonly,
        "columns": columns,
        "counts": dict(counts),
        "flag_definition": "annotation.current_post_annotations.mapping_metadata.finalized is true OR field_metadata.completion.state = ai_finalized (bound to ai_caption_ig10k_20261118_v1)",
        "physical_boolean_column": False,
        "workbook_column_used": False,
        "note": "Database-derived completion predicate; not the external workbook finalized column. No inferred standalone detailed_finalized database column.",
        "captions_read": False,
        "source_writes": False,
    }
    (output / "verification.json").write_text(json.dumps(result, indent=2) + "\n")
    seal(output, result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    print(json.dumps(verify(parser.parse_args().output), indent=2))
