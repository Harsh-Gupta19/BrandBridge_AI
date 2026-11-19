"""Text-verified hashes and identity components. Heuristic matches only flag."""

from collections import defaultdict

import regex

from experiments.output_01.step2.preprocessing import sha


class DSU:
    def __init__(self, keys):
        self.parent = {k: k for k in keys}

    def find(self, key):
        if self.parent[key] != key:
            self.parent[key] = self.find(self.parent[key])
        return self.parent[key]

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        self.parent[max(a, b)] = min(a, b)


def generic(text, policy):
    words = regex.findall(r"\p{L}[\p{L}\p{M}]*", text.lower())
    return (
        len(words) < policy["minimum_body_words"]
        or len(set(words)) < policy["minimum_distinct_words"]
    )


def components(rows, policy):
    creators = DSU({r["creator_id"] for r in rows if r["creator_id"]})
    posts = DSU(range(len(rows)))
    identities, accounts = defaultdict(set), defaultdict(set)
    for r in rows:
        if not r["creator_id"]:
            r["reasons"].append("unknown_creator")
            continue
        if r["identity_group"]:
            identities[r["identity_group"]].add(r["creator_id"])
        if r["account_id"]:
            accounts[r["account_id"]].add(r["creator_id"])
    bad_accounts = {a for a, c in accounts.items() if len(c) > 1}
    for r in rows:
        if r["account_id"] in bad_accounts:
            r["reasons"].append("inconsistent_account_creator")
    for group in identities.values():
        first = min(group)
        for c in group:
            creators.union(first, c)
    audit = []
    for kind in ("raw", "nfc", "conservative", "aggressive", "legacy_template"):
        buckets = defaultdict(list)
        for i, r in enumerate(rows):
            buckets[r["prep"][kind + "_hash"]].append(i)
        for hashed, indices in sorted(buckets.items()):
            if len(indices) < 2:
                continue
            texts = defaultdict(list)
            textkey = {"raw": "raw_caption", "nfc": "nfc_caption"}.get(
                kind, kind + "_text"
            )
            for i in indices:
                texts[rows[i]["prep"][textkey] or ""].append(i)
            for text, ix in texts.items():
                if len(ix) < 2:
                    continue
                verified = kind in ("raw", "nfc", "conservative") and not generic(
                    rows[ix[0]]["prep"]["identity_body"], policy
                )
                conflicts = []
                if verified:
                    for h in rows[ix[0]]["targets"]:
                        values = {
                            str(rows[i]["values"][h])
                            for i in ix
                            if rows[i]["targets"][h]["observed"]
                        }
                        if len(values) > 1:
                            conflicts.append(h)
                    first = ix[0]
                    for i in ix:
                        posts.union(first, i)
                        a, b = rows[first]["creator_id"], rows[i]["creator_id"]
                        if a and b:
                            creators.union(a, b)
                        if conflicts:
                            rows[i]["reasons"].append(
                                "duplicate_label_conflict:" + ",".join(conflicts)
                            )
                audit.append(
                    {
                        "kind": kind,
                        "hash": hashed,
                        "text_sha256": sha(text),
                        "posts": len(ix),
                        "creators": len({rows[i]["creator_id"] for i in ix}),
                        "verified_content": verified,
                        "generic_flag_only": not verified,
                        "hash_collision": len(texts) > 1,
                        "conflicting_heads": conflicts,
                        "post_ids": [rows[i]["post_id"] for i in ix],
                    }
                )
    groups = defaultdict(list)
    for c in creators.parent:
        groups[creators.find(c)].append(c)
    creator_map = {
        c: "component_" + sha("\n".join(sorted(cs)))[:24]
        for cs in groups.values()
        for c in cs
    }
    postgroups = defaultdict(list)
    for i in range(len(rows)):
        postgroups[posts.find(i)].append(i)
    for ix in postgroups.values():
        cluster = (
            "duplicate_" + sha("\n".join(sorted(rows[i]["post_id"] for i in ix)))[:24]
            if len(ix) > 1
            else None
        )
        for i in ix:
            rows[i]["duplicate_cluster_id"] = cluster
            rows[i]["component"] = creator_map.get(rows[i]["creator_id"])
            rows[i]["reasons"] = sorted(set(rows[i]["reasons"]))
    return creator_map, audit, sorted(bad_accounts)
