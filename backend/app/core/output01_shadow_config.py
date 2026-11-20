"""Local-only shadow boundaries. No DATABASE_URL fallback or hosted connections."""

import os
from pathlib import Path

from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[3]
DEV_ROOT = ROOT / ".local/output_01/phase3"


def guard_database(url, *, allow_test=False):
    value = make_url(str(url))
    allowed = {(55440, "bb_output01_phase3_dev", "bb_output01_dev")}
    if allow_test:
        allowed.add((55439, "bb_output01_phase2_test", "bb_output01_test"))
    if (
        value.drivername != "postgresql+psycopg"
        or value.host not in ("127.0.0.1", "localhost")
        or value.query
        or (value.port, value.database, value.username) not in allowed
    ):
        raise ValueError(
            "Only the explicit dedicated local Output01 dev/test database is permitted"
        )
    return str(url)


def dev_url(explicit=None):
    value = explicit or os.environ.get("OUTPUT01_DEV_DATABASE_URL")
    if not value:
        raise ValueError("Set OUTPUT01_DEV_DATABASE_URL explicitly; no DATABASE_URL fallback")
    return guard_database(value)


def shadow_enabled():
    return os.environ.get("OUTPUT01_SHADOW_ENABLED", "false").lower() in ("true", "1", "yes")
