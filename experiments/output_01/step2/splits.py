"""Fixed seed category-balanced greedy split and immutable future inheritance."""

from collections import Counter, defaultdict

from experiments.output_01.step2.preprocessing import sha

SPLITS = ("train", "validation", "test")


def assign(rows, policy, seed):
    groups = defaultdict(Counter)
    for r in rows:
        if r["component"]:
            groups[r["component"]]["size"] += 1
            groups[r["component"]][r["category_id"]] += 1
    total = sum((g for g in groups.values()), Counter())
    largest = max((g["size"] for g in groups.values()), default=0)
    diagnostic = {
        "components": len(groups),
        "largest_component_posts": largest,
        "largest_component_fraction": largest / max(total["size"], 1),
    }
    if (
        len(groups) < 3
        or largest > total["size"] * policy["maximum_component_fraction"]
    ):
        return {}, {
            **diagnostic,
            "blocked": True,
            "reason": "duplicate_policy_decision_required",
        }
    totals = {s: Counter() for s in SPLITS}
    mapping = {}
    keys = sorted(
        groups,
        key=lambda c: (
            -sum(n / max(total[k], 1) for k, n in groups[c].items() if k != "size"),
            -groups[c]["size"],
            sha(f"{seed}:{c}"),
        ),
    )
    ratios = policy["ratios"]

    def delta(s, g):
        return sum(
            (0.2 if k == "size" else 1)
            * (
                (totals[s][k] + v - ratios[s] * total[k]) ** 2
                - (totals[s][k] - ratios[s] * total[k]) ** 2
            )
            / max(total[k], 1)
            for k, v in g.items()
        )

    for index, c in enumerate(keys):
        empty = [s for s in SPLITS if s not in mapping.values()]
        candidates = empty if len(keys) - index == len(empty) else SPLITS
        s = min(candidates, key=lambda s: (delta(s, groups[c]), sha(f"{seed}:{c}:{s}")))
        mapping[c] = s
        totals[s].update(groups[c])
    return mapping, {
        **diagnostic,
        "blocked": False,
        "posts": {s: totals[s]["size"] for s in SPLITS},
        "algorithm": "category_normalized_squared_error_greedy_v1; rarity,size,sha256(seed,id) ordering; fixed single pass",
    }


def inherit(assignments, creators, links=()):
    """A future snapshot only: unknown creators require a new version/policy."""
    old = {}
    for creator, split in assignments:
        if creator in old and old[creator] != split:
            raise ValueError("contradictory existing assignments")
        old[creator] = split
    conflicts = [
        {"creators": list(link), "splits": sorted({old[c] for c in link if c in old})}
        for link in links
        if len({old[c] for c in link if c in old}) > 1
    ]
    return {c: old.get(c) for c in creators}, {
        "cross_split_links": conflicts,
        "new_creators_require_new_version": sorted(c for c in creators if c not in old),
    }
