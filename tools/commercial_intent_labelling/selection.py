"""Deterministic uniform sampling after identity/role exclusions; no caption access."""

from __future__ import annotations

import random
from collections import Counter, defaultdict

GROUPS = {
    "1_promo_type_unknown": 2000,
    "2_conflict_tags_vs_label": 811,
    "3_verify_brand_sponsored": 300,
    "3_verify_affiliate": 300,
    "3_verify_self_promotion": 300,
    "4_organic_with_commercial_tags": 300,
}
RANDOM_SEED = "ci_random_v1"
ORDER_SEED = "ci_order_v1"


def pool_flag(value):
    if isinstance(value, bool):
        return value
    if value is None or value == "":
        return False
    if str(value).strip().lower() in ("true", "1"):
        return True
    if str(value).strip().lower() in ("false", "0"):
        return False
    raise ValueError("Invalid relabel_pool boolean")


def map_pool(rows, group_column, mapping=None, *, check_sizes=True):
    mapping = mapping or {g: g for g in GROUPS}
    pool = {}
    weak = {}
    seen = set()
    sizes = Counter()
    original = Counter()
    for row in rows:
        identity = row.get("post_id")
        if not identity:
            continue
        if identity in seen:
            raise ValueError("Duplicate workbook post ID")
        seen.add(identity)
        weak[identity] = row.get("commercial_intent_weak", "")
        if not pool_flag(row.get("relabel_pool")):
            continue
        value = row.get(group_column, "")
        original[value] += 1
        if value not in mapping or mapping[value] not in GROUPS:
            raise ValueError("Unmapped workbook subgroup; stop without guessing")
        pool[identity] = mapping[value]
        sizes[mapping[value]] += 1
    if check_sizes and dict(sizes) != GROUPS:
        raise ValueError(
            "Workbook subgroup counts differ from the specified 4,011-post pool"
        )
    return (
        pool,
        weak,
        {
            "original_subgroups": dict(original),
            "group_mapping": mapping,
            "before_exclusions": dict(sizes),
        },
    )


def classify(metadata, members, assignments, policy):
    test_components = {
        r["identity_component_id"] for r in assignments if r["split"] == "test"
    }
    test_components |= {
        r["identity_component_id"] for r in members.values() if r["split"] == "test"
    }
    by_creator = {r["creator_id"]: r for r in assignments}
    allowed = set(policy["allowed_creator_ids"])
    blocked = set(policy.get("excluded_creator_ids", []))
    denied_posts = set(policy.get("excluded_post_ids", []))
    eligible = {}
    excluded = {}
    seen = set()
    for row in metadata:
        identity = row["post_id"]
        creator = row["creator_id"]
        reasons = []
        if identity in seen:
            raise ValueError("Duplicate database metadata post ID")
        seen.add(identity)
        frozen = members.get(identity) or by_creator.get(creator)
        if frozen and frozen.get("creator_id") != creator:
            raise ValueError("Frozen creator identity conflicts with database")
        if frozen and (
            frozen["split"] == "test"
            or frozen["identity_component_id"] in test_components
        ):
            reasons.append("internal_test_identity_component")
        if row.get("role") != "pool":
            reasons.append(
                "protected_or_external_source_role:" + str(row.get("role") or "unknown")
            )
        if row.get("record_role") not in (None, "", "pool"):
            reasons.append("protected_or_quarantine_record_role:" + row["record_role"])
        if creator in blocked:
            reasons.append("phase3_excluded_creator_identity")
        if creator not in allowed:
            reasons.append("creator_not_in_phase3_allowlist")
        if identity in members and members[identity].get("reason"):
            reasons.append("frozen_quarantine:" + members[identity]["reason"])
        if identity in denied_posts:
            reasons.append("phase3_excluded_post")
        if not frozen:
            reasons.append("no_frozen_creator_split")
        elif frozen["split"] not in ("train", "validation", "test"):
            raise ValueError("Unexpected frozen split; no split is guessed")
        if row.get("platform") not in ("INSTAGRAM", "YOUTUBE"):
            reasons.append("unsupported_or_missing_platform")
        if reasons:
            excluded[identity] = reasons
        else:
            eligible[identity] = dict(
                row, split="val" if frozen["split"] == "validation" else "train"
            )
    return eligible, excluded


def select(eligible, excluded, pool, *, random_size=500):
    candidates = sorted(set(eligible) - set(pool))
    if len(candidates) < random_size:
        raise ValueError("Not enough eligible non-pool posts for uniform sampling")
    chosen = random.Random(RANDOM_SEED).sample(candidates, random_size)
    selected = {i: g for i, g in pool.items() if i in eligible}
    selected.update(dict.fromkeys(chosen, "5_random"))
    reason_counts = Counter()
    primary = Counter()
    by_group = defaultdict(Counter)
    for identity, group in pool.items():
        if identity in eligible:
            continue
        reasons = excluded.get(identity, ["pool_post_absent_from_authorised_sources"])
        reason_counts.update(reasons)
        primary[reasons[0]] += 1
        by_group[group].update(reasons)
    return selected, {
        "random_eligible_population_size": len(candidates),
        "random_population_ids": candidates,
        "group_sizes_after_exclusions": dict(Counter(selected.values())),
        "pool_exclusions_primary": dict(primary),
        "pool_exclusions_overlapping": dict(reason_counts),
        "pool_exclusions_by_group": {g: dict(c) for g, c in by_group.items()},
    }


def shuffle_rows(rows):
    result = list(rows)
    random.Random(ORDER_SEED).shuffle(result)
    return result
