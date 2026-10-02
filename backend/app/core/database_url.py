def normalize_database_url(database_url: str) -> str:
    """Use the psycopg SQLAlchemy driver for common Postgres URL formats."""
    if database_url.startswith("postgres://"):
        return "postgresql+psycopg://" + database_url.removeprefix("postgres://")
    if database_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + database_url.removeprefix("postgresql://")
    return database_url
