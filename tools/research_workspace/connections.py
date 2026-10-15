"""Explicit named connection roles; no implicit DATABASE_URL or production fallback."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine
from sqlalchemy.engine.url import make_url

from .common import digest


@dataclass(frozen=True)
class Connection:
    """A role-bound engine; its repr deliberately hides URLs and engine internals."""
    name: str
    role: str
    engine: Engine
    test_only: bool = False

    def __repr__(self) -> str:
        """Expose only friendly labels in diagnostic representations."""
        return f'Connection(name={self.name!r}, role={self.role!r})'

    def identity(self) -> dict[str, Any]:
        """Identify a database, using PostgreSQL cluster identity where permitted.

        The fallback detects ordinary DNS/proxy aliases via server address and OID.
        Cluster-control permissions may be unavailable on managed services; identity
        is then best effort and must not be interpreted as a global cloud identity.
        """
        if self.engine.dialect.name=='sqlite' and self.test_only:
            return {'id':digest(str(self.engine.url)), 'strength':'isolated-test-file'}
        if self.engine.dialect.name!='postgresql':
            raise ValueError('Research connections require PostgreSQL')
        with self.engine.connect() as c:
            row=c.execute(sa.text('SELECT current_database() AS db, oid, '
                'inet_server_addr()::text AS address, inet_server_port() AS port '
                'FROM pg_database WHERE datname=current_database()')).mappings().one()
        cluster=None
        try:
            with self.engine.connect() as c:
                cluster=c.execute(sa.text('SELECT system_identifier::text FROM pg_control_system()')).scalar_one()
        except sa.exc.DBAPIError:
            pass
        basis={'cluster':cluster,'database':row['db'],'oid':row['oid']}
        if cluster is None:
            basis.update(address=row['address'],port=row['port'])
        return {'id':digest(basis),'strength':'cluster-and-database' if cluster else 'server-address-and-database',
                'warning':None if cluster else 'Cluster identifier unavailable; aliases behind different proxies may evade identification.'}


class Connections:
    """Resolve role bindings from a secret-free JSON file and environment references."""

    def __init__(self, path: str | Path | None = None):
        """Load declarations only; no network connection or secret is logged."""
        configured=path or os.getenv('BRANDBRIDGE_WORKSPACES_FILE')
        self.path=Path(configured).expanduser() if configured else Path(__file__).resolve().parents[2]/'.local/research/connections.json'
        try:
            document=self.path.read_text(encoding='utf-8')
        except FileNotFoundError:
            raise ValueError(f'Connection configuration file not found: {self.path}. '
                'Copy tools/research_workspace/connections.example.json to that location, '
                'then set the environment variables referenced by url_env. '
                'This check has not contacted or changed any database.') from None
        try:
            self.config=json.loads(document)
        except json.JSONDecodeError:
            raise ValueError('Connection configuration must be valid JSON; use the names-only example file.') from None
        if not isinstance(self.config,dict):
            raise ValueError('Connection configuration must be a JSON object containing role declarations')

    def get(self, role: str) -> Connection:
        """Create an explicit engine; missing research configuration is an error."""
        if role not in ('core','research') or role not in self.config:
            raise ValueError(f'Configure the {role} role explicitly')
        entry=self.config[role];variable=entry['url_env'];value=os.getenv(variable)
        if not value:
            raise ValueError(f'Set {variable} in the shell that launches the console for the {role.upper()} connection, then restart the console. Store the database URL in that environment variable, not in operation parameters.')
        url=make_url(value)
        if url.drivername in ('postgres','postgresql'):
            url=url.set(drivername='postgresql+psycopg')
        if url.get_backend_name()!='postgresql':
            raise ValueError('Only PostgreSQL workspace connections are supported')
        return Connection(entry['name'],role,sa.create_engine(url,pool_pre_ping=True,hide_parameters=True))

    def pair(self) -> tuple[Connection,Connection]:
        """Validate independent roles before any extraction or research setup."""
        core=self.get('core')
        try:
            research=self.get('research')
        except Exception:
            core.engine.dispose()
            raise
        try:
            reject_same_database(core,research)
            return core,research
        except Exception:
            core.engine.dispose();research.engine.dispose()
            raise


def reject_same_database(core: Connection,research: Connection) -> None:
    """Reject known aliases and identical database targets, independent of users."""
    if core.role!='core' or research.role!='research':
        raise ValueError('Explicit core and research roles are required')
    a,b=core.engine.url,research.engine.url
    if (a.host,a.port or 5432,a.database)==(b.host,b.port or 5432,b.database):
        raise ValueError('CORE and RESEARCH must be different databases')
    if core.identity()['id']==research.identity()['id']:
        raise ValueError('CORE and RESEARCH resolve to the same underlying database')
