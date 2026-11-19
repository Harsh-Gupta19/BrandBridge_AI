"""Step 1 command orchestration. Never restores sources or runs a model."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from experiments.output_01.audit import canonical, digest
from experiments.output_01.step1.reporting import audit, save_json
from experiments.output_01.step1.sources import Workbook, database
from experiments.output_01.step1.taxonomy import local

REPO = Path(__file__).resolve().parents[3]


def evaluation_policy() -> dict:
    return {
        "version": "output01_step1_policy_v1",
        "scope": "Current selected pool; preserve train/validation. No Test available.",
        "finalized": "workbook finalized true OR explicit bound ai_finalized run. Assessment is owner-confirmed, not human verification.",
        "category": "Nonempty controlled trainable category; source Unclear excluded from category supervision. No parent inferred from subcategory.",
        "subcategory": "Nonempty controlled child of true category. Reviewed-empty skips CE. Unknown/conflicting parent skips child supervision.",
        "subject_tags": "Observed assessment (owner-confirmed finalized or historical topics evidence) permits empty negatives. True-parent home labels plus cross-cutting are eligible. With no true parent, only cross-cutting with verified completeness may be supervised; later elementwise mask required.",
        "editorial_format": "Current explicit mapped/AI editorial_format_ids, never original_style. Owner-finalized or positive format label establishes eligibility; max two. Weak/mapped labels remain weak-reference results unless human review evidenced.",
        "intent": "Nonempty controlled intent; assessed-empty skips CE. Intent Unclear is a class.",
        "n_eval": "Per-head eligible rows in evaluated partition, after later gate/validity/parent filtering. Do not filter all heads to all-five-known.",
        "cleaner_proxy": "DIRECT derivation plus effective-finalized, reported as cleaner proxy only, never human gold.",
        "provenance": "Derivation and review evidence separate. DIRECT is not human; finalized does not certify label correctness. Preserve raw metadata.",
        "gate": "Not executed in Step 1. Source Unclear/gate contradictions must be preserved when gate implemented.",
        "test": "Unavailable here. Any future unreviewed Test is provisional; no hidden Test evaluation.",
        "all_five_subset": "Optional comparable subset only, additional to each-head evaluation.",
    }


def run(command: str, config_path: Path) -> tuple[Path, bool]:
    import yaml

    config = yaml.safe_load(config_path.read_text())
    roots = {
        k: Path(os.environ[v]).expanduser().resolve()
        for k, v in config["roots"].items()
    }
    holder, wbroot, output = (
        roots["holder_env"],
        roots["taxonomy_env"],
        roots["output_env"],
    )
    source = config["source"]
    step = config["step1"]
    if step["database_adapter"] != "postgresql":
        raise ValueError("explicit database adapter must be postgresql; no fallback")
    if (
        not step["output"]["retain_pool_raw_records"]
        or not step["output"]["private_pool_caption_export"]
        or step["output"]["expose_captions_in_reports"]
    ):
        raise ValueError(
            "Step1 requires private pool records and caption-free public reports"
        )
    if output.is_relative_to(holder) or output.is_relative_to(wbroot):
        raise ValueError("outputs must be separate from sources")
    if (
        output.is_relative_to(REPO)
        and subprocess.run(
            ["git", "check-ignore", "-q", str(output) + "/"], cwd=REPO, check=False
        ).returncode
        != 0
    ):
        raise ValueError(
            "Caption-bearing private audit outputs inside the repository must be Git-ignored"
        )
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    out = output / (command.replace("-", "_") + "_" + stamp)
    out.mkdir(parents=True, exist_ok=False)
    try:
        manifest = json.loads((holder / source["manifest_file"]).read_text())
        for rel in [source["taxonomy_file"], source["selection_file"]]:
            if digest(holder / rel) != manifest["files"][rel]:
                raise ValueError(
                    "declared source hash differs from import manifest: " + rel
                )
        workbook = Workbook(
            wbroot / step["workbook"]["relative_path"], step["workbook"]["adapter"]
        )
        workbook.discover()
        tax, validation = local(config, holder, workbook, REPO)
        if tax["id"] != source["taxonomy_id"]:
            validation["conflicts"].append(
                "configured and imported taxonomy release IDs differ"
            )
        with database(source, holder) as conn:
            dbterms = conn.execute(
                "SELECT taxonomy_id,kind,id,name,parent_id,definition,rules FROM annotation.content_taxonomy_terms WHERE taxonomy_id=%s ORDER BY kind,id",
                (tax["id"],),
            ).fetchall()
            ordered = lambda a: sorted(a, key=lambda t: (t["kind"], t["id"]))
            if canonical(ordered(dbterms)) != canonical(ordered(tax["terms"])):
                validation["conflicts"].append(
                    "live DB terms differ from imported workbook terms"
                )
            version = conn.execute(
                "SELECT id,display_version,source_sha256 FROM annotation.content_taxonomy_versions WHERE id=%s",
                (tax["id"],),
            ).fetchone()
            validation["database_release"] = version
            if not version or version["source_sha256"] != tax["source_sha256"]:
                validation["conflicts"].append("live DB taxonomy archive hash differs")
            validation["passed"] = not validation["conflicts"]
            save_json(out / "taxonomy_validation.json", validation)
            if not validation["passed"]:
                result = {
                    "passed": False,
                    "taxonomy_conflicts": validation["conflicts"],
                }
            elif command == "audit-source":
                result = audit(conn, workbook, config, tax, out, REPO)
            else:
                result = {
                    "passed": True,
                    "taxonomy_semantic_sha256": validation["semantic_sha256"],
                    "counts": validation["counts"],
                }
        save_json(
            out / "source_identity.json",
            {
                "database": {
                    k: source[k] for k in ["host", "port", "database", "user"]
                },
                "transaction": "REPEATABLE READ READ ONLY; default_transaction_read_only=on",
                "workbook": workbook.identity(),
                "taxonomy_file": str(holder / source["taxonomy_file"]),
                "taxonomy_file_sha256": digest(holder / source["taxonomy_file"]),
                "taxonomy_semantic_sha256": validation["semantic_sha256"],
                "historical_archive_sha256": tax["source_sha256"],
                "no_restoration_needed": True,
                "no_fallback": True,
            },
        )
        save_json(
            out / "schema_provenance_mapping.json",
            {
                "database_query": step["database_query"],
                "database_aliases": step["database_aliases"],
                "workbook_sheet": step["workbook"]["mapped_sheet"],
                "workbook_aliases": step["workbook"]["aliases"],
                "original_sheet": step["workbook"]["original_sheet"],
                "original_aliases": step["workbook"]["original_aliases"],
                "current_targets": "current_post_annotations; mapping_metadata preserved for historical workbook joins only",
                "category_derivation": "mapping_metadata.category_source: v2_category→DIRECT; inferred_from_subcategory; relabel_rule→rule_moved",
                "verification": "field_metadata per head human_verified true only; AI/rule/unknown kept separately; raw metadata preserved",
            },
        )
        save_json(out / "evaluation_eligibility_policy.json", evaluation_policy())
        decisions = [
            {
                "item": "Test availability",
                "state": "unavailable",
                "action": "Preserve existing train/validation; no protected source access.",
            },
            {
                "item": "Human gold",
                "state": "not established",
                "action": "Report human evidence separately; AI/finalized/direct are not human gold.",
            },
            {
                "item": "Gate and final eligibility",
                "state": "later stage",
                "action": "Before-gate eligibility only; no embeddings/training.",
            },
            {
                "item": "Near duplicates and synthetic templates",
                "state": "not established by exact hashes",
                "action": "Creator balance and exact-hash separation do not prove independent labels.",
            },
        ]
        if not result["passed"]:
            decisions.append(
                {
                    "item": "Validation conflicts",
                    "state": "requires resolution",
                    "action": "Inspect exact events/conflicts; do not silently drop/change records.",
                }
            )
        save_json(out / "unresolved_decisions.json", decisions)
        save_json(out / "audit.json", result)
        save_json(out / "resolved_config.json", config)
        save_json(
            out / "run_info.json",
            {
                "command": command,
                "created_at_utc": stamp,
                "config_sha256": digest(config_path),
                "code": {
                    str(p.relative_to(REPO)): digest(p)
                    for p in sorted((REPO / "experiments/output_01/step1").glob("*.py"))
                },
                "sql_sha256": digest(REPO / step["database_query"]),
                "git_revision": subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
                ).strip(),
                "git_dirty": bool(
                    subprocess.check_output(
                        ["git", "status", "--porcelain"], cwd=REPO, text=True
                    ).strip()
                ),
                "dependencies": {
                    k: importlib.metadata.version(k) for k in ["psycopg", "PyYAML"]
                },
                "model_executed": False,
                "source_write_attempted": False,
            },
        )
        summary = [
            "# Output 01 Step 1 audit",
            "",
            f"Command: {command}. Validation passed: {result['passed']}.",
            "",
            f"Source: {source['database']} at {source['host']}:{source['port']} (read-only).",
            f"Workbook: {workbook.path} ({workbook.kind}).",
            f"Taxonomy: {tax['id']} / {tax['display_version']}; semantic SHA256 {validation['semantic_sha256']}.",
            "",
            "## Counts",
            "",
            "```json",
            json.dumps(result, indent=2),
            "```",
            "",
            "## Interpretation",
            "",
            "Known-empty is assessed absence, not unknown. Single-label empty rows skip CE; assessed empty multilabel rows can supply negatives. Eligibility is before gate. Imported formats remain weak references. No human gold is inferred. No embeddings or training ran. Private raw records contain only current pool rows; this summary contains no captions. See unresolved_decisions.json.",
        ]
        (out / "summary.md").write_text("\n".join(summary) + "\n")
        save_json(
            out / "manifest.json", {p.name: digest(p) for p in sorted(out.iterdir())}
        )
        return out, result["passed"]
    except Exception as exc:
        save_json(
            out / "failure.json",
            {
                "exception": type(exc).__name__,
                "message": str(exc)
                if isinstance(exc, (ValueError, RuntimeError, KeyError))
                else "Source audit failed; inspect explicit adapter/schema. Credentials are not logged.",
                "model_executed": False,
                "source_write_attempted": False,
            },
        )
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=[
            "validate-taxonomy",
            "audit-source",
            "prepare-snapshot",
            "export-package",
            "prepare-colab",
            "prepare-head-training",
            "prepare-validation-report",
            "prepare-final-evaluation",
            "prepare-inference",
        ],
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=REPO / "experiments/output_01/configs/prompt_0.yaml",
    )
    args = parser.parse_args()
    if args.command == "prepare-inference":
        from experiments.output_01.step8.release import run as prepare_inference

        out, passed = prepare_inference(args.config)
    elif args.command == "prepare-final-evaluation":
        from experiments.output_01.step7.release import run as prepare_test

        out, passed = prepare_test(args.config)
    elif args.command == "prepare-validation-report":
        from experiments.output_01.step6.release import run as prepare_validation

        out, passed = prepare_validation(args.config)
    elif args.command == "prepare-head-training":
        from experiments.output_01.step5.release import run as prepare_heads

        out, passed = prepare_heads(args.config)
    elif args.command == "prepare-colab":
        from experiments.output_01.step4.release import run as prepare_colab

        out, passed = prepare_colab(args.config)
    elif args.command == "export-package":
        from experiments.output_01.step3.export import run as export_package

        out, passed = export_package(args.config)
    elif args.command == "prepare-snapshot":
        from experiments.output_01.step2.pipeline import run as prepare_snapshot

        out, passed = prepare_snapshot(args.config)
    else:
        out, passed = run(args.command, args.config)
    print(json.dumps({"output": str(out), "passed": passed}))
    if not passed:
        raise SystemExit(2)
