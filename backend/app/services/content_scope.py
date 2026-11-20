"""Local new-creator admission against a pinned caption-free identity exclusion list."""

import hashlib
import json
import os
from pathlib import Path

from app.repositories.content_analysis_repo import ContentAnalysisRepository
from app.services.output01_shadow import ScopePolicy, load_policy


def account_key(platform, identity):
    return hashlib.sha256(
        (str(getattr(platform, "value", platform)) + ":" + str(identity)).encode()
    ).hexdigest()


def processing_policy(db):
    base = load_policy()
    if os.getenv("CONTENT_ALLOW_NEW_CREATORS", "false").lower() != "true":
        return base
    path = os.getenv("CONTENT_IDENTITY_EXCLUSIONS")
    expected = os.getenv("CONTENT_IDENTITY_EXCLUSIONS_SHA256")
    if not path or not expected:
        raise ValueError("Pinned protected identity metadata required for new creators")
    raw = Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Identity exclusion metadata mismatch")
    deny = json.loads(raw)
    if not base.excluded_creators.issubset(set(deny["creator_ids"])):
        raise ValueError("Incomplete identity exclusions")
    rows = ContentAnalysisRepository(db).identity_rows()
    blocked = set(deny["creator_ids"])
    candidates = set()
    for r in rows:
        if str(r.user_id) in deny["user_ids"] or (
            r.external_account_id
            and account_key(r.platform, r.external_account_id) in deny["account_hashes"]
        ):
            blocked.add(str(r.id))
        if (
            r.is_active
            and r.verified_by_oauth
            and r.external_account_id
            and str(getattr(r.platform, "value", r.platform)) in ("INSTAGRAM", "YOUTUBE")
        ):
            candidates.add(str(r.id))
    return ScopePolicy(
        {
            "allowed_creator_ids": sorted(base.creators | candidates),
            "excluded_creator_ids": sorted(base.excluded_creators | blocked),
            "excluded_post_ids": sorted(base.posts),
        }
    )
