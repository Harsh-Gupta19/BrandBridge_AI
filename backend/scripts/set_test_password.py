"""Give a few imported example creators a password you know, so you can sign in as them.

    cd backend
    python -m scripts.set_test_password --email a@example.com --email b@example.com            # dry run
    python -m scripts.set_test_password --email a@example.com --email b@example.com --apply    # writes

Only accounts whose email ends in @example.com (the imported seed creators) can be changed; any
other address is refused, so a real person's account is never touched. --apply needs an
interactive terminal: it asks for the password twice (hidden, never printed or logged) and for
the typed phrase 'set test passwords'. The new hash uses the app's own hash_password. Uses
DATABASE_URL (never printed).
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from typing import Any

from sqlalchemy import func, select

from scripts._matching_eval import Deps

PHRASE = "set test passwords"
ALLOWED_DOMAIN = "@example.com"
MIN_LENGTH = 8


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--email", action="append", required=True, help="repeatable")
    p.add_argument("--apply", action="store_true")
    return p


def run(args, deps: Deps, *, read_password=getpass.getpass) -> dict[str, Any]:
    import app.models  # noqa: F401  (registers every mapper)
    from app.core.security import hash_password
    from app.models.user import User

    emails = [e.strip().lower() for e in args.email if e.strip()]
    refused = [e for e in emails if not e.endswith(ALLOWED_DOMAIN)]
    host, port, path = deps.target()
    report: dict[str, Any] = {"target": f"{host}:{port}{path}", "emails": emails}
    if refused:
        return {**report, "refused": f"only {ALLOWED_DOMAIN} accounts can be changed: "
                                     + ", ".join(refused)}
    with deps.session() as session:
        users = list(session.scalars(select(User).where(func.lower(User.email).in_(emails))))
        found = {u.email.lower() for u in users}
        report["found"] = sorted(found)
        report["missing"] = sorted(set(emails) - found)
        if not args.apply:
            return {**report, "dry_run": True}
        if not users:
            return {**report, "refused": "none of these accounts exist; nothing written"}
        if not deps.isatty():
            return {**report, "refused": "--apply needs an interactive terminal"}
        password = read_password("New password: ")
        if len(password) < MIN_LENGTH or read_password("Again: ") != password:
            return {**report, "refused": f"passwords differ or are shorter than {MIN_LENGTH}; "
                                         "nothing written"}
        if deps.input(f"Type '{PHRASE}' to continue: ").strip() != PHRASE:
            return {**report, "refused": "confirmation did not match; nothing written"}
        for user in users:
            user.hashed_password = hash_password(password)
        session.commit()
        return {**report, "applied": True, "updated": len(users)}


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    deps = deps or Deps()
    result = run(parser().parse_args(argv), deps)
    deps.out(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    sys.exit(1 if main().get("refused") else 0)
