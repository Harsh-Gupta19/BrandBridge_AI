"""Read-only subprocess check using the existing backend Settings; no model imports."""
import json


def inspect():
    result = {'database_status': 'unavailable', 'configurations': []}
    try:
        import sqlalchemy as sa
        from app.core.config import settings
    except ImportError as exc:
        result['database_detail'] = f'Missing dependency: {exc.name}; install backend/requirements-embeddings.txt'
        return result
    except Exception:
        result.update(database_status='not configured',
                      database_detail='Backend settings could not be loaded. Check local environment/.env configuration.')
        return result
    url = settings.database_url
    if not url:
        result.update(database_status='not configured', database_detail='DATABASE_URL is empty')
        return result
    engine = None
    try:
        engine = sa.create_engine(url, connect_args={'connect_timeout': 4}, poolclass=sa.pool.NullPool)
        with engine.connect() as connection:
            connection.execute(sa.text("SET statement_timeout = '4000ms'"))
            connection.execute(sa.text('SELECT 1'))
            result.update(database_status='connected', database_detail='SELECT 1 succeeded')
            exists = connection.execute(sa.text("SELECT to_regclass('alembic_version')")).scalar()
            result['current_migrations'] = list(connection.execute(sa.text('SELECT version_num FROM alembic_version')).scalars()) if exists else []
            table = connection.execute(sa.text("SELECT to_regclass('embedding_configurations')")).scalar()
            if table:
                result['configurations'] = [dict(row) for row in connection.execute(sa.text(
                    'SELECT id::text AS id, model_key AS model, model_id, dimensions, revision, settings '
                    'FROM embedding_configurations ORDER BY created_at DESC')).mappings()]
    except Exception as exc:
        result.update(database_status='check failed', database_detail=
                      f'{type(exc).__name__}: check database service, DATABASE_URL, permissions and migrations. '
                      'Connection details are intentionally omitted.')
    finally:
        if engine is not None:
            engine.dispose()
    return result


if __name__ == '__main__':
    print(json.dumps(inspect(), default=str))
