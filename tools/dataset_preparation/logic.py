"""Pure deterministic grouping, statistics and approximate multilabel allocation."""

import math
import random
import unicodedata
from collections import Counter, defaultdict

from tools.caption_classifier import core
from tools.caption_classifier.datasets import normalize_posts

ALGORITHM = "connected-greedy-multilabel-v1"
PARTITIONS = ("train", "development", "test")


def normalized_caption(text):
    # Deliberately preserve case, punctuation, emoji and accents. Only canonical
    # Unicode equivalence and whitespace are collapsed; originals are never edited.
    return " ".join(unicodedata.normalize("NFC", text).split())


def creators(post):
    values = [post.get("creator_id")]
    for key in ("creator_ids", "collaborative_creator_ids"):
        other = post.get(key, [])
        if not isinstance(other, list):
            raise ValueError(f"{post['post_id']}: {key} must be a list of creator IDs")
        values.extend(other)
    return sorted({str(x).strip() for x in values if x is not None and str(x).strip()})


def groups(posts):
    parent = {p["post_id"]: p["post_id"] for p in posts}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        a, b = find(a), find(b)
        parent[max(a, b)] = min(a, b)

    seen = {}
    missing = []
    exact = Counter()
    normalized = Counter()
    shared = Counter()
    for p in sorted(posts, key=lambda p: p["post_id"]):
        pid = p["post_id"]
        ids = creators(p)
        if not ids:
            missing.append(pid)
        keys = [("creator", c) for c in ids]
        # A shared platform post may have creator-specific captions. Preserve its
        # canonical association even when those strings differ or are blank.
        if p.get("external_content_id") and p.get("platform"):
            keys.append(("platform_post", str(p["platform"]), str(p["external_content_id"])))
            shared[(str(p["platform"]), str(p["external_content_id"]))] += 1
        text = normalized_caption(p["caption"])
        if text:
            exact[p["caption"]] += 1
            normalized[text] += 1
            keys += [("caption", text)]
        for key in keys:
            if key in seen:
                union(pid, seen[key])
            else:
                seen[key] = pid
    grouped = defaultdict(list)
    for pid in sorted(parent):
        grouped[find(pid)].append(pid)
    result = {core.digest(ids): ids for ids in grouped.values()}
    return result, {
        "missing_creator_ids": missing,
        "exact_duplicate_sets": sum(v > 1 for v in exact.values()),
        "exact_duplicate_extra_rows": sum(v - 1 for v in exact.values()),
        "normalized_duplicate_sets": sum(v > 1 for v in normalized.values()),
        "normalized_duplicate_extra_rows": sum(v - 1 for v in normalized.values()),
        "shared_platform_post_sets": sum(v > 1 for v in shared.values()),
    }


def validate_sources(data):
    posts = normalize_posts(data["dataset"])
    if (
        core.digest(sorted((p["post_id"], p["caption_sha256"]) for p in posts))
        != data["dataset"]["dataset_hash"]
    ):
        raise ValueError("Dataset content hash mismatch")
    by_id = {p["post_id"]: p for p in posts}
    seen = set()
    for ref in data["labels"]:
        key = ref["post_id"], ref["dimension"]
        if key in seen or ref["post_id"] not in by_id:
            raise ValueError("Duplicate reference or unknown reference post")
        seen.add(key)
        if ref["caption_sha256"] != by_id[ref["post_id"]]["caption_sha256"]:
            raise ValueError("Reference caption hash mismatch")
        if (
            ref["dimension"] not in core.DESCRIPTIONS
            or not ref["labels"]
            or any(label not in core.DESCRIPTIONS[ref["dimension"]] for label in ref["labels"])
        ):
            raise ValueError("Unsupported or unresolved reference labels")
    return posts


def fingerprint(data):
    return core.digest(data)


def statistics(posts, labels, grouping):
    ids = {p["post_id"] for p in posts}
    n = len(posts)
    selected = [r for r in labels if r["post_id"] in ids]
    group_for = {pid: gid for gid, members in grouping.items() for pid in members}
    creator_counts = Counter(c for p in posts for c in creators(p))
    result = {
        "captions": n,
        "creators": len(creator_counts),
        "captions_per_creator": dict(sorted(creator_counts.items())),
        "blank_captions": sum(not p["caption"].strip() for p in posts),
        "dimensions": {},
    }
    for dim, catalogue in core.DESCRIPTIONS.items():
        refs = [r for r in selected if r["dimension"] == dim]
        counts = Counter(label for r in refs for label in r["labels"])
        assignments = sum(counts.values())
        origins = Counter()
        combinations = Counter()
        details = {}
        for r in refs:
            source = {p.get("origin", "unknown") for p in r["provenance"]}
            origin = (
                "human independent"
                if source == {"human independent"}
                else "AI-assisted"
                if "AI-assisted" in source
                else "unknown"
            )
            origins[origin] += 1
            combinations["; ".join(sorted(r["labels"]))] += 1
        for label in catalogue:
            positive = {r["post_id"] for r in refs if label in r["labels"]}
            support_creators = {c for p in posts if p["post_id"] in positive for c in creators(p)}
            support_groups = {group_for[pid] for pid in positive}
            details[label] = {
                "positive_captions": counts[label],
                "caption_percent": 100 * counts[label] / n if n else 0,
                "assignment_percent": 100 * counts[label] / assignments if assignments else 0,
                "creators": len(support_creators),
                "groups": len(support_groups),
                "rare": len(support_groups) < 3,
            }
        result["dimensions"][dim] = {
            "covered": len(refs),
            "unavailable": n - len(refs),
            "coverage_percent": 100 * len(refs) / n if n else 0,
            "origins": {k: origins[k] for k in ("human independent", "AI-assisted", "unknown")},
            "labels": details,
            "combinations": dict(combinations.most_common(20)),
        }
    return result


def overview(data):
    posts = validate_sources(data)
    grouping, diagnostics = groups(posts)
    stats = statistics(posts, data["labels"], grouping)
    reviews = data["reference"]["source_reviews"]
    known = defaultdict(set)
    for r in reviews:
        known[r.get("post_id")].add(r.get("assessability", "unknown"))
    stats.update(diagnostics)
    stats["known_unusable_captions"] = sum("Missing/unusable" in known[p["post_id"]] for p in posts)
    stats["reference_exclusions"] = data["reference"]["coverage"]
    from tools.caption_classifier.datasets import reference_candidates

    review_by_post = defaultdict(list)
    for r in reviews:
        review_by_post[r.get("post_id")].append(r)
    available = {(r["post_id"], r["dimension"]) for r in data["labels"]}
    options = data["reference"]["options"]
    exclusions = []
    for post in posts:
        absent = [dim for dim in core.DESCRIPTIONS if (post["post_id"], dim) not in available]
        if absent:
            _, coverage = reference_candidates(
                {"posts": [post]},
                review_by_post[post["post_id"]],
                options.get("reviewer", ""),
                options.get("independent_only", True),
                options.get("review_mode"),
            )
            exclusions.append(
                {
                    "post_id": post["post_id"],
                    "dimensions": {
                        dim: coverage[dim]["excluded_reasons"] or {"not_in_frozen_reference": 1}
                        for dim in absent
                    },
                }
            )
    stats["reference_exclusions_by_post"] = exclusions
    review_origins = Counter(
        r.get("annotation_origin")
        if r.get("annotation_origin") in ("human independent", "AI-assisted")
        else "unknown"
        for r in reviews
    )
    stats["source_review_origin_counts"] = {
        k: review_origins[k] for k in ("human independent", "AI-assisted", "unknown")
    }
    stats["captions_without_source_reviews"] = sum(p["post_id"] not in known for p in posts)
    stats["groups"] = len(grouping)
    stats["largest_groups"] = sorted(
        ({"group_id": g, "captions": len(v)} for g, v in grouping.items()),
        key=lambda g: (-g["captions"], g["group_id"]),
    )[:20]
    return stats


def validate_membership(data, membership, group_ids):
    posts = validate_sources(data)
    grouping, diagnostics = groups(posts)
    if diagnostics["missing_creator_ids"]:
        raise ValueError(
            "Missing creator identities: " + ", ".join(diagnostics["missing_creator_ids"][:20])
        )
    expected = {p["post_id"] for p in posts}
    if set(membership) != expected or any(v not in PARTITIONS for v in membership.values()):
        raise ValueError("Membership must assign every caption exactly once")
    canonical = {pid: g for g, ids in grouping.items() for pid in ids}
    if group_ids != canonical:
        raise ValueError("Grouping IDs differ from source identities")
    if set(membership.values()) != set(PARTITIONS):
        raise ValueError("Three nonempty splits are required")
    for members in grouping.values():
        if len({membership[pid] for pid in members}) != 1:
            raise ValueError("Creator or duplicate overlap across partitions")
    return {"exactly_once": True, "nonempty": True, "creator_overlap": 0, "duplicate_overlap": 0}


def preview(data, ratios=(0.7, 0.15, 0.15), seed=42):
    ratios = [float(x) for x in ratios]
    if (
        len(ratios) != 3
        or any(not math.isfinite(x) or x <= 0 for x in ratios)
        or abs(sum(ratios) - 1) > 1e-8
    ):
        raise ValueError("Three positive ratios must sum to 1")
    posts = validate_sources(data)
    grouping, diag = groups(posts)
    overall = overview(data)
    base = {
        "fingerprint": fingerprint(data),
        "settings": {"ratios": ratios, "seed": int(seed), "algorithm": ALGORITHM},
        "overview": overall,
        "warnings": [],
        "feasible": False,
    }
    if diag["missing_creator_ids"]:
        base["warnings"].append(
            "Provide real creator IDs for: " + ", ".join(diag["missing_creator_ids"][:20])
        )
        return base
    if len(grouping) < 3:
        base["warnings"].append(
            f"Only {len(grouping)} connected groups; three nonempty partitions are impossible."
        )
        return base
    by_post = defaultdict(Counter)
    for p in posts:
        by_post[p["post_id"]]["captions"] = 1
    for r in data["labels"]:
        features = by_post[r["post_id"]]
        dim = r["dimension"]
        features["coverage:" + dim] += 1
        for label in r["labels"]:
            features[dim + ":" + label] += 1
        features["combination:" + dim + ":" + "|".join(sorted(r["labels"]))] += 1
    vectors = {g: sum((by_post[p] for p in ids), Counter()) for g, ids in grouping.items()}
    totals = sum(vectors.values(), Counter())
    rng = random.Random(int(seed))
    tie = {g: rng.random() for g in sorted(grouping)}
    order = sorted(
        grouping,
        key=lambda g: (
            -len(grouping[g]),
            -sum(v / totals[k] for k, v in vectors[g].items()),
            tie[g],
            g,
        ),
    )
    allocated = [Counter(), Counter(), Counter()]
    counts = [0, 0, 0]
    membership = {}
    group_ids = {}

    def cost(i, vec):
        # Global squared error weighted by feature prevalence, with caption count
        # weighted separately. This is a heuristic, not exact stratification.
        return sum(
            (4 if k == "captions" else 0.25 if k.startswith("combination:") else 1)
            * (
                ((allocated[i][k] + v) - totals[k] * ratios[i]) ** 2
                - (allocated[i][k] - totals[k] * ratios[i]) ** 2
            )
            / max(totals[k], 1)
            for k, v in vec.items()
        )

    for index, g in enumerate(order):
        empty = [i for i, c in enumerate(counts) if c == 0]
        options = empty if len(order) - index == len(empty) else list(range(3))
        chosen = min(options, key=lambda i: (cost(i, vectors[g]), i))
        allocated[chosen].update(vectors[g])
        counts[chosen] += 1
        for pid in grouping[g]:
            membership[pid] = PARTITIONS[chosen]
            group_ids[pid] = g
    validation = validate_membership(data, membership, group_ids)
    partitions = {}
    for i, name in enumerate(PARTITIONS):
        rows = [p for p in posts if membership[p["post_id"]] == name]
        stats = statistics(rows, data["labels"], grouping)
        stats.update(
            target_ratio=ratios[i],
            actual_ratio=len(rows) / len(posts),
            deviation=len(rows) / len(posts) - ratios[i],
        )
        stats["target_captions"] = len(posts) * ratios[i]
        partition_ids = {p["post_id"] for p in rows}
        stats["largest_groups"] = sorted(
            (
                {"group_id": gid, "captions": len(members)}
                for gid, members in grouping.items()
                if members[0] in partition_ids
            ),
            key=lambda row: (-row["captions"], row["group_id"]),
        )[:20]
        assessability = defaultdict(set)
        for review in data["reference"]["source_reviews"]:
            if review.get("post_id") in partition_ids:
                assessability[review["post_id"]].add(review.get("assessability", "unknown"))
        stats["known_unusable_captions"] = sum(
            "Missing/unusable" in values for values in assessability.values()
        )
        missing_labels = []
        for dim, values in stats["dimensions"].items():
            values["target_covered"] = overall["dimensions"][dim]["covered"] * ratios[i]
            values["coverage_count_deviation"] = values["covered"] - values["target_covered"]
            for label, details in values["labels"].items():
                total_positive = overall["dimensions"][dim]["labels"][label]["positive_captions"]
                details["target_positive_captions"] = total_positive * ratios[i]
                details["positive_count_deviation"] = (
                    details["positive_captions"] - details["target_positive_captions"]
                )
                if total_positive and not details["positive_captions"]:
                    missing_labels.append(dim + ": " + label)
        stats["missing_positive_labels"] = missing_labels
        if missing_labels:
            base["warnings"].append(
                name + " has no positive examples for: " + "; ".join(missing_labels)
            )
        if abs(stats["deviation"]) > 0.05:
            base["warnings"].append(
                name + " caption ratio deviates by more than five percentage points; "
                "inspect indivisible groups."
            )
        partitions[name] = stats
    rare = [
        d + ": " + label
        for d, x in overall["dimensions"].items()
        for label, v in x["labels"].items()
        if v["positive_captions"] and v["rare"]
    ]
    if rare:
        base["warnings"].append(
            "Labels supported by fewer than three groups cannot occur in all splits: "
            + "; ".join(rare)
        )
    base.update(
        feasible=True,
        membership=membership,
        group_ids=group_ids,
        validation=validation,
        partitions=partitions,
    )
    return base
