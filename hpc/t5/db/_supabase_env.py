"""Helper for dump_supabase_readonly.sh. Never prints the connection string, host, user or
password.

    python -I _supabase_env.py envfile OUT   # libpq env file (PG*) from the root .env DATABASE_URL
    python -I _supabase_env.py redact        # stdin -> stdout with URL/host/user/password removed

envfile refuses unless DATABASE_URL is a Supabase session-pooler URL (port 5432), the same rule as
backend/scripts/_db.py use_supabase(). The env file forces read-only sessions
(PGOPTIONS=-c default_transaction_read_only=on) and is written with mode 600.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

REPO_ROOT = Path(__file__).resolve().parents[3]
SUPABASE_SUFFIXES = (".supabase.com", ".supabase.co")


def _url() -> str:
    for line in (REPO_ROOT / ".env").read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "DATABASE_URL" and value.strip():
            return value.strip().strip("\"'")
    sys.exit("root .env has no DATABASE_URL")


def _parts(url: str):
    return urlsplit(re.sub(r"^postgres(ql)?(\+\w+)?://", "postgresql://", url))


def envfile(out: str, pgoptions: bool = True) -> None:
    p = _parts(_url())
    host = p.hostname or ""
    if not host.endswith(SUPABASE_SUFFIXES):
        sys.exit("refused: .env DATABASE_URL is not a Supabase host")
    if p.port != 5432:
        sys.exit("refused: use the Supabase session pooler (port 5432)")
    sslmode = (parse_qs(p.query).get("sslmode") or ["require"])[-1]
    lines = {
        "PGHOST": host, "PGPORT": str(p.port), "PGUSER": unquote(p.username or ""),
        "PGPASSWORD": unquote(p.password or ""), "PGDATABASE": p.path.lstrip("/") or "postgres",
        "PGSSLMODE": sslmode, "PGOPTIONS": "-c default_transaction_read_only=on",
        "PGAPPNAME": "bb_t5_readonly_dump",
    }
    if not pgoptions:  # fallback: the pooler ignores startup options (see the .sh header)
        del lines["PGOPTIONS"]
    if any("\n" in v for v in lines.values()):
        sys.exit("refused: a connection value contains a newline")
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(f"{k}={v}\n" for k, v in lines.items())


def redact() -> None:
    url = _url()
    p = _parts(url)
    secrets = [s for s in {url, p.hostname, p.username, unquote(p.username or ""), p.password,
                           unquote(p.password or "")} if s and len(s) >= 3]
    for line in sys.stdin:
        line = re.sub(r"postgres(ql)?(\+\w+)?://\S+", "<URL>", line)
        line = re.sub(r"[\w.-]+\.supabase\.(com|co)\b", "<HOST>", line)
        for s in sorted(secrets, key=len, reverse=True):
            line = line.replace(s, "<REDACTED>")
        sys.stdout.write(line)


if __name__ == "__main__":
    if len(sys.argv) in (3, 4) and sys.argv[1] == "envfile":
        if len(sys.argv) == 4 and sys.argv[3] != "--no-pgoptions":
            sys.exit("usage: _supabase_env.py envfile OUT [--no-pgoptions]")
        envfile(sys.argv[2], pgoptions=len(sys.argv) == 3)
    elif len(sys.argv) == 2 and sys.argv[1] == "redact":
        redact()
    else:
        sys.exit("usage: _supabase_env.py envfile OUT | redact")
