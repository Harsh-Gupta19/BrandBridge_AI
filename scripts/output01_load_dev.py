"""Explicit frozen-v2 READ ONLY -> new local dev copy, before any caption inference."""

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from app.core.output01_shadow_config import DEV_ROOT, dev_url
from app.models import CreatorContentItem, CreatorProfile, SocialAccount, User
from sqlalchemy.dialects.postgresql import insert

FROZEN = ROOT / ".local/output_01/step2/snapshot_20261118T131611050618Z"
SOURCE_ENV = Path(
    "/Users/mohitgupta1989/local_projects/Docker_Data_Final_01/Docker_Image_Data/brandbridge_share_v2/.env.freeze"
)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source_connection():
    import psycopg
    from psycopg.rows import dict_row

    secret = {}
    for line in SOURCE_ENV.read_text().splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            secret[k.strip()] = v.strip().strip("\"'")
    c = psycopg.connect(
        host="127.0.0.1",
        port=5435,
        user="trainer",
        password=secret["TRAINER_PASSWORD"],
        dbname="brandbridge",
        connect_timeout=5,
        row_factory=dict_row,
    )
    c.execute("BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    if (
        c.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"]
        != "on"
    ):
        raise ValueError("Read-only source guard failed")
    return c


def exclusion_policy(profiles, accounts, membership, components, posts):
    parent = {str(p["id"]): str(p["id"]) for p in profiles}

    def find(x):
        if parent[x] != x:
            parent[x] = find(parent[x])
        return parent[x]

    def union(a, b):
        if a in parent and b in parent:
            parent[find(a)] = find(b)

    grouped = defaultdict(list)
    for p in profiles:
        grouped[("user", str(p["user_id"]))].append(str(p["id"]))
    for a in accounts:
        if a["external_account_id"] is not None:
            grouped[("account", a["platform"], a["external_account_id"])].append(
                str(a["profile_id"])
            )
    for r in components:
        grouped[("component", r["identity_component_id"])].append(r["creator_id"])
    for values in grouped.values():
        for value in values[1:]:
            union(values[0], value)
    blocked = defaultdict(set)
    for p in profiles:
        if p["role"] != "pool":
            blocked[find(str(p["id"]))].add(
                "source_role_" + str(p["role"] or "unknown")
            )
    for r in components:
        if r["split"] == "test" and r["creator_id"] in parent:
            blocked[find(r["creator_id"])].add("internal_test_identity_component")
    quarantined = {r["post_id"] for r in membership if r.get("reason")}
    roles = {str(p["id"]): p["role"] for p in profiles}
    account_by_id = {str(a["id"]): a for a in accounts}
    allowed = []
    excluded = Counter()
    overlaps = Counter()
    gaps = Counter()
    for post in posts:
        creator = str(post["creator_id"])
        pid = str(post["id"])
        reasons = (
            set(blocked.get(find(creator), set()))
            if creator in parent
            else {"missing_creator"}
        )
        if pid in quarantined:
            reasons.add("recorded_quarantine_or_gate")
        account = account_by_id.get(str(post["social_account_id"]))
        if account is None:
            reasons.add("unmapped_social_account")
            gaps["unmapped_social_account"] += 1
        elif account["platform"] not in ("INSTAGRAM", "YOUTUBE"):
            reasons.add("unsupported_platform")
        if reasons:
            excluded[min(reasons)] += 1
            overlaps.update(reasons)
        else:
            allowed.append(pid)
    allowed_set = set(allowed)
    return {
        "allowed_post_ids": allowed,
        "allowed_creator_ids": sorted(
            {str(p["creator_id"]) for p in posts if str(p["id"]) in allowed_set}
        ),
        "excluded_post_ids": sorted({str(p["id"]) for p in posts} - set(allowed)),
        "excluded_creator_ids": sorted(c for c in parent if find(c) in blocked),
        "exclusions_primary": dict(excluded),
        "exclusions_overlapping": dict(overlaps),
        "mapping_gaps": dict(gaps),
        "source_roles": dict(Counter(roles.values())),
    }


def load(database_url):
    target = sa.create_engine(dev_url(database_url))
    DEV_ROOT.mkdir(parents=True, exist_ok=True)
    membership = list(csv.DictReader((FROZEN / "membership.csv").open()))
    components = list(
        csv.DictReader((FROZEN / "creator_component_assignments.csv").open())
    )
    # All reads before the allowlist query are identity/split metadata only, never Test captions.
    with source_connection() as source:
        profiles = source.execute(
            "SELECT c.id,c.user_id,r.role FROM public.creator_profiles c LEFT JOIN splits.creator_role r ON r.creator_id=c.id"
        ).fetchall()
        accounts = source.execute(
            "SELECT id,profile_id,platform,external_account_id FROM public.social_accounts WHERE profile_kind='CREATOR'"
        ).fetchall()
        posts = source.execute(
            "SELECT id,creator_id,social_account_id FROM public.creator_content_items"
        ).fetchall()
        policy = exclusion_policy(profiles, accounts, membership, components, posts)
        if policy["mapping_gaps"]:
            raise ValueError(
                "Source mapping gaps; stop without forcing conversion: "
                + str(policy["mapping_gaps"])
            )
        ids = policy["allowed_post_ids"]
        creators = policy["allowed_creator_ids"]
        identity = {
            "source": "freeze_v2 localhost5435/brandbridge;trainer",
            "server_version": source.execute("SHOW server_version").fetchone()[
                "server_version"
            ],
            "transaction_read_only": "on",
            "snapshot": source.execute(
                "SELECT txid_current_snapshot()::text AS snapshot"
            ).fetchone()["snapshot"],
            "metadata_sha256": hashlib.sha256(
                json.dumps(
                    [
                        [
                            str(p["id"]),
                            str(p["creator_id"]),
                            str(p["social_account_id"]),
                        ]
                        for p in posts
                    ],
                    sort_keys=True,
                ).encode()
            ).hexdigest(),
            "membership_sha256": digest(FROZEN / "membership.csv"),
            "components_sha256": digest(FROZEN / "creator_component_assignments.csv"),
            "source_posts": len(posts),
        }
        with target.begin() as c:
            tables = c.scalar(
                sa.text(
                    "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'"
                )
            )
            if tables:
                raise ValueError(
                    "New dedicated dev database must be empty for initial load; no existing DB is migrated"
                )
            cfg = Config()
            cfg.set_main_option("script_location", str(ROOT / "backend/alembic"))
            cfg.attributes["connection"] = c
            command.upgrade(cfg, "head")
            for offset in range(0, len(creators), 1000):
                selected = source.execute(
                    "SELECT id,user_id,display_name,categories,content_formats,data_provenance FROM public.creator_profiles WHERE id=ANY(%s::uuid[])",
                    (creators[offset : offset + 1000],),
                ).fetchall()
                users = {
                    str(p["user_id"]): {
                        "id": p["user_id"],
                        "email": "shadow-" + str(p["user_id"]) + "@example.invalid",
                        "hashed_password": "!shadow-no-login",
                        "is_active": False,
                        "status": "INACTIVE",
                    }
                    for p in selected
                }
                if users:
                    c.execute(
                        insert(User).on_conflict_do_nothing(index_elements=["id"]),
                        list(users.values()),
                    )
                if selected:
                    c.execute(
                        insert(CreatorProfile).on_conflict_do_nothing(
                            index_elements=["id"]
                        ),
                        [dict(p) for p in selected],
                    )
            selected_accounts = source.execute(
                "SELECT id,profile_id,profile_kind,platform,external_account_id,handle,data_provenance FROM public.social_accounts WHERE profile_kind='CREATOR' AND profile_id=ANY(%s::uuid[])",
                (creators,),
            ).fetchall()
            for offset in range(0, len(selected_accounts), 1000):
                c.execute(
                    insert(SocialAccount),
                    [dict(x) for x in selected_accounts[offset : offset + 1000]],
                )
            counts = Counter()
            provenance = Counter()
            source_hash = hashlib.sha256()
            for offset in range(0, len(ids), 500):
                # Caption access occurs ONLY here, after both source-role and full identity exclusions.
                rows = source.execute(
                    "SELECT * FROM public.creator_content_items WHERE id=ANY(%s::uuid[]) ORDER BY id",
                    (ids[offset : offset + 500],),
                ).fetchall()
                if rows:
                    c.execute(insert(CreatorContentItem), [dict(r) for r in rows])
                account_map = {str(a["id"]): a for a in selected_accounts}
                for row in rows:
                    counts[account_map[str(row["social_account_id"])]["platform"]] += 1
                    provenance[row["data_provenance"]] += 1
                    source_hash.update(
                        json.dumps(dict(row), sort_keys=True, default=str).encode()
                    )
                if offset % 10000 == 0:
                    print(
                        json.dumps(
                            {"loaded": min(offset + 500, len(ids)), "total": len(ids)}
                        ),
                        flush=True,
                    )
        policy["identity"] = identity
        policy["policy_version"] = "phase3_pool_only_identity_isolated_v1"
        policy["metadata_only_source_scan"] = True
        (DEV_ROOT / "exclusion_policy.json").write_text(
            json.dumps(policy, indent=2) + "\n"
        )
        report = {
            "source_identity": identity,
            "loaded_posts": sum(counts.values()),
            "platform_counts": dict(counts),
            "creators": len(creators),
            "accounts": len(selected_accounts),
            "exclusions_primary": policy["exclusions_primary"],
            "exclusions_overlapping": policy["exclusions_overlapping"],
            "excluded_total": len(policy["excluded_post_ids"]),
            "provenance_counts": dict(provenance),
            "loaded_data_sha256": source_hash.hexdigest(),
            "source_credentials_copied": False,
            "local_login_accounts": "disabled synthetic identifiers; no source email/password/OAuth tokens copied",
            "head": "0015_output01_input_revisions",
            "test_captions_loaded": False,
            "external_unseen_accessed": False,
        }
        (DEV_ROOT / "load_report.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
        source.rollback()
    target.dispose()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--database-url", required=True)
    a = p.parse_args()
    load(a.database_url)
