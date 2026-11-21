"""Explicit Phase3-only read transactions; no source DB, application settings or writes."""

import json
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

import sqlalchemy as sa
from app.core.content_schema import CONTENT_HEAD
from app.core.output01_inputs import source_input_hash
from app.core.output01_shadow_config import DEV_ROOT, guard_database

SOURCE_DEFINITION = (
    "No non-empty metrics_json.content_category or content_categories on any post "
    "of this creator in the allowed local Phase3 copy. YouTube category_id is a "
    "platform category, not a BrandBridge annotation, and is not used."
)
# Conservative about malformed metadata: it must not qualify a creator as unlabelled.
ASSIGNED = """(
 NULLIF(btrim(COALESCE(i.metrics_json->>'content_category','')),'') IS NOT NULL
 OR CASE jsonb_typeof(i.metrics_json->'content_categories')
 WHEN 'array' THEN EXISTS (
   SELECT 1 FROM jsonb_array_elements(i.metrics_json->'content_categories') v
   WHERE CASE jsonb_typeof(v) WHEN 'null' THEN false
     WHEN 'string' THEN NULLIF(btrim(v#>>'{}'),'') IS NOT NULL ELSE true END)
 WHEN 'null' THEN false
 ELSE NULLIF(btrim(COALESCE(i.metrics_json->>'content_categories','')),'') IS NOT NULL END
)"""
METADATA = (
    """
 SELECT c.id,c.display_name,count(i.id) AS post_count,
 count(*) FILTER(WHERE """
    + ASSIGNED
    + """) AS source_categorised_posts,
 bool_or(i.id=ANY(CAST(:excluded AS uuid[])) OR
     COALESCE(i.metrics_json->>'output01_shadow_role','pool')<>'pool') AS denied,
 array_remove(array_agg(DISTINCT a.platform),NULL) AS platforms,
 array_remove(array_agg(DISTINCT a.handle),NULL) AS handles
 FROM creator_profiles c JOIN creator_content_items i ON i.creator_id=c.id
 LEFT JOIN social_accounts a ON a.id=i.social_account_id
 WHERE c.id=ANY(CAST(:creators AS uuid[]))
 AND (CAST(:creator AS uuid) IS NULL OR c.id=CAST(:creator AS uuid))
 GROUP BY c.id,c.display_name ORDER BY lower(COALESCE(c.display_name,'')),c.id
"""
)


class NotAllowed(ValueError):
    pass


class ReadRepository:
    def __init__(self, url, policy_path=DEV_ROOT / "exclusion_policy.json"):
        guard_database(url)
        self.engine = sa.create_engine(url, hide_parameters=True)
        self.policy_path = Path(policy_path)

    def policy(self):
        p = json.loads(self.policy_path.read_text())
        return {
            "creators": set(p["allowed_creator_ids"])
            - set(p.get("excluded_creator_ids", [])),
            "excluded": set(p.get("excluded_post_ids", [])),
        }

    @contextmanager
    def read(self):
        with self.engine.connect() as c:
            c.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
            )
            if c.scalar(sa.text("SHOW transaction_read_only")) != "on":
                raise RuntimeError("Read-only connection could not be established")
            try:
                yield c
            finally:
                c.rollback()

    def validate(self, version):
        with self.read() as c:
            if (
                c.scalar(sa.text("SELECT current_database()"))
                != "bb_output01_phase3_dev"
            ):
                raise RuntimeError("Wrong local database")
            if (
                c.scalar(sa.text("SELECT version_num FROM alembic_version")) != CONTENT_HEAD
            ):
                raise RuntimeError(
                    "Expected local schema " + CONTENT_HEAD + "; no migration is performed"
                )
            if (
                c.scalar(
                    sa.text(
                        "SELECT count(*) FROM content_model_versions WHERE model_version=:v"
                    ),
                    {"v": version},
                )
                != 1
            ):
                raise RuntimeError(
                    "Frozen A+C model is not registered in this local copy"
                )

    def _metadata(self, c, policy, creator=None):
        params = {
            "creators": [UUID(i) for i in sorted(policy["creators"])],
            "excluded": [UUID(i) for i in sorted(policy["excluded"])],
            "creator": creator,
        }
        return [
            dict(r)
            for r in c.execute(sa.text(METADATA), params).mappings()
            if not r["denied"]
        ]

    def list_creators(self, mode="all", q="", limit=50):
        if mode not in ("all", "uncategorised") or not 1 <= limit <= 5000:
            raise ValueError("Choose all/uncategorised and a limit from 1 to 5000")
        policy = self.policy()
        with self.read() as c:
            rows = self._metadata(c, policy)
        if mode == "uncategorised":
            rows = [r for r in rows if not r["source_categorised_posts"]]
        available = len(rows)
        query = q.strip().casefold().removeprefix("@")
        matches = [
            r
            for r in rows
            if query
            in " ".join(
                [str(r["id"]), r["display_name"] or "", *(r["handles"] or [])]
            ).casefold()
        ]

        def display(row):
            return {
                "id": str(row["id"]),
                "name": row["display_name"]
                or next(iter(row["handles"] or []), str(row["id"])[:8]),
                "handles": row["handles"],
                "platforms": row["platforms"],
                "post_count": row["post_count"],
                "source_categorised_posts": row["source_categorised_posts"],
            }

        return {
            "creators": [display(r) for r in matches[:limit]],
            "total_available": available,
            "match_count": len(matches),
            "source_category_definition": SOURCE_DEFINITION,
        }

    def creator(self, creator, version, *, uncategorised=False):
        creator = str(UUID(creator))
        policy = self.policy()
        if creator not in policy["creators"]:
            raise NotAllowed("Creator is outside the Phase3 allowlist")
        with self.read() as c:
            metadata = self._metadata(c, policy, creator)
            if not metadata:
                raise NotAllowed("Creator is missing or has an excluded post/role")
            info = metadata[0]
            if uncategorised and info["source_categorised_posts"]:
                raise NotAllowed(
                    "This creator has source categories and is not an unlabelled creator"
                )
            # Text is fetched only after creator and whole-creator role checks above.
            posts = list(
                c.execute(
                    sa.text("""SELECT i.id,i.caption,i.metrics_json,a.platform
                FROM creator_content_items i LEFT JOIN social_accounts a ON a.id=i.social_account_id
                WHERE i.creator_id=CAST(:creator AS uuid) ORDER BY i.published_at NULLS LAST,i.id"""),
                    {"creator": creator},
                ).mappings()
            )
            predictions = list(
                c.execute(
                    sa.text("""SELECT p.*, encode(p.input_sha256,'hex') AS input_hash,
                p.editorial_formats AS editorial_format, m.model_version
                FROM content_item_predictions p
                JOIN content_model_versions m ON m.id=p.model_version_id
                JOIN creator_content_items i ON i.id=p.content_item_id
                WHERE i.creator_id=CAST(:creator AS uuid) AND m.model_version=:version"""),
                    {"creator": creator, "version": version},
                ).mappings()
            )
            by_hash = {
                (str(p["content_item_id"]), p["input_hash"]): dict(p)
                for p in predictions
            }
            # Corpus vectors live only in the local research schema.
            has_research = c.scalar(
                sa.text("SELECT to_regclass('research.content_item_embeddings') IS NOT NULL")
            )
            embeddings = (
                list(
                    c.execute(
                        sa.text("""SELECT e.content_item_id::text,
                encode(e.input_sha256,'hex') AS input_hash, e.embedding::text
                FROM research.content_item_embeddings e
                JOIN content_model_versions m ON m.id=e.model_version_id
                JOIN creator_content_items i ON i.id=e.content_item_id
                WHERE i.creator_id=CAST(:creator AS uuid) AND m.model_version=:version"""),
                        {"creator": creator, "version": version},
                    ).mappings()
                )
                if has_research
                else []
            )
            vectors = {
                (r["content_item_id"], r["input_hash"]): r["embedding"]
                for r in embeddings
            }
            rows = []
            for post in posts:
                identity = str(post["id"])
                h = source_input_hash(post["caption"], post["metrics_json"])
                p = by_hash.get((identity, h))
                rows.append(
                    {
                        "post_id": identity,
                        "caption": post["caption"],
                        "stored_hashtags": (post["metrics_json"] or {}).get("hashtags"),
                        "platform": post["platform"],
                        "prediction_record": p,
                        "_embedding": json.loads(vectors[(identity, h)])
                        if (identity, h) in vectors
                        else None,
                        "status": "stored" if p else "pending",
                    }
                )
        return {
            "creator": {
                "id": creator,
                "name": info["display_name"] or creator[:8],
                "handles": info["handles"],
                "platforms": info["platforms"],
                "post_count": info["post_count"],
                "source_categorised_posts": info["source_categorised_posts"],
            },
            "rows": rows,
            "unlabelled_creator": not bool(info["source_categorised_posts"]),
        }

    def close(self):
        self.engine.dispose()
