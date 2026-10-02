from app.core.database_url import normalize_database_url


def test_normalize_database_url_uses_psycopg_for_supabase_postgresql_url() -> None:
    url = "postgresql://postgres:secret@db.example.supabase.co:5432/postgres?sslmode=require"

    assert (
        normalize_database_url(url)
        == "postgresql+psycopg://postgres:secret@db.example.supabase.co:5432/postgres?sslmode=require"
    )


def test_normalize_database_url_uses_psycopg_for_legacy_postgres_url() -> None:
    url = "postgres://postgres:secret@db.example.supabase.co:5432/postgres?sslmode=require"

    assert (
        normalize_database_url(url)
        == "postgresql+psycopg://postgres:secret@db.example.supabase.co:5432/postgres?sslmode=require"
    )


def test_normalize_database_url_preserves_explicit_driver_url() -> None:
    url = "postgresql+psycopg://postgres:secret@localhost:5432/postgres"

    assert normalize_database_url(url) == url
