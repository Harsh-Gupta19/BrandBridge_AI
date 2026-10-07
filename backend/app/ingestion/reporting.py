"""Human-readable CSVs and machine-readable audit/ID mappings."""

import copy
import csv
import json
from pathlib import Path


def compact_report(report):
    """Copy the audit without bulky raw evidence; never mutate the import plan."""
    result = copy.deepcopy(report)
    for creator in result["creators"]:
        creator.pop("raw_profile", None)
        creator.pop("field_evidence", None)
        creator.pop("profile_source_evidence", None)
        for post in creator["posts"]:
            post.pop("raw", None)
            post.pop("source_evidence", None)
            post.pop("caption", None)
    return result


def write_report(report, folder: Path):
    """Write summaries, missingness and ID mappings for a dry run or import.

    Database missingness is reported only after an actual import. Source
    missingness describes this export, even if a prior DB value is populated.
    """
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.json").write_text(
        json.dumps(compact_report(report), indent=2, ensure_ascii=False), encoding="utf-8"
    )
    with (folder / "creator_missing_fields.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "handle",
                "creator_id",
                "provenance",
                "post_count",
                "missing_source_fields",
                "missing_database_fields",
                "display_name_is_fallback",
            ]
        )
        for c in report["creators"]:
            writer.writerow(
                [
                    c["handle"],
                    c["id"],
                    c["provenance"],
                    len(c["posts"]),
                    "; ".join(c["missing_fields"]),
                    "; ".join(c.get("missing_database_fields", [])),
                    c["display_name_is_fallback"],
                ]
            )
    with (folder / "id_mapping.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(
            ["handle", "creator_id", "social_account_id", "shortcode", "content_id", "provenance"]
        )
        for c in report["creators"]:
            for p in c["posts"]:
                writer.writerow(
                    [
                        c["handle"],
                        c["id"],
                        c["social_account_id"],
                        p["shortcode"],
                        p["id"],
                        c["provenance"],
                    ]
                )
    with (folder / "post_missing_fields.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["handle", "shortcode", "content_id", "missing_source_fields"])
        for c in report["creators"]:
            for p in c["posts"]:
                writer.writerow(
                    [c["handle"], p["shortcode"], p["id"], "; ".join(p["missing_fields"])]
                )
    lines = [
        f"Mode: {report['mode']}",
        f"Database written: {report['database_written']}",
        f"Provenance: {report['provenance']}",
        f"Original uploader: {report.get('uploaded_by') or 'Not supplied'}",
        "Requested by this run: "
        f"{report.get('requested_by') or report.get('uploaded_by') or 'Not supplied'}",
        *[f"{k}: {v}" for k, v in report["summary"].items()],
        f"Validation errors: {len(report['errors'])}",
        f"Warnings: {len(report['warnings'])}",
        "",
        "Missing source fields (creator counts):",
        *[f"{k}: {v}" for k, v in report["missing_creator_fields"].items()],
        "",
        "Offline dry-run IDs are proposed internal UUIDs. No database was queried in dry-run.",
        "missing_database_fields is populated only after a successful import.",
        "No user accounts, credentials, classifications or vectors are generated.",
    ]
    (folder / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
