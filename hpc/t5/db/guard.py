"""Topic 5 database guard: every T5 script calls assert_safe_db() before it touches a database.

A URL is safe only when
  * the host is 127.0.0.1 or localhost (no Supabase, no Azure, no remote host, no socket), and
  * the database is not the LOCAL COPY (127.0.0.1:55440/brandbridge, the copy that must stay
    equal to Supabase; same constant as backend/scripts/discovery.py LOCAL_COPY).

Anything else exits (SystemExit, code 3). Messages carry host:port/db only, never the user or
password.

    python hpc/t5/db/guard.py            # checks $DATABASE_URL, prints host:port/db when safe
    python hpc/t5/db/guard.py --url URL  # checks URL
"""

from __future__ import annotations

import argparse
import os
import sys
from urllib.parse import parse_qs, urlsplit

LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost"})
# Mirrors backend/scripts/discovery.py; tests/test_guard.py fails if the two drift apart.
LOCAL_COPY = ("127.0.0.1", 55440, "/brandbridge")
EXIT_UNSAFE = 3


class UnsafeDatabaseError(SystemExit):
    """Raised (and exits with EXIT_UNSAFE) when a URL is not a safe T5 target."""

    def __init__(self, reason: str) -> None:
        super().__init__(EXIT_UNSAFE)
        self.reason = reason

    def __str__(self) -> str:
        return self.reason


def parse_target(url: str) -> tuple[str, int, str]:
    """(host, port, /database) of a Postgres URL, credentials dropped. A host given as a
    ?host= query parameter (libpq style) wins over the netloc, as it does for libpq."""
    if not url or "://" not in url:
        raise UnsafeDatabaseError("DATABASE_URL is empty or not a URL")
    scheme, _, rest = url.partition("://")
    if scheme.split("+", 1)[0] not in {"postgresql", "postgres"}:
        raise UnsafeDatabaseError(f"not a PostgreSQL URL (scheme {scheme.split('+', 1)[0]!r})")
    parts = urlsplit("postgresql://" + rest)
    query = parse_qs(parts.query)
    host = (query.get("host", [None])[-1] or parts.hostname or "").lower()
    try:
        port = int(query.get("port", [None])[-1] or parts.port or 5432)
    except ValueError as error:
        raise UnsafeDatabaseError("DATABASE_URL has an invalid port") from error
    return host, port, parts.path or "/"


def describe(target: tuple[str, int, str]) -> str:
    host, port, path = target
    return f"{host}:{port}{path}"


def assert_safe_db(url: str | None) -> tuple[str, int, str]:
    """Return (host, port, /db) when url is a safe T5 target; exit otherwise."""
    host, port, path = parse_target(url or "")
    if host not in LOCAL_HOSTS:
        raise UnsafeDatabaseError(f"refused {describe((host, port, path))}: host must be "
                                  "127.0.0.1 or localhost")
    if path in {"", "/"}:
        raise UnsafeDatabaseError(f"refused {host}:{port}: no database name")
    normalized = ("127.0.0.1", port, path)  # localhost and 127.0.0.1 are the same server
    if normalized == LOCAL_COPY:
        raise UnsafeDatabaseError(f"refused {describe((host, port, path))}: that is the LOCAL "
                                  "COPY; use a throwaway copy such as bb_t5_throwaway")
    return host, port, path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Exit 3 unless the URL is a safe T5 database.")
    p.add_argument("--url", help="URL to check (default: $DATABASE_URL)")
    args = p.parse_args(argv)
    try:
        target = assert_safe_db(args.url if args.url is not None
                                else os.environ.get("DATABASE_URL"))
    except UnsafeDatabaseError as error:
        print(f"guard: {error}", file=sys.stderr)
        return EXIT_UNSAFE
    print(f"guard: safe {describe(target)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
