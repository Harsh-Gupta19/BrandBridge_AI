"""Docker search setup/indexing plus read-only Docker or Supabase test commands.

Docker is the default (.env.search); --database supabase selects root .env read-only.
Run with backend/.venv/bin/python scripts/local_search.py --help.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def configure(path: Path) -> None:
    from dotenv import dotenv_values, set_key, unset_key
    from sqlalchemy import URL, create_engine, text

    values = dotenv_values(path)
    password = values.get("TRAINER_PASSWORD")
    if not password:
        raise SystemExit("The freeze settings must contain TRAINER_PASSWORD.")
    url = URL.create("postgresql+psycopg", username="trainer", password=password,
                     host="127.0.0.1", port=5433, database="brandbridge")
    engine = create_engine(url)
    with engine.connect() as db:
        assert db.scalar(text("SELECT current_database()")) == "brandbridge"
        assert db.scalar(text("SHOW transaction_read_only")) == "on"
    engine.dispose()
    target = ROOT / ".env.search"
    target.touch(mode=0o600, exist_ok=True)
    target.chmod(0o600)
    set_key(target, "DATABASE_URL", url.render_as_string(hide_password=False))
    if "SEARCH_CACHE_DIR" in dotenv_values(target):
        unset_key(target, "SEARCH_CACHE_DIR")
    if not dotenv_values(target).get("SEARCH_MODEL_PATH"):
        set_key(target, "SEARCH_MODEL_PATH", str(ROOT / ".local/search/model"))
    print("Configured local Docker search using the read-only trainer account.")
    print("Credentials saved in ignored .env.search; root .env was not changed.")


def admin_engine(path: Path):
    """Transient local writer for explicitly requested migrations/indexing, never serving."""
    from dotenv import dotenv_values
    from sqlalchemy import URL, create_engine

    password = dotenv_values(path).get("POSTGRES_PASSWORD")
    if not password:
        raise SystemExit("The freeze settings must contain POSTGRES_PASSWORD.")
    return create_engine(URL.create(
        "postgresql+psycopg", username="postgres", password=password,
        host="127.0.0.1", port=5433, database="brandbridge",
    ))


def local_environment() -> None:
    from dotenv import dotenv_values
    from sqlalchemy.engine import make_url

    values = dotenv_values(ROOT / ".env.search")
    raw = values.get("DATABASE_URL")
    if not raw:
        raise SystemExit("Run configure --freeze-env PATH first.")
    url = make_url(raw)
    if (url.host, url.port, url.database, url.username) != (
        "127.0.0.1", 5433, "brandbridge", "trainer"
    ):
        raise SystemExit("This launcher only permits the local Docker trainer connection.")
    for key, value in values.items():
        if value is not None:
            os.environ[key] = value


def supabase_environment() -> None:
    """Select the explicitly requested root .env target, without copying credentials."""
    from dotenv import dotenv_values
    from sqlalchemy.engine import make_url

    values = dotenv_values(ROOT / ".env")
    raw = values.get("DATABASE_URL")
    if not raw:
        raise SystemExit("Configure DATABASE_URL in the root .env first.")
    host = make_url(raw).host or ""
    if not host.endswith((".supabase.co", ".supabase.com")):
        raise SystemExit("Supabase mode requires a Supabase host in the root .env.")
    os.environ["DATABASE_URL"] = raw
    for key in ("SEARCH_MODEL_PATH", "SEARCH_SEMANTIC_FLOOR"):
        if values.get(key) is not None:
            os.environ[key] = values[key]


def read_only_database() -> None:
    """Apply PostgreSQL read-only transactions before constructing any application session."""
    from app.database.session import SessionLocal, engine

    SessionLocal.configure(bind=engine.execution_options(postgresql_readonly=True))


def run_opportunities(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Read existing vectors and print creator-specific campaign suggestions."""
    from pydantic import ValidationError

    import app.models  # noqa: F401
    from app.ai.embeddings.search_encoder import E5SearchEncoder, EncoderUnavailable
    from app.core.config import settings
    from app.database.session import SessionLocal
    from app.schemas.search import OpportunityRequest
    from app.services.opportunity import OpportunityError, OpportunityService
    from app.services.search import SearchIndexUnavailable

    try:
        request = OpportunityRequest(
            creator_id=args.creator_id, as_of=args.as_of,
            limit=args.limit, min_similarity=args.min_similarity,
            min_creator_score=args.min_creator_score,
        )
        encoder = E5SearchEncoder(settings.search_model_path)
        with SessionLocal() as db:
            result = OpportunityService(db, encoder).suggest(request)
    except (OpportunityError, SearchIndexUnavailable, EncoderUnavailable, ValidationError) as exc:
        parser.exit(1, f"{exc}\n")
    if args.json:
        print(result.model_dump_json(indent=2))
        return 0
    print(f"Creator: {result.creator_name} ({result.creator_id})")
    print(f"Categories: {', '.join(result.categories) or 'Not set'}")
    print(f"Topics: {', '.join(result.topics) or 'Not set'}")
    target = "Supabase" if args.database == "supabase" else "Local Docker"
    print(f"As of: {result.as_of} | {target} | Read-only")
    print(
        f"Campaigns checked: {result.candidates_evaluated} | Eligible: {result.eligible_count}"
        f" | Excluded: {len(result.excluded)} | Below similarity: {result.below_similarity_count}"
        f" | Below creator fit ({result.min_creator_score:g}): {result.below_creator_score_count}"
    )
    print(f"\n{result.scoring_note}\n")
    for rank, item in enumerate(result.items, 1):
        print(f"{rank}. {item.title}")
        print(f"   Campaign ID: {item.campaign_id}")
        print(f"   Similarity: {item.semantic_similarity:.4f} | {item.eligibility}")
        print(f"   Brand fit: {item.brand_side_score:.4f} | Creator fit: {item.creator_side_score:.4f}"
              f" | Harmonic mean: {item.reciprocal_score:.4f}")
        for reason in item.reasons + item.review_flags:
            print(f"   - {reason}")
    if not result.items:
        print("No campaigns matched these filters. Try --show-excluded to see the reasons.")
    if args.show_excluded:
        print("\nExcluded campaigns:")
        for item in result.excluded:
            print(f"- {item.title} ({item.campaign_id}): {'; '.join(item.reasons)}")
        print("\nCampaigns below the creator-side fit threshold:")
        for item in result.creator_gate_excluded:
            print(f"- {item.title} ({item.campaign_id}): {'; '.join(item.reasons)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", choices=["docker", "supabase"], default="docker",
                        help="Supabase uses root .env and permits read-only commands only")
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("configure")
    setup.add_argument("--freeze-env", required=True, type=Path)
    download = commands.add_parser("download-model")
    download.add_argument("--revision", default="main")
    for name in ("migrate", "index"):
        writer = commands.add_parser(name)
        writer.add_argument("--freeze-env", required=True, type=Path)
    actors = commands.add_parser("actors")
    actors.add_argument("--kind", choices=["creator", "brand", "campaign"], default="creator")
    actors.add_argument("--limit", type=int, default=5)
    query = commands.add_parser("query")
    actor = query.add_mutually_exclusive_group(required=True)
    actor.add_argument("--creator-id", type=UUID)
    actor.add_argument("--brand-id", type=UUID)
    actor.add_argument("--campaign-id", type=UUID)
    query.add_argument("--text", required=True)
    query.add_argument("--kind", choices=["creator", "brand", "campaign"])
    query.add_argument("--limit", type=int, default=10)
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8001)
    opportunities = commands.add_parser("opportunities", help="Suggest campaigns for a creator ID")
    opportunities.add_argument("--creator-id", required=True, type=UUID)
    opportunities.add_argument("--limit", type=int, default=10)
    opportunities.add_argument("--as-of", type=date.fromisoformat, default=datetime.now(UTC).date())
    opportunities.add_argument("--min-similarity", type=float, default=0.0)
    opportunities.add_argument("--min-creator-score", type=float, default=0.5)
    opportunities.add_argument("--show-excluded", action="store_true")
    opportunities.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.database == "supabase":
        if args.command not in {"actors", "query", "opportunities", "serve"}:
            parser.error("Supabase mode is read-only: use actors, query, opportunities or serve.")
        supabase_environment()
        read_only_database()
    if args.command == "configure":
        configure(args.freeze_env)
        return
    if args.database == "docker":
        local_environment()
    if args.command == "opportunities":
        run_opportunities(args, parser)
        return

    if args.command == "migrate":
        from alembic.config import Config
        from sqlalchemy import text

        from alembic import command

        engine = admin_engine(args.freeze_env)
        cfg = Config()
        cfg.set_main_option("script_location", str(ROOT / "backend/alembic"))
        with engine.begin() as connection:
            cfg.attributes["connection"] = connection
            command.upgrade(cfg, "head")
            # The freeze reader's old grant does not cover newly created tables.
            connection.execute(text(
                "GRANT SELECT ON brand_representations, campaign_representations TO trainer"
            ))
        engine.dispose()
        print("Local Docker migrated; trainer retains read-only access to search vectors.")
        return

    if args.command == "download-model":
        from dotenv import set_key
        from huggingface_hub import snapshot_download

        snapshot = snapshot_download(
            "intfloat/multilingual-e5-small", revision=args.revision,
            cache_dir=ROOT / ".local/huggingface", max_workers=2,
            allow_patterns=["*.json", "*.safetensors", "*.txt", "*.model", "1_Pooling/*"],
        )
        set_key(ROOT / ".env.search", "SEARCH_MODEL_PATH", snapshot)
        print(f"Pinned E5 snapshot: {Path(snapshot).name}")
        return
    if args.command == "serve":
        import uvicorn

        uvicorn.run("app.main:app", host="127.0.0.1", port=args.port)
        return

    import app.models  # noqa: F401
    from app.ai.embeddings.search_encoder import E5SearchEncoder
    from app.core.config import settings
    from app.database.session import SessionLocal
    from app.repositories.search_repo import SearchRepository
    from app.schemas.search import SearchKind, SearchRequest
    from app.services.search import SearchIndexService, SearchService

    if args.command == "index":
        from sqlalchemy.orm import Session

        engine = admin_engine(args.freeze_env)
        try:
            with Session(engine) as db:
                encoder = E5SearchEncoder(settings.search_model_path)
                result = SearchIndexService(db, encoder).rebuild()
                print(f"Database representations: {result}")
        finally:
            engine.dispose()
        return

    with SessionLocal() as db:
        repository = SearchRepository(db)
        if args.command == "actors":
            # Public entity IDs only; no email addresses or credentials printed.
            docs = [doc for doc in repository.documents() if doc.kind.value == args.kind]
            for doc in docs[:max(1, min(args.limit, 50))]:
                print(f"{doc.id}  {doc.title}")
            return
        encoder = E5SearchEncoder(settings.search_model_path)
        kind, entity_id = next(
            (kind, value) for kind, value in (
                (SearchKind.CREATOR, args.creator_id),
                (SearchKind.BRAND, args.brand_id),
                (SearchKind.CAMPAIGN, args.campaign_id),
            ) if value is not None
        )
        if repository.actor_user_id(kind, entity_id) is None:
            raise SystemExit(f"Unknown {kind.value} ID.")
        response = SearchService(
            db, encoder, semantic_floor=settings.search_semantic_floor
        ).search(SearchRequest(q=args.text, kind=args.kind, limit=args.limit), actor_kind=kind)
        print(response.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
