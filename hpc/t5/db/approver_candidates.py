"""Approver candidates on a T5 throwaway (read-only transaction): accounts whose email, creator
display name or brand contact name matches manjusha / harsh / harshit / mayank, or that hold the
ADMIN role. Prints masked emails only (first 2 letters + *** + @domain), the roles, what matched
(never the name itself) and the total user count. Every other user is left out.

    DATABASE_URL=... backend/.venv/Scripts/python hpc/t5/db/approver_candidates.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from guard import assert_safe_db, describe

PATTERN = "(manjusha|harsh|mayank)"  # 'harsh' also covers 'harshit'

SQL = f"""
SELECT u.email,
       coalesce(string_agg(DISTINCT r.role::text, ',' ORDER BY r.role::text), '') AS roles,
       u.email ~* '{PATTERN}'                             AS on_email,
       coalesce(bool_or(c.display_name ~* '{PATTERN}'), false) AS on_creator_name,
       coalesce(bool_or(b.contact_name ~* '{PATTERN}'), false) AS on_brand_contact,
       coalesce(bool_or(r.role::text = 'ADMIN'), false)        AS on_admin
FROM users u
LEFT JOIN user_roles r ON r.user_id = u.id
LEFT JOIN creator_profiles c ON c.user_id = u.id
LEFT JOIN brand_profiles b ON b.user_id = u.id
GROUP BY u.id, u.email
HAVING u.email ~* '{PATTERN}'
    OR bool_or(c.display_name ~* '{PATTERN}')
    OR bool_or(b.contact_name ~* '{PATTERN}')
    OR bool_or(r.role::text = 'ADMIN')
ORDER BY u.email
"""


def mask(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:2]}***@{domain}"


def main() -> int:
    import sqlalchemy as sa

    url = os.environ.get("DATABASE_URL")
    target = assert_safe_db(url)
    engine = sa.create_engine(url)
    with engine.connect() as conn:
        conn.execute(sa.text("SET TRANSACTION READ ONLY"))
        total = conn.execute(sa.text("SELECT count(*) FROM users")).scalar_one()
        rows = conn.execute(sa.text(SQL)).all()
        conn.rollback()
    engine.dispose()
    out = [{"email_masked": mask(r.email), "roles": r.roles,
            "matched_on": [k for k in ("on_email", "on_creator_name", "on_brand_contact",
                                       "on_admin") if getattr(r, k)]} for r in rows]
    print(json.dumps({"target": describe(target), "total_users": total,
                      "candidates": out}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
