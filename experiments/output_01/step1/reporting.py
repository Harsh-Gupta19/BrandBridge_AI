"""Aggregate reports and private pool-source exports for the read-only audit."""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from experiments.output_01.audit import canonical, eligibility, supplied
from experiments.output_01.step1.parsing import (
    UniqueJoin,
    boolean,
    post_id,
    state,
    strings,
)
from experiments.output_01.step1.taxonomy import label_conflicts

HEAD_COLUMNS = {
    "category": "category_id",
    "subcategory": "subcategory_id",
    "subject_tags": "subject_tag_ids",
    "editorial_format": "editorial_format_ids",
    "intent": "intent_id",
}
KINDS = {
    "category": "category",
    "subcategory": "subcategory",
    "subject_tags": "subject_tag",
    "editorial_format": "editorial_format",
    "intent": "intent",
}
META_NAMES = {"editorial_format": "editorial_formats"}


def validate_scope(row: dict, taxonomy_id: str, partitions: list[str]) -> None:
    if row["taxonomy_id"] != taxonomy_id:
        raise ValueError("current annotation uses an unbound taxonomy release")
    if row["partition"] not in partitions:
        raise ValueError("unexpected partition; explicit source/split policy required")


def save_json(path: Path, value: Any) -> None:
    with path.open("x") as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False)
        stream.write("\n")


def save_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        rows = [{"records": 0}]
    with path.open("x", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def verification(meta: dict) -> str:
    if meta.get("human_verified") is True:
        return "human_verified"
    source = str(meta.get("source") or "unknown")
    if "AI" in source.upper().split("_"):
        return "AI"
    if "RULE" in source.upper() or "MAPPING" in source.upper():
        return "rule_or_mapped"
    return "unknown"


def derivation(mapping: dict) -> str:
    return {
        "v2_category": "DIRECT",
        "inferred_from_subcategory": "inferred_from_subcategory",
        "relabel_rule": "rule_moved",
    }.get(mapping.get("category_source"), "unknown")


def audit(conn, workbook, config: dict, tax: dict, out: Path, repo: Path) -> dict:
    cfg = config["step1"]
    wb = cfg["workbook"]
    terms = {(t["kind"], t["id"]): t for t in tax["terms"]}
    allowed = {head: {i for k, i in terms if k == kind} for head, kind in KINDS.items()}
    names = {(t["kind"], t["name"]): t for t in tax["terms"]}
    events: list[dict] = []
    counts = Counter()
    head_states = Counter()
    partition_heads = Counter()
    sources = Counter()
    strata = Counter()
    memberships = Counter()
    language = Counter()
    provenance = Counter()
    creators = Counter()
    accounts, identities = set(), set()
    support = defaultdict(
        lambda: {
            "posts": 0,
            "eligible_posts": 0,
            "creators": set(),
            "identities": set(),
            "eligible_creators": set(),
        }
    )
    seen = UniqueJoin()
    join = {}
    original_topics = {}
    split_creators, split_identities, split_captions = (
        defaultdict(set),
        defaultdict(set),
        defaultdict(set),
    )
    state_hash = hashlib.sha256()
    schema = conn.execute(
        "SELECT table_schema,table_name,column_name,data_type FROM information_schema.columns WHERE (table_schema='annotation' AND table_name IN ('current_post_annotations','dataset_membership','content_taxonomy_terms')) OR (table_schema='public' AND table_name IN ('creator_content_items','social_accounts')) ORDER BY 1,2,ordinal_position"
    ).fetchall()
    save_json(out / "schema.json", schema)
    base_posts = conn.execute(
        "SELECT count(*) n FROM public.creator_content_items p JOIN splits.creator_role r ON r.creator_id=p.creator_id WHERE r.role='pool'"
    ).fetchone()["n"]
    table_accounts = conn.execute(
        "SELECT count(*) n FROM public.social_accounts"
    ).fetchone()["n"]
    all_roles = conn.execute(
        "SELECT role,count(*) creators FROM splits.creator_role GROUP BY role ORDER BY role"
    ).fetchall()
    sql = (repo / cfg["database_query"]).read_text()
    with (
        gzip.open(
            out / "pool_database_source_records.jsonl.gz", "xt", encoding="utf-8"
        ) as raw,
        (out / "eligibility.csv").open("x", newline="") as ef,
        conn.cursor(name="output01_step1_pool") as cursor,
    ):
        writer = None
        cursor.execute(sql)
        for source_row in cursor:
            row = {cfg["database_aliases"].get(k, k): v for k, v in source_row.items()}
            validate_scope(row, tax["id"], config["policy"]["permitted_partitions"])
            ident = post_id(row["post_id"])
            if not seen.add(row):
                events.append(
                    {"post_id": ident, "source": "database", "issue": "duplicate_join"}
                )
                continue
            raw.write(canonical(source_row) + "\n")
            state_hash.update((canonical(source_row) + "\n").encode())
            mapping = row["mapping_metadata"] or {}
            meta = row["field_metadata"] or {}
            original = row["original_labels"] or {}
            previous_topics = original.get("effective_features", {}).get("topics")
            original_topics[ident] = previous_topics
            boolean(mapping.get("finalized"))
            row["prior_topics"] = previous_topics
            flags = eligibility(row, config["source"]["ai_finalized_run"])
            flags["gate_status"] = "not_executed_step1"
            counts["historical_v1_ai_category_unclear"] += int(
                str(
                    (original.get("v1_ai_annotation") or {}).get("category") or ""
                ).lower()
                == "unclear"
            )
            caption_check = meta.get("category", {}).get("caption_check")
            counts["caption_category_conflicts"] += int(caption_check == "conflict")
            counts["caption_insufficient_text"] += int(
                caption_check == "insufficient_text"
            )
            structural = []
            for field in ["subject_tag_ids", "editorial_format_ids", "hashtags"]:
                try:
                    parsed = strings(
                        row[field], encoding="json", unique=field != "hashtags"
                    )
                    if field != "hashtags" and parsed is not None:
                        row[field] = parsed
                except (ValueError, TypeError):
                    structural.append(field)
                    events.append(
                        {
                            "post_id": ident,
                            "source": "database",
                            "issue": "malformed_json_array",
                            "field": field,
                        }
                    )
            if (
                row["editorial_format_ids"] is not None
                and len(row["editorial_format_ids"]) > 2
            ):
                structural.append("editorial_format_ids")
                events.append(
                    {
                        "post_id": ident,
                        "source": "database",
                        "issue": "more_than_two_formats",
                    }
                )
            conflicts = label_conflicts(row, terms) if not structural else []
            for problem in conflicts:
                events.append({"post_id": ident, "source": "database", **problem})
            caption = row["caption"]
            blank = caption is None or (
                isinstance(caption, str) and not caption.strip()
            )
            counts["blank_captions"] += int(blank)
            if caption is not None and not isinstance(caption, str):
                raise ValueError("caption must be text or null")
            caption_hash = hashlib.sha256((caption or "").encode()).hexdigest()
            if caption_hash != row["caption_sha256"]:
                events.append(
                    {
                        "post_id": ident,
                        "source": "database",
                        "issue": "caption_hash_mismatch",
                    }
                )
            split_creators[row["creator_id"]].add(row["partition"])
            split_identities[row["identity_group"]].add(row["partition"])
            split_captions[caption_hash].add(row["partition"])
            counts["posts"] += 1
            counts["workbook_finalized"] += int(flags["workbook_finalized"])
            counts["ai_finalized"] += int(flags["ai_finalized"])
            counts["effective_finalized"] += int(flags["effective_finalized"])
            counts["category_unclear"] += int(row["category_id"] == "unclear")
            counts["has_topics_evidence"] += int(flags["has_topics_evidence"])
            counts["finalized_without_prior_topics"] += int(
                flags["effective_finalized"] and not flags["has_topics_evidence"]
            )
            counts["stale_workbook_completion_on_new_ai"] += int(
                flags["ai_finalized"] and not flags["workbook_finalized"]
            )
            creators[row["creator_id"]] += 1
            accounts.add(row["account_id"])
            identities.add(row["identity_group"])
            language[row["language_id"] or "unknown"] += 1
            provenance[row["data_provenance"] or "unknown"] += 1
            memberships[
                (row["platform"], row["partition"], row["data_provenance"])
            ] += 1
            d = derivation(mapping)
            strata[d] += 1
            cleaner = d == "DIRECT" and flags["effective_finalized"]
            counts["direct_finalized_cleaner_proxy"] += int(cleaner)
            record = {
                k: row[k]
                for k in [
                    "post_id",
                    "creator_id",
                    "platform",
                    "partition",
                    "data_provenance",
                ]
            }
            record.update(
                {
                    "workbook_finalized": flags["workbook_finalized"],
                    "effective_finalized": flags["effective_finalized"],
                    "has_topics": flags["has_topics_evidence"],
                    "category_derivation": d,
                    "cleaner_proxy": cleaner,
                    "gate_status": flags["gate_status"],
                }
            )
            all_known = True
            for head, col in HEAD_COLUMNS.items():
                value = row[col]
                assessed = flags["effective_finalized"] or (
                    flags["subject_tags_known"]
                    if head == "subject_tags"
                    else flags["editorial_format_known"]
                    if head == "editorial_format"
                    else bool(value)
                )
                observed = state(value, assessed)
                eligible = flags[head + "_known"]
                if head == "category" and value == "unclear":
                    eligible = False
                errors = [p for p in conflicts if p["head"] == head]
                vals = (
                    []
                    if col in structural
                    else value
                    if isinstance(value, list)
                    else ([value] if value else [])
                )
                unknown = [v for v in vals if v not in allowed[head]]
                for v in unknown:
                    events.append(
                        {
                            "post_id": ident,
                            "source": "database",
                            "issue": "unknown_label",
                            "head": head,
                            "label": v,
                        }
                    )
                if unknown or errors or col in structural:
                    eligible = False
                record[head + "_state"] = observed
                record[head + "_eligible_before_gate"] = eligible
                head_states[(head, observed, "all")] += 1
                partition_heads[(row["partition"], head, observed)] += 1
                partition_heads[(row["partition"], head, "eligible_before_gate")] += (
                    int(eligible)
                )
                head_states[
                    (head, observed, "eligible" if eligible else "ineligible")
                ] += 1
                all_known = all_known and eligible
                source = meta.get(META_NAMES.get(head, head), {})
                sources[
                    (head, str(source.get("source") or "unknown"), verification(source))
                ] += 1
                for label in vals:
                    item = support[(head, label)]
                    item["posts"] += 1
                    item["eligible_posts"] += int(eligible)
                    item["creators"].add(row["creator_id"])
                    item["identities"].add(row["identity_group"])
                    if eligible:
                        item["eligible_creators"].add(row["creator_id"])
            record["all_five_eligible_before_gate"] = all_known
            counts["all_five_eligible_before_gate"] += int(all_known)
            if writer is None:
                writer = csv.DictWriter(ef, fieldnames=list(record))
                writer.writeheader()
            writer.writerow(record)
            join[ident] = {
                "creator_id": row["creator_id"],
                "mapping_metadata": mapping,
                "ai_finalized": flags["ai_finalized"],
            }
    save_json(
        out / "database_validation.json",
        {
            "base_pool_posts": base_posts,
            "joined_posts": counts["posts"],
            "duplicate_rows": seen.duplicates,
            "conflicting_duplicate_rows": seen.conflicts,
            "accounts_in_source_table": table_accounts,
            "roles": all_roles,
        },
    )
    mapped_seen = UniqueJoin()
    original_seen = UniqueJoin()
    mapped_joined = set()
    original_joined = set()
    workbook_counts = Counter()
    workbook_provenance = Counter()
    for which, aliases, sheet in [
        ("mapped", wb["aliases"], wb["mapped_sheet"]),
        ("original", wb["original_aliases"], wb["original_sheet"]),
    ]:
        if sheet not in workbook.sheet_paths:
            raise ValueError(f"declared sheet is absent: {sheet}")
        unique = mapped_seen if which == "mapped" else original_seen
        with gzip.open(
            out / f"pool_workbook_{which}_records.jsonl.gz", "xt", encoding="utf-8"
        ) as stream:
            for source_row in workbook.rows(sheet, aliases["post_id"]):
                row = {key: source_row.get(column) for key, column in aliases.items()}
                ident = post_id(row["post_id"])
                if not unique.add(source_row, aliases["post_id"]):
                    if ident in join:
                        events.append(
                            {
                                "post_id": ident,
                                "source": sheet,
                                "issue": "duplicate_workbook_join",
                            }
                        )
                    continue
                workbook_counts[which + "_rows"] += 1
                if which == "mapped":
                    f = boolean(row["finalized"])
                    if row.get("has_topics") is not None:
                        boolean(row["has_topics"])
                    parsed_tags = strings(row["tags"], encoding="pipe")
                    parsed_formats = strings(row["editorial_format"], encoding="styles")
                    if len(parsed_formats or []) > 2:
                        raise ValueError("more than two workbook formats")
                    workbook_counts["all_workbook_finalized"] += int(f is True)
                    workbook_counts["all_workbook_intent_nonempty"] += int(
                        bool(row["intent"])
                    )
                    workbook_counts["all_workbook_category_nonempty"] += int(
                        bool(row["category"])
                    )
                    workbook_provenance[
                        source_row.get("category_source") or "unknown"
                    ] += 1
                    for kind, value in [
                        ("category", row["category"]),
                        ("intent", row["intent"]),
                    ]:
                        if value and (kind, value) not in names:
                            events.append(
                                {
                                    "post_id": ident
                                    if ident in join
                                    else "outside_selected_scope",
                                    "source": sheet,
                                    "issue": "unknown_workbook_label",
                                    "head": kind,
                                    "label": value,
                                }
                            )
                    for tag in parsed_tags or []:
                        if ("subject_tag", tag) not in terms:
                            events.append(
                                {
                                    "post_id": ident
                                    if ident in join
                                    else "outside_selected_scope",
                                    "source": sheet,
                                    "issue": "unknown_workbook_tag",
                                    "label": tag,
                                }
                            )
                    cat_name = row["category"]
                    sub_name = row["subcategory"]
                    cat = names.get(("category", cat_name))
                    children = [
                        t
                        for t in tax["terms"]
                        if t["kind"] == "subcategory"
                        and t["name"] == sub_name
                        and cat
                        and t["parent_id"] == cat["id"]
                    ]
                    if sub_name and not children:
                        events.append(
                            {
                                "post_id": ident
                                if ident in join
                                else "outside_selected_scope",
                                "source": sheet,
                                "issue": "workbook_parent_conflict",
                                "subcategory": sub_name,
                                "category": cat_name,
                            }
                        )
                    for tag in parsed_tags or []:
                        term = terms.get(("subject_tag", tag))
                        if (
                            term
                            and term["parent_id"] is not None
                            and (not cat or term["parent_id"] != cat["id"])
                        ):
                            events.append(
                                {
                                    "post_id": ident
                                    if ident in join
                                    else "outside_selected_scope",
                                    "source": sheet,
                                    "issue": "workbook_tag_ownership_conflict",
                                    "tag": tag,
                                    "category": cat_name,
                                    "expected_parent": term["parent_id"],
                                }
                            )
                    for fmt in parsed_formats or []:
                        if ("editorial_format", fmt) not in names:
                            events.append(
                                {
                                    "post_id": ident
                                    if ident in join
                                    else "outside_selected_scope",
                                    "source": sheet,
                                    "issue": "unknown_workbook_format",
                                    "label": fmt,
                                }
                            )
                if ident not in join:
                    workbook_counts[which + "_outside_selected_scope"] += 1
                    if which == "mapped":
                        workbook_counts["outside_selected_intent_nonempty"] += int(
                            bool(row["intent"])
                        )
                        workbook_counts["outside_selected_finalized"] += int(f is True)
                    continue
                stream.write(canonical(source_row) + "\n")
                (mapped_joined if which == "mapped" else original_joined).add(ident)
                if row["creator_id"] != join[ident]["creator_id"]:
                    events.append(
                        {
                            "post_id": ident,
                            "source": sheet,
                            "issue": "creator_join_conflict",
                        }
                    )
                if which == "mapped":
                    prior = join[ident]["mapping_metadata"]
                    for field, value in source_row.items():
                        if prior.get(field) != value:
                            events.append(
                                {
                                    "post_id": ident,
                                    "source": sheet,
                                    "issue": "import_mapping_conflict",
                                    "field": field,
                                    "workbook_value": value,
                                    "database_import_value": prior.get(field),
                                }
                            )
                else:
                    hashtags = strings(row["hashtags"], encoding="json", unique=False)
                    workbook_counts["original_duplicate_hashtag_items"] += len(
                        hashtags or []
                    ) - len(set(hashtags or []))
                    if supplied(row["topics"]) != supplied(original_topics[ident]):
                        workbook_counts["historical_topic_presence_changed"] += 1
    joins = {
        "database_posts": len(join),
        "mapped_sheet_rows": workbook_counts["mapped_rows"],
        "original_sheet_rows": workbook_counts["original_rows"],
        "mapped_matched": len(mapped_joined),
        "original_matched": len(original_joined),
        "mapped_missing_for_database": len(set(join) - mapped_joined),
        "original_missing_for_database": len(set(join) - original_joined),
        "mapped_outside_selected_scope": workbook_counts[
            "mapped_outside_selected_scope"
        ],
        "original_outside_selected_scope": workbook_counts[
            "original_outside_selected_scope"
        ],
        "mapped_duplicates": mapped_seen.duplicates,
        "mapped_conflicting_duplicates": mapped_seen.conflicts,
        "original_duplicates": original_seen.duplicates,
        "original_conflicting_duplicates": original_seen.conflicts,
        "caption_join": "Pool workbook post_id/creator_id joined to actual database captions; actual text SHA256 checked against current annotation caption_sha256. Workbook contains no caption column.",
    }
    save_json(out / "join_validation.json", joins)
    save_csv(
        out / "head_coverage.csv",
        [
            {
                "head": h,
                "known": head_states[h, "known", "all"],
                "known_empty": head_states[h, "known_empty", "all"],
                "unknown": head_states[h, "unknown", "all"],
                "eligible_before_gate": sum(
                    head_states[h, s, "eligible"]
                    for s in ["known", "known_empty", "unknown"]
                ),
            }
            for h in HEAD_COLUMNS
        ],
    )
    save_csv(
        out / "head_coverage_by_partition.csv",
        [
            {
                "partition": partition,
                "head": head,
                **{
                    state: partition_heads[partition, head, state]
                    for state in [
                        "known",
                        "known_empty",
                        "unknown",
                        "eligible_before_gate",
                    ]
                },
            }
            for partition in sorted({k[0] for k in partition_heads})
            for head in HEAD_COLUMNS
        ],
    )
    label_rows = []
    for head, kind in KINDS.items():
        for term in sorted(
            (t for t in tax["terms"] if t["kind"] == kind), key=lambda t: t["id"]
        ):
            v = support[head, term["id"]]
            label_rows.append(
                {
                    "head": head,
                    "id": term["id"],
                    "name": term["name"],
                    "posts": v["posts"],
                    "distinct_creators": len(v["creators"]),
                    "distinct_identity_groups": len(v["identities"]),
                    "eligible_posts": v["eligible_posts"],
                    "eligible_creators": len(v["eligible_creators"]),
                }
            )
    save_csv(out / "label_support.csv", label_rows)
    save_csv(
        out / "label_provenance.csv",
        [
            {"head": h, "recorded_source": s, "verification_evidence": v, "posts": n}
            for (h, s, v), n in sorted(sources.items())
        ],
    )
    save_csv(
        out / "membership.csv",
        [
            {"platform": p, "partition": s, "record_provenance": d, "posts": n}
            for (p, s, d), n in sorted(memberships.items())
        ],
    )
    save_csv(
        out / "language.csv",
        [{"language": k, "posts": v} for k, v in sorted(language.items())],
    )
    save_csv(
        out / "record_provenance.csv",
        [{"provenance": k, "posts": v} for k, v in sorted(provenance.items())],
    )
    sizes = sorted(creators.values())
    distribution = {
        "creators": len(sizes),
        "accounts_with_posts": len(accounts),
        "accounts_in_source_table": table_accounts,
        "identity_groups": len(identities),
        "posts_per_creator": {
            "min": min(sizes),
            "median": statistics.median(sizes),
            "mean": statistics.mean(sizes),
            "max": max(sizes),
            "top_ten_posts": sum(sorted(sizes, reverse=True)[:10]),
            "top_ten_share": sum(sorted(sizes, reverse=True)[:10]) / sum(sizes),
        },
        "caution": "Even creator sizes do not establish category/language balance or independent labels.",
    }
    save_json(out / "creator_distribution.json", distribution)
    save_csv(
        out / "posts_per_creator.csv",
        [{"creator_id": i, "posts": n} for i, n in sorted(creators.items())],
    )
    save_csv(
        out / "creator_size_histogram.csv",
        [
            {"posts_per_creator": k, "creators": v}
            for k, v in sorted(Counter(sizes).items())
        ],
    )
    save_json(out / "validation_events.json", events)
    splits = {
        "creator_cross_partition": sum(len(v) > 1 for v in split_creators.values()),
        "identity_cross_partition": sum(len(v) > 1 for v in split_identities.values()),
        "exact_caption_cross_partition": sum(
            len(v) > 1 for v in split_captions.values()
        ),
    }
    category_derivation = dict(strata)
    passed = (
        not events
        and counts["posts"] == base_posts
        and not any(splits.values())
        and all(
            joins[k] == 0
            for k in [
                "mapped_missing_for_database",
                "original_missing_for_database",
                "mapped_duplicates",
                "original_duplicates",
            ]
        )
    )
    result = {
        "passed": passed,
        "counts": dict(counts),
        "creator_distribution": distribution,
        "category_derivation": category_derivation,
        "workbook_counts": dict(workbook_counts),
        "workbook_category_provenance": dict(workbook_provenance),
        "join_validation": joins,
        "split_integrity": splits,
        "source_rows_sha256": state_hash.hexdigest(),
        "validation_event_count": len(events),
        "validation_event_types": dict(
            Counter(e.get("issue", e.get("reason", "unknown")) for e in events)
        ),
        "test_available": False,
    }
    return result
