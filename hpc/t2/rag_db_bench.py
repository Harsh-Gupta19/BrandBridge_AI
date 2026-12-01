"""HPC Topic 2 P9, O6: hybrid retrieval on a real PostgreSQL + pgvector, before and after
RAG_FUSED_SQL and the retrieval cache.

    set -a; . .local/run/itest.env; set +a          # TEST_DATABASE_URL (a LOCAL test server)
    DATABASE_URL=postgresql+psycopg://none:none@127.0.0.1:1/none \\
        backend/.venv/bin/python hpc/t2/rag_db_bench.py --rtt-ms 0 1 20

What it does:
1. Refuses anything but a 127.0.0.1 / localhost server, and prints only its host and port.
2. Makes its own schema ``rag_bench_<hex>`` on that server, migrates it to head, and seeds a
   synthetic corpus (invented brands and product sheets, no real data), embedded with the
   real E5 encoder when its snapshot is present (else random unit vectors).
3. Times ``Retriever.search`` for each question, per path:
   classic (5 round trips) · fused (RAG_FUSED_SQL, 2) · cache miss and cache hit
   (RAG_RETRIEVAL_CACHE, both with fused SQL), and counts SQL statements per search.
4. Runs each path again through a small TCP proxy that delays every packet by RTT/2 in each
   direction, to show what the round trips cost against a database across a network
   (Supabase is not on this laptop; ``--rtt-ms 0`` = direct, no proxy).
5. Checks that every path returns the same chunks as classic, appends one row per path and
   RTT to hpc/results.csv (item O6, target pg-local), and drops the schema.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "hpc" / "t2")]

import bench  # noqa: E402
import numpy as np  # noqa: E402
import sqlalchemy as sa  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from alembic import command  # noqa: E402

RESULTS = ROOT / "hpc" / "results.csv"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

PRODUCTS = ["millet bar", "detox tea", "face serum", "sunscreen spf 50", "protein oats",
            "hair oil", "kajal", "running shoes", "yoga mat", "cold brew"]
FACTS = ["The {p} costs ₹{n} for a box of {m}.", "Store the {p} in a cool, dry place.",
         "Use the hashtag #{tag} and tag @{tag}official in every post.",
         "Creators must mention the {p} in the first {m} seconds of the video.",
         "Do not compare the {p} with competitor products by name.",
         "The {p} ships in {m} days; delivery is free above ₹{n}.",
         "A refund is possible within {m} days if the seal is unbroken.",
         "Show the {p} in natural light; no filters that change its colour.",
         "The discount code {tag}{m} gives {m} percent off for followers.",
         "Key ingredients of the {p}: oats, honey, almonds and sea salt.",
         "The {p} is not suitable for children under {m}.",
         "Payment is made {m} days after the post goes live.",
         "Disclose the partnership with #ad at the start of the caption."]
QUESTIONS = ["What is the price of the {p}?", "How should I store the {p}?",
             "Which hashtag do I use?", "When do I get paid?", "Is there a discount code?",
             "Can I compare it with other brands?", "How long does delivery take?",
             "What are the ingredients?", "Is it safe for kids?", "How do I disclose the ad?"]


# ---- a TCP proxy that adds latency ------------------------------------------------------


class LatencyProxy:
    """127.0.0.1:<port> → target, each chunk delivered ``rtt_ms / 2`` after it was read, in
    each direction (in order, pipelined: like a network link, not a slow server)."""

    def __init__(self, target_host: str, target_port: int, rtt_ms: float) -> None:
        self.target, self.delay = (target_host, target_port), rtt_ms / 2000
        self.loop = asyncio.new_event_loop()
        self.port = 0
        ready = threading.Event()
        threading.Thread(target=self._run, args=(ready,), daemon=True).start()
        ready.wait(5)

    def _run(self, ready: threading.Event) -> None:
        asyncio.set_event_loop(self.loop)

        async def start():
            server = await asyncio.start_server(self._client, "127.0.0.1", 0)
            self.port = server.sockets[0].getsockname()[1]
            ready.set()

        self.loop.run_until_complete(start())
        self.loop.run_forever()

    async def _client(self, reader, writer) -> None:
        up_reader, up_writer = await asyncio.open_connection(*self.target)
        await asyncio.gather(self._pipe(reader, up_writer), self._pipe(up_reader, writer))

    async def _pipe(self, reader, writer) -> None:
        queue: asyncio.Queue = asyncio.Queue()

        async def send():
            while True:
                due, data = await queue.get()
                if data is None:
                    writer.close()
                    return
                wait = due - self.loop.time()
                if wait > 0:
                    await asyncio.sleep(wait)
                writer.write(data)
                await writer.drain()

        sender = asyncio.ensure_future(send())
        try:
            while data := await reader.read(65536):
                queue.put_nowait((self.loop.time() + self.delay, data))
        except ConnectionError:
            pass
        queue.put_nowait((0, None))
        await sender

    def close(self) -> None:
        async def shutdown():
            tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        asyncio.run_coroutine_threadsafe(shutdown(), self.loop).result(5)
        self.loop.call_soon_threadsafe(self.loop.stop)


# ---- database -----------------------------------------------------------------------------


def local_url() -> sa.URL:
    raw = os.environ.get("TEST_DATABASE_URL")
    if not raw:
        sys.exit("Set TEST_DATABASE_URL (load .local/run/itest.env with set -a)")
    url = make_url(raw)
    print(f"database server: {url.host}:{url.port}")
    if url.host not in LOCAL_HOSTS:
        sys.exit("STOP: not a local server")
    return url


def migrate(engine: sa.Engine, schema: str) -> None:
    with engine.begin() as connection:
        connection.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public"))
        connection.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
        connection.execute(sa.text(f'SET LOCAL search_path TO "{schema}", public'))
        default_schema = connection.dialect.default_schema_name
        connection.dialect.default_schema_name = schema
        try:
            cfg = Config()
            cfg.set_main_option("script_location", str(ROOT / "backend" / "alembic"))
            cfg.attributes["connection"] = connection
            command.upgrade(cfg, "head")
        finally:
            connection.dialect.default_schema_name = default_schema


def encoder():
    from app.services.knowledge import default_encoder

    return default_encoder()


def seed(engine: sa.Engine, schema: str, brands: int, docs: int, chunks: int, enc) -> list:
    rng = np.random.default_rng(42)
    brand_ids, rows = [], []
    with engine.begin() as c:
        c.execute(sa.text(f'SET LOCAL search_path TO "{schema}", public'))
        for b in range(brands):
            user_id, brand_id = uuid4(), uuid4()
            brand_ids.append(brand_id)
            c.execute(sa.text("INSERT INTO users (id, email, hashed_password) "
                              "VALUES (:i, :e, 'x')"),
                      {"i": user_id, "e": f"bench-{uuid4().hex}@example.test"})
            c.execute(sa.text("INSERT INTO brand_profiles (id, user_id, brand_name) "
                              "VALUES (:i, :u, :n)"),
                      {"i": brand_id, "u": user_id, "n": f"Bench Brand {b}"})
            for d in range(docs):
                doc_id, product = uuid4(), PRODUCTS[(b + d) % len(PRODUCTS)]
                c.execute(sa.text("""
                    INSERT INTO documents (id, owner_type, owner_id, brand_profile_id,
                        document_type, visibility, title, filename, storage_uri, mime_type,
                        checksum, uploaded_by, ingest_status)
                    VALUES (:i, 'BRAND', :b, :b, 'GUIDELINE', 'INTERNAL', :t, 'x.pdf',
                        'file:///nonexistent/x.pdf', 'application/pdf', :h, :u, 'READY')"""),
                    {"i": doc_id, "b": brand_id, "t": f"{product.title()} sheet {d}",
                     "h": uuid4().hex, "u": user_id})
                for i in range(chunks):
                    text = " ".join(
                        rng.choice(FACTS).format(p=product, n=int(rng.integers(99, 999)),
                                                 m=int(rng.integers(2, 30)),
                                                 tag=product.split()[0])
                        for _ in range(4))
                    rows.append({"id": uuid4(), "d": doc_id, "i": i, "t": text,
                                 "s": f"Section {i // 5}", "p": 1 + i // 10})
        print(f"embedding {len(rows)} chunks …", flush=True)
        t = time.perf_counter()
        if enc is not None:
            vectors = np.vstack([enc.passages([r["t"] for r in rows[i:i + 64]])
                                 for i in range(0, len(rows), 64)])
        else:
            vectors = rng.normal(size=(len(rows), 384))
            vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
        print(f"  {time.perf_counter() - t:.1f} s", flush=True)
        for r, v in zip(rows, vectors, strict=True):
            r["v"] = "[" + ",".join(f"{x:.6f}" for x in v) + "]"
        c.execute(sa.text("""
            INSERT INTO document_chunks (id, document_id, chunk_index, chunk_text, embedding,
                                         section_title, page_from, page_to)
            VALUES (:id, :d, :i, :t, CAST(:v AS vector), :s, :p, :p)"""), rows)
        c.execute(sa.text("ANALYZE documents"))
        c.execute(sa.text("ANALYZE document_chunks"))
    return brand_ids


# ---- the benchmark --------------------------------------------------------------------------


def run_path(engine, schema, enc, questions, path: str, repeats: int):
    from app.ai.rag.scope import BrandScope
    from app.core.config import settings
    from app.services import retrieval
    from app.services.retrieval import Retriever
    from app.services.ttl_cache import TTLCache

    statements = [0]

    def count(*_args, **_kwargs):
        statements[0] += 1

    sa.event.listen(engine, "before_cursor_execute", count)
    settings.rag_fused_sql = path != "classic"
    settings.rag_retrieval_cache = path.startswith("cache")
    cache = TTLCache(600)
    times, per_search, results, embed = [], [], {}, []
    try:
        with Session(engine) as db:
            db.execute(sa.text(f'SET search_path TO "{schema}", public'))
            db.commit()
            retriever = Retriever(db, enc, cache=cache)
            if path == "cache-hit":  # fill the cache first (not timed)
                for question, brand in questions:
                    retriever.search(question, BrandScope(brand))
                    db.rollback()
            for _ in range(repeats):
                for question, brand in questions:
                    if path == "cache-miss":
                        cache.clear()
                    before = statements[0]
                    t = time.perf_counter()
                    result = retriever.search(question, BrandScope(brand))
                    times.append((time.perf_counter() - t) * 1000)
                    per_search.append(statements[0] - before)
                    embed.append(result.timings_ms.get("embed", 0.0))
                    db.rollback()  # end the transaction, like a request
                    results[(question, brand)] = [(c.chunk_id, c.fused_score)
                                                  for c in result.chunks]
    finally:
        sa.event.remove(engine, "before_cursor_execute", count)
        settings.rag_fused_sql = settings.rag_retrieval_cache = False
        retrieval.clear_retrieval_cache()
    return times, per_search, results, embed


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--rtt-ms", type=float, nargs="+", default=[0, 1, 20])
    parser.add_argument("--brands", type=int, default=5)
    parser.add_argument("--docs", type=int, default=8)
    parser.add_argument("--chunks", type=int, default=25)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--item", default="O6")
    parser.add_argument("--results", type=Path, default=RESULTS)
    args = parser.parse_args(argv)

    url = local_url()
    schema = f"rag_bench_{uuid4().hex[:12]}"
    direct = sa.create_engine(url)
    enc = encoder()
    print("encoder:", "E5 (pinned snapshot)" if enc is not None else "none (random vectors)")
    paths = ["classic", "fused", "cache-miss", "cache-hit"]
    try:
        migrate(direct, schema)
        brands = seed(direct, schema, args.brands, args.docs, args.chunks, enc)
        questions = [(q.format(p=PRODUCTS[(i + i // 10) % len(PRODUCTS)]),
                      brands[(i // 10) % len(brands)])
                     for i, q in enumerate(QUESTIONS * 3)]  # 30 distinct (question, brand)
        if enc is not None:
            enc.query("warm up")
        run_path(direct, schema, enc, questions, "classic", 1)  # warm the server's cache
        print(f"\n{'rtt':>5} {'path':<11} {'stmts':>5} {'p50 ms':>8} {'p95 ms':>8} "
              f"{'encoder':>8} {'db+rest':>8} same")
        for rtt in args.rtt_ms:
            proxy = None
            engine = direct
            if rtt > 0:
                proxy = LatencyProxy(url.host, url.port or 5432, rtt)
                engine = sa.create_engine(url.set(host="127.0.0.1", port=proxy.port))
            try:
                reference = None
                for path in paths:
                    times, per_search, results, embed = run_path(engine, schema, enc, questions,
                                                          path, args.repeats)
                    reference = reference or results
                    same = sum(results[key] == reference[key] for key in reference)
                    p50, p95 = bench.percentile(times, 50), bench.percentile(times, 95)
                    stmts = round(sum(per_search) / len(per_search), 1)
                    rest = [t - e for t, e in zip(times, embed, strict=True)]
                    print(f"{rtt:>5g} {path:<11} {stmts:>5} {p50:>8.1f} {p95:>8.1f} "
                          f"{bench.percentile(embed, 50):>8.1f} "
                          f"{bench.percentile(rest, 50):>8.1f} {same}/{len(reference)}",
                          flush=True)
                    bench.append_row(args.results, {
                        "item": args.item, "setting": f"{path} rtt{rtt:g}ms stmts{stmts:g}",
                        "target": "pg-local", "concurrency": 1, "n": len(times),
                        "ok": len(times) if same == len(reference) else 0,
                        "errors": len(reference) - same,
                        "p50": round(p50, 2), "p95": round(p95, 2),
                        "p99": round(bench.percentile(times, 99), 2),
                        "ttft_p50": "", "ttft_p95": "", "tpot_ms": "", "tok_s": "",
                        "req_s": round(1000 / (sum(times) / len(times)), 1),
                        "git_sha": bench.git_sha(),
                        "timestamp": datetime.now(UTC).isoformat(timespec="seconds")})
            finally:
                if proxy is not None:
                    engine.dispose()
                    proxy.close()
    finally:
        with direct.begin() as c:
            c.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        direct.dispose()
        print(f"\ndropped schema {schema}")


if __name__ == "__main__":
    main()
