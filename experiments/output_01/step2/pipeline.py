"""Prepare a private snapshot from one explicit hash-bound Step 1 export."""

from __future__ import annotations

import csv
import gzip
import json
import os
import subprocess
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import yaml

from experiments.output_01.audit import HEADS, canonical, digest
from experiments.output_01.step1.reporting import save_json
from experiments.output_01.step2.duplicates import components
from experiments.output_01.step2.preprocessing import prepare, sha
from experiments.output_01.step2.splits import assign
from experiments.output_01.step2.targets import (
    FIELDS,
    KINDS,
    eligibility_flags,
    targets,
)

REPO = Path(__file__).resolve().parents[3]


def csv_write(path, rows, fields=None):
    rows = iter(rows)
    first = next(rows, None)
    if first is None and fields is None:
        return
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields or list(first))
        writer.writeheader()
        if first is not None:
            writer.writerow(first)
        writer.writerows(rows)


def verified_source(step):
    source = (REPO / step["verified_step1_snapshot"]).resolve()
    if digest(source / "manifest.json") != step["step1_manifest_sha256"]:
        raise ValueError("Step1 manifest identity mismatch; no fallback")
    manifest = json.loads((source / "manifest.json").read_text())
    for name, hashed in manifest.items():
        if Path(name).name != name or digest(source / name) != hashed:
            raise ValueError("Step1 artifact hash mismatch: " + name)
    if not json.loads((source / "audit.json").read_text())["passed"]:
        raise ValueError("Step1 audit failed")
    return source, manifest


def run(config_path):
    config = yaml.safe_load(config_path.read_text())
    step = config["step2"]
    source, source_manifest = verified_source(step)
    output = Path(os.environ[config["roots"]["output_env"]]).expanduser().resolve()
    holder = Path(os.environ[config["roots"]["holder_env"]]).expanduser().resolve()
    taxonomy_root = (
        Path(os.environ[config["roots"]["taxonomy_env"]]).expanduser().resolve()
    )
    if any(output.is_relative_to(p) for p in (source, holder, taxonomy_root)):
        raise ValueError("snapshot output must be separate from sources")
    if (
        output.is_relative_to(REPO)
        and subprocess.run(
            ["git", "check-ignore", "-q", str(output) + "/"], cwd=REPO, check=False
        ).returncode
    ):
        raise ValueError("private caption snapshot must be Git ignored")
    out = output / ("snapshot_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ"))
    out.mkdir(parents=True, exist_ok=False)
    asset = json.loads((REPO / step["preprocessing_asset"]).read_text())
    tax = json.loads((REPO / config["taxonomy_asset"]).read_text())
    semantics = {
        "terms": sorted(tax["terms"], key=lambda t: (t["kind"], t["id"])),
        "ordered_indexes": tax["label_indexes"],
    }
    if (
        sha(canonical(semantics))
        != json.loads((source / "taxonomy_validation.json").read_text())[
            "semantic_sha256"
        ]
    ):
        raise ValueError("taxonomy asset differs from verified Step1 semantics")
    if (
        set(step["split"]["ratios"]) != {"train", "validation", "test"}
        or abs(sum(step["split"]["ratios"].values()) - 1) > 1e-9
    ):
        raise ValueError("split ratios must name train/validation/test and sum to one")
    rows = []
    ids = set()
    terms = {(t["kind"], t["id"]): t for t in tax["terms"]}
    spool = out / "prepared_pending.jsonl.gz"
    with (
        gzip.open(source / "pool_database_source_records.jsonl.gz", "rt") as stream,
        gzip.open(spool, "wt", compresslevel=3) as dest,
    ):
        for line in stream:
            raw = json.loads(line)
            post = raw["post_id"]
            if not isinstance(post, str) or not post or post in ids:
                raise ValueError("duplicate/invalid source post identity")
            ids.add(post)
            reasons = []
            try:
                p = prepare(raw["caption"], raw["hashtags"], asset)
            except ValueError as exc:
                p = prepare(raw["caption"], None, asset)
                p["raw_hashtags"] = raw["hashtags"]
                reasons.append("malformed_hashtags:" + str(exc))
            t, observed = targets(raw, tax, config["source"]["ai_finalized_run"])
            values = {
                h: sorted(raw[FIELDS[h]])
                if isinstance(raw[FIELDS[h]], list)
                else raw[FIELDS[h]]
                for h in HEADS
            }
            for h in HEADS:
                vals = (
                    values[h]
                    if isinstance(values[h], list)
                    else [values[h]]
                    if values[h]
                    else []
                )
                for label in vals:
                    term = terms.get((KINDS[h], label))
                    if term is None:
                        reasons.append("unknown_taxonomy_label:" + h)
                    elif h in ("subcategory", "subject_tags") and term[
                        "parent_id"
                    ] not in (None, raw["category_id"]):
                        reasons.append("true_parent_ownership_conflict:" + h)
            if len(raw["editorial_format_ids"] or []) > 2:
                reasons.append("too_many_editorial_formats")
            if p["gate_unclear"]:
                reasons.append("gate_unclear")
            if p["gate_unclear"] != (raw["category_id"] == "unclear"):
                reasons.append("gate_source_unclear_disagreement")
            if raw["category_id"] == "unclear":
                reasons.append("source_category_unclear")
            if sha(raw["caption"] or "") != raw["caption_sha256"]:
                raise ValueError("caption source hash conflict")
            r = {
                k: raw[k]
                for k in [
                    "post_id",
                    "creator_id",
                    "account_id",
                    "identity_group",
                    "platform",
                    "category_id",
                    "language_id",
                    "data_provenance",
                ]
            }
            r.update(
                prep=p,
                targets=t,
                values=values,
                reasons=reasons,
                source_record_hash=sha(canonical(raw)),
                cleaner_proxy=observed["effective_finalized"]
                and raw["mapping_metadata"].get("category_source") == "v2_category",
            )
            rows.append(r)
            dest.write(
                canonical(
                    {
                        "source": raw,
                        "prepared": p,
                        "targets": t,
                        "assessment": observed,
                        "source_record_hash": r["source_record_hash"],
                    }
                )
                + "\n"
            )
    creator_map, dups, bad_accounts = components(rows, step["duplicates"])
    mapping, split_audit = assign(rows, step["split"], config["seed"])
    blocked = split_audit["blocked"] or bool(bad_accounts)
    if bad_accounts:
        mapping = {}
    counts = Counter()
    masks = Counter()
    support = defaultdict(lambda: [0, set(), set()])
    for r in rows:
        split = mapping.get(
            r["component"], "quarantine" if not r["component"] else "pending_policy"
        )
        r["split"] = split
        r["eligibility"] = eligibility_flags(
            r["targets"], split, r["reasons"], r["cleaner_proxy"]
        )
        counts["rows"] += 1
        counts["platform_" + r["platform"]] += 1
        counts["split_" + split] += 1
        if r["reasons"]:
            counts["excluded_rows"] += 1
        if r["prep"]["gate_unclear"]:
            counts["gated_rows"] += 1
        if any(v.startswith("duplicate_label_conflict:") for v in r["reasons"]):
            counts["duplicate_label_conflict_rows"] += 1
        for reason in r["reasons"]:
            counts["reason_" + reason] += 1
        for h, flags in r["eligibility"].items():
            for flag in ("train", "reference_eval", "cleaner_proxy_eval", "human_eval"):
                masks[(split, h, flag)] += int(flags[flag])
        # Observed and usable positive support are distinct; keep zero-label taxonomy rows.
        for h, value in {
            **r["values"],
            "language": r["language_id"] or "unknown",
        }.items():
            labels = value if isinstance(value, list) else [value] if value else []
            for label in labels:
                for stratum in ("observed", "usable"):
                    if (
                        stratum == "usable"
                        and h != "language"
                        and not (
                            r["eligibility"][h]["train"]
                            or r["eligibility"][h]["reference_eval"]
                        )
                    ):
                        continue
                    key = (split, h, label, stratum)
                    stat = support[key]
                    stat[0] += 1
                    if r["creator_id"]:
                        stat[1].add(r["creator_id"])
                    if r["component"]:
                        stat[2].add(r["component"])
    membership = []
    with (
        gzip.open(spool, "rt") as src,
        gzip.open(out / "canonical_posts.jsonl.gz", "wt", compresslevel=3) as dest,
    ):
        for line, r in zip(src, rows, strict=True):
            saved = json.loads(line)
            member = {
                k: r[k]
                for k in [
                    "post_id",
                    "creator_id",
                    "account_id",
                    "platform",
                    "source_record_hash",
                    "duplicate_cluster_id",
                ]
            }
            member.update(
                identity_component_id=r["component"],
                split=r["split"],
                split_version=step["split"]["version"],
                seed=config["seed"],
                reason=";".join(r["reasons"]),
            )
            member.update(
                {
                    h + "_" + flag: v
                    for h, flags in r["eligibility"].items()
                    for flag, v in flags.items()
                    if flag
                    in ("train", "reference_eval", "cleaner_proxy_eval", "human_eval")
                }
            )
            membership.append(member)
            saved.update(membership=member, eligibility=r["eligibility"])
            dest.write(canonical(saved) + "\n")
    spool.unlink()
    csv_write(out / "membership.csv", membership)
    csv_write(
        out / "creator_component_assignments.csv",
        (
            {
                "creator_id": c,
                "identity_component_id": comp,
                "split": mapping.get(comp, "pending_policy"),
                "split_version": step["split"]["version"],
            }
            for c, comp in sorted(creator_map.items())
        ),
    )
    csv_write(
        out / "head_eligibility.csv",
        (
            {"split": s, "head": h, "flag": f, "posts": n}
            for (s, h, f), n in sorted(masks.items())
        ),
    )
    coverage = []
    for split in ("train", "validation", "test"):
        for h in (*HEADS, "language"):
            labels = (
                [v["id"] for v in tax["label_indexes"][KINDS[h]]]
                if h != "language"
                else sorted({r["language_id"] or "unknown" for r in rows})
            )
            for label in labels:
                for stratum in ("observed", "usable"):
                    n, cs, gs = support[(split, h, label, stratum)]
                    coverage.append(
                        {
                            "split": split,
                            "head": h,
                            "label": label,
                            "stratum": stratum,
                            "posts": n,
                            "creators": len(cs),
                            "components": len(gs),
                            "low_support": n < step["coverage"]["minimum_posts"]
                            or len(gs) < step["coverage"]["minimum_components"],
                            "unsupported_train_output": split == "train"
                            and stratum == "usable"
                            and n == 0,
                        }
                    )
    csv_write(out / "label_language_coverage.csv", coverage)
    save_json(
        out / "duplicate_audit.json",
        {
            "algorithm": "text_compared_raw_NFC_conservative_v1; aggressive and historical template_key flag only",
            "policy": step["duplicates"],
            "clusters": dups,
            "existing_flags": "No source near-duplicate flag supplied by verified Step1 schema; legacy template_key independently computed, flag only.",
            "within_component_duplicate_posts": sum(
                bool(r["duplicate_cluster_id"]) for r in rows
            ),
            "secondary_metrics_policy": "Future metrics may additionally report one stable post_id per verified duplicate cluster, preserving primary full fixed-label macro-F1 and denominators.",
        },
    )
    component_stats = defaultdict(
        lambda: {
            "posts": 0,
            "creators": set(),
            "categories": Counter(),
            "languages": Counter(),
        }
    )
    for r in rows:
        if r["component"]:
            stat = component_stats[r["component"]]
            stat["posts"] += 1
            stat["creators"].add(r["creator_id"])
            stat["categories"][r["category_id"]] += 1
            stat["languages"][r["language_id"] or "unknown"] += 1
    csv_write(
        out / "component_sizes.csv",
        (
            {
                "identity_component_id": c,
                "split": mapping.get(c, "pending_policy"),
                "posts": st["posts"],
                "creators": len(st["creators"]),
                "fraction_of_snapshot": st["posts"] / len(rows),
                "large_component_warning": st["posts"] / len(rows) > 0.1,
                "categories": canonical(st["categories"]),
                "languages": canonical(st["languages"]),
            }
            for c, st in sorted(
                component_stats.items(), key=lambda item: (-item[1]["posts"], item[0])
            )
        ),
    )
    save_json(out / "split_audit.json", split_audit)
    summary = {
        "counts": dict(counts),
        "creators": len(creator_map),
        "components": len(set(creator_map.values())),
        "passed": not blocked,
        "hard_integrity_failure": bool(bad_accounts),
        "inconsistent_accounts": bad_accounts,
        "split": split_audit,
        "human_gold_established": False,
        "external_data_accessed": False,
        "model_executed": False,
        "source_write_attempted": False,
        "coverage_low_support_rows": sum(c["low_support"] for c in coverage),
        "unsupported_train_outputs": [
            {"head": c["head"], "label": c["label"]}
            for c in coverage
            if c["unsupported_train_output"]
        ],
    }
    save_json(out / "audit.json", summary)
    save_json(out / "resolved_config.json", config)
    save_json(out / "taxonomy.json", tax)
    save_json(out / "preprocessing.json", asset)
    save_json(
        out / "source_identity.json",
        {
            "step1_snapshot": str(source),
            "step1_manifest_sha256": digest(source / "manifest.json"),
            "source_records_sha256": source_manifest[
                "pool_database_source_records.jsonl.gz"
            ],
            "original_source_identity": json.loads(
                (source / "source_identity.json").read_text()
            ),
            "taxonomy_semantic_sha256": json.loads(
                (source / "taxonomy_validation.json").read_text()
            )["semantic_sha256"],
        },
    )
    save_json(
        out / "run_info.json",
        {
            "config_sha256": digest(config_path),
            "preprocessing_sha256": digest(REPO / step["preprocessing_asset"]),
            "taxonomy_asset_sha256": digest(REPO / config["taxonomy_asset"]),
            "code": {
                str(p.relative_to(REPO)): digest(p)
                for p in sorted((REPO / "experiments/output_01/step2").glob("*.py"))
            },
            "git_revision": subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
            ).strip(),
            "git_dirty": bool(
                subprocess.check_output(
                    ["git", "status", "--porcelain"], cwd=REPO, text=True
                ).strip()
            ),
            "seed": config["seed"],
            "split_version": step["split"]["version"],
            "model_executed": False,
        },
    )
    (out / "summary.txt").write_text(
        "Output 01 Step 2 (caption-free summary)\n"
        + json.dumps(summary, indent=2)
        + "\nHuman review is not inferred. All non-human evaluation is provisional. All source rows and original split fields are retained in the private canonical snapshot.\n"
    )
    save_json(out / "manifest.json", {p.name: digest(p) for p in sorted(out.iterdir())})
    return out, not blocked
