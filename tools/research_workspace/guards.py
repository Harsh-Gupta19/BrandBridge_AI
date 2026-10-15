"""PostgreSQL research-only append guards, installed by explicit schema setup."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection


def install(connection: Connection) -> None:
    """Reject changes to sealed snapshots and additions at the research database boundary."""
    connection.execute(text('''CREATE OR REPLACE FUNCTION research.guard_immutable()
    RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_TABLE_NAME = 'records' OR OLD.state <> 'EXTRACTING' OR TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Research artifact is immutable; create a new version';
      END IF;
      IF NEW.id <> OLD.id OR NEW.source_identity <> OLD.source_identity THEN
        RAISE EXCEPTION 'Extraction identity is immutable';
      END IF;
      RETURN NEW;
    END $$'''))
    for table in ('collections', 'records'):
        # Names are fixed code constants, never interpolated user data.
        connection.execute(text(f'DROP TRIGGER IF EXISTS research_immutable ON research.{table}'))
        connection.execute(text(f'''CREATE TRIGGER research_immutable BEFORE UPDATE OR DELETE
            ON research.{table} FOR EACH ROW EXECUTE FUNCTION research.guard_immutable()'''))
