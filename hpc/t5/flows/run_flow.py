"""Run one event flow (FLOW_MAP section 4) in-process against a fresh clone of the throwaway.

    cd backend
    export DATABASE_URL=<bb_t5_throwaway URL>        # never printed; guard.py checks it
    .venv/Scripts/python ../hpc/t5/flows/run_flow.py --flow campaign --n 5 --repeats 1 --cold

--flow campaign|creator|brand; --n events per repeat (fixtures 1..5); --cold measures from the
first event of a fresh process (model loads and empty caches included); --warm runs one extra
warm-up event first and does not report it.

Each run: guard -> CREATE DATABASE bb_t5_flow_<run> TEMPLATE bb_t5_throwaway -> settings
isolated from .env -> fake LLM on 127.0.0.1 -> app via FastAPI TestClient with a login override
(no lifespan) -> frozen date = workload_pin as_of (real timers) -> events -> spans flushed ->
clone dropped. Writes hpc/t5/reports/data/flows_<flow>_<run_id>.json (steps, no personal data);
spans go to profiles/spans/<run_id>.jsonl. Analyse with hpc/t5/flows/flows_report.py.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness as H  # noqa: E402
from harness import CURRENT, REPO, T5  # noqa: E402

PIN = json.loads((T5 / "flows" / "workload_pin.json").read_text(encoding="utf-8"))
AS_OF = date.fromisoformat(PIN["as_of_date"])
IDLE_MODEL_S = (0, 150, 300)  # modelled wait for the */5 worker cron
EXPLAIN_TOP = 3
WARM_WORKER = os.environ.get("T5_WORKER_WARM") == "1"  # P14 W1
PASSWORD = "T5harness2026x"


class Steps:
    """One flow.step span per step; records what the client saw (status, ids, outcome)."""

    def __init__(self, flow: str) -> None:
        self.flow, self.rows = flow, []

    @contextlib.contextmanager
    def step(self, event: int, code: str, label: str, kind: str, **attrs: Any) -> Iterator[dict]:
        from hpc.profiling import spans

        rec: dict[str, Any] = {"event": event, "step": code, "label": label, "kind": kind,
                               **attrs}
        started = time.perf_counter()
        with spans.span("flow.step", flow=self.flow, event=event, step=code, kind=kind) as sp:
            try:
                yield rec
            except Exception as exc:
                rec["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
                raise
            finally:
                rec["wall_s"] = round(time.perf_counter() - started, 6)
                sp.set(**{k: v for k, v in rec.items()
                          if k in ("status", "outcome", "source", "mode", "deadline_hit")})
                self.rows.append(rec)


def _ok(resp: Any, rec: dict, *codes: int) -> dict:
    rec["status"] = resp.status_code
    if resp.status_code not in (codes or (200, 201, 202)):
        raise H.HarnessError(f"{rec['step']} HTTP {resp.status_code}: {resp.text[:300]}")
    return resp.json() if resp.content else {}


# ---------------------------------------------------------------- flow A: new campaign

def prep_brand(client: Any, db_factory: Any, brand_id: Any, i: int) -> None:
    """Untimed fixture prep: a seeded brand (status NOT_STARTED) completes its setup through the
    app (COMPANY, PRODUCTS) so that it may create campaigns. Clone only."""
    from sqlalchemy import text

    with db_factory() as db:
        b = db.execute(text("SELECT user_id, brand_name, industry, city, description FROM "
                            "brand_profiles WHERE id = :id"), {"id": brand_id}).one()
        products = db.execute(text("SELECT count(*) FROM brand_products WHERE brand_id"
                                   " = :id AND status = 'ACTIVE'"), {"id": brand_id}).scalar()
    CURRENT.user_id = b.user_id
    # Seeded values are clipped to the setup form's limits (schemas/brand.py), as a person
    # editing the form would have to.
    company = {"brand_name": (b.brand_name or "T5 brand")[:120],
               "industry": (b.industry or "Consumer goods")[:120],
               "city": (b.city or "Mumbai")[:120], "contact_name": "T5 Brand Operations",
               "contact_email": f"t5-brand-ops-{i}@example.com",
               "description": (b.description or "Synthetic brand used for T5 profiling.")[:280]}
    r = client.put(f"/api/v1/brands/{brand_id}", json={"setup_step": "COMPANY",
                                                       "profile": company})
    if r.status_code != 200:
        raise H.HarnessError(f"prep COMPANY HTTP {r.status_code}: {r.text[:300]}")
    body: dict[str, Any] = {"setup_step": "PRODUCTS"}
    if not products:
        body["products"] = [{"name": "T5 sample product", "category": "other",
                             "description": "Synthetic product for profiling."}]
    r = client.put(f"/api/v1/brands/{brand_id}", json=body)
    if r.status_code != 200:
        raise H.HarnessError(f"prep PRODUCTS HTTP {r.status_code}: {r.text[:300]}")


def flow_campaign(ctx: dict, steps: Steps, i: int, warm: bool = False) -> None:
    from hpc.t5.flows import fixtures as fx

    client, brief = ctx["client"], fx.CAMPAIGN_BRIEFS[i % len(fx.CAMPAIGN_BRIEFS)]
    brand_id = ctx["brands"][i % len(ctx["brands"])]
    with steps.step(i, "prep", "brand completes setup (fixture prep, untimed)", "prep"):
        prep_brand(client, ctx["db"], brand_id, i)
    title = brief["title"] + (" (warm-up)" if warm else "")
    deliverables = [{"content_type": t, "count": n} for t, n in brief["deliverables"]]
    describe = {"title": title, "raw_brief": brief["brief"],
                "preferred_platforms": brief["platforms"], "deliverables": deliverables}
    with steps.step(i, "A1", "POST /campaigns: create + rules brief parse", "in_request") as rec:
        out = _ok(client.post("/api/v1/campaigns", json={"step": "DESCRIBE", "read_brief": True,
                                                          "describe": describe}), rec)
        cid = out["id"]
    with steps.step(i, "A2", "PUT /campaigns/{id}: save describe step", "in_request") as rec:
        _ok(client.put(f"/api/v1/campaigns/{cid}", json={"step": "DESCRIBE",
                                                         "describe": describe}), rec)
    starts, ends = fx.campaign_dates(AS_OF)
    check = {"title": title, "objective": brief["objective"],
             "budget_min": brief["budget"][0], "budget_max": brief["budget"][1],
             "starts_on": starts, "ends_on": ends, "is_discoverable": True,
             "requirements": {"platforms": brief["platforms"],
                              "content_types": [t for t, _ in brief["deliverables"]],
                              "deliverables": deliverables, "geographies": ["IN"],
                              "languages": brief["languages"],
                              "preferred_categories": brief["categories"],
                              "category": brief["categories"][0],
                              "max_rate_inr": brief["max_rate"]}}
    with steps.step(i, "A3", "PUT confirm: check + generate in request (10 s deadline)",
                    "in_request") as rec:
        _ok(client.put(f"/api/v1/campaigns/{cid}", json={"step": "CHECK_BRIEF",
                                                         "check": check}), rec)
    with steps.step(i, "A5", "GET recommendations + exclusions (first view)",
                    "in_request") as rec:
        page = _ok(client.get(f"/api/v1/campaigns/{cid}/recommendations",
                              params={"status": "all", "limit": 20}), rec)
        _ok(client.get(f"/api/v1/campaigns/{cid}/exclusions", params={"limit": 50}), rec)
        items = page.get("items") or []
        rec["recommendations"] = len(items)
    creators = [it["creator_id"] for it in items[:EXPLAIN_TOP]]
    for mode in ("production", "llm"):
        H.set_explain_mode(mode)
        for k, creator in enumerate(creators):
            with steps.step(i, f"A6.{mode}", f"POST explain ({mode} mode)", "in_request",
                            mode=mode, pair=k) as rec:
                out = _ok(client.post(f"/api/v1/matches/{cid}/{creator}/explain"), rec)
                rec["source"] = out.get("source")
    H.set_explain_mode("production")
    ctx.setdefault("campaign_ids", []).append(cid)


# ---------------------------------------------------------------- flow B: new creator

def flow_creator(ctx: dict, steps: Steps, i: int, warm: bool = False) -> None:
    from hpc.t5.flows import fixtures as fx

    client, who = ctx["client"], dict(fx.NEW_CREATORS[i % len(fx.NEW_CREATORS)])
    suffix = "w" if warm else ""
    handle = who["handle"] + suffix
    channel = f"UCt5{ctx['tag']}{i:02d}{suffix}".ljust(24, "x")[:24]
    with ctx["db"]() as db:
        source = ctx["sources"][i % len(ctx["sources"])]
        rec_channel = fx.recorded_channel(db, source, channel, who["display_name"])
        prof = fx.source_profile(db, source)
    ctx["youtube"].add(handle, channel, rec_channel)
    email = f"t5-creator-{ctx['tag']}-{i}{suffix}@example.com"
    with steps.step(i, "B1", "POST /auth/register (creator)", "in_request") as rec:
        out = _ok(client.post("/api/v1/auth/register", json={
            "email": email, "password": PASSWORD, "roles": ["CREATOR"],
            "creator_profile": {"display_name": who["display_name"]}, "accepted_terms": True}),
            rec)
        CURRENT.user_id = out["user"]["id"]
    with steps.step(i, "B2a", "POST youtube connection (OAuth start)", "in_request") as rec:
        conn = _ok(client.post("/api/v1/integrations/youtube/connections", json={
            "handle": handle, "mode": "OAUTH", "profile_kind": "CREATOR"}), rec)
        state = next(s for s, ch in ctx["youtube"].by_state.items() if ch == channel)
    with steps.step(i, "B2a'", "POST oauth/complete (+ BackgroundTask read: recorded posts)",
                    "in_request") as rec:
        _ok(client.post("/api/v1/integrations/youtube/oauth/complete",
                        json={"state": state, "code": "t5-fake-code"}), rec)
        polled = _ok(client.get(f"/api/v1/integrations/connections/{conn['id']}"), rec)
        rec["outcome"] = polled.get("stage")
        rec["posts_recorded"] = len(rec_channel["videos"])
    with steps.step(i, "B2c", "POST /creators: import account + posts", "in_request") as rec:
        out = _ok(client.post("/api/v1/creators", json={
            "setup_step": "CONNECT_ACCOUNTS", "social_accounts": [{"connection_id": conn["id"]}]}),
            rec)
        creator_id = out["id"]
    bodies = [
        {"setup_step": "BASICS", "profile": {"display_name": who["display_name"],
                                             "headline": "Synthetic creator for T5 profiling",
                                             "city": who["city"], "country_code": "IN",
                                             "languages": prof["languages"]}},
        {"setup_step": "CONTENT", "profile": {"categories": prof["categories"],
                                              "content_formats": ["YOUTUBE_LONG_FORM"]}},
        {"setup_step": "RATES_AVAILABILITY",
         "preferences": {"min_rate_inr": 5000, "max_campaigns_month": 4,
                         "responds_within_hours": 24, "collaboration_types": ["PAID"]},
         "rate_card": {"items": [{"format": "YOUTUBE_LONG_FORM", "platform": "YOUTUBE",
                                  "content_type": "VIDEO", "offered": True,
                                  "rate_amount": 20000}]},
         "publish": True},
    ]
    with steps.step(i, "B2d", "PUT /creators: basics, content, rates + publish",
                    "in_request") as rec:
        for body in bodies:
            _ok(client.put(f"/api/v1/creators/{creator_id}", json=body), rec)
    with steps.step(i, "B3", "POST content-analysis/run (open request)", "in_request") as rec:
        out = _ok(client.post(f"/api/v1/creators/{creator_id}/content-analysis/run"), rec)
        rec["outcome"] = out.get("status")
    with steps.step(i, "B5", "POST opportunities/refresh (before analysis)",
                    "in_request") as rec:
        out = _ok(client.post("/api/v1/creators/me/opportunities/refresh"), rec)
        rec["written"] = out.get("written")
    with steps.step(i, "B4", "worker tick (cron */5): models, Output01/02/03, summary",
                    "batch", idle_model_s=list(IDLE_MODEL_S)) as rec:
        out = H.run_ml("worker_tick")  # worker venv, fresh process (as the */5 job)
        rec["outcome"] = json.dumps(out.get("outcomes"))
        rec["tick_log"] = out.get("tick_log")
        if out.get("warm"):  # T5_WORKER_WARM: search vector + clusters in the same tick
            rec["warm"] = json.dumps(out["warm"], default=str)[:400]
    if WARM_WORKER:  # P14 W1: done inside the B4 tick, in the same long-lived process
        with steps.step(i, "B6", "search vector for this creator (in the warm B4 tick)",
                        "operator") as rec6:
            rec6["outcome"] = "in B4 (T5_WORKER_WARM)"
        with steps.step(i, "B7", "build-clusters for this creator (in the warm B4 tick)",
                        "operator") as rec7:
            rec7["outcome"] = "in B4 (T5_WORKER_WARM)"
    else:
        with steps.step(i, "B6", "search vector for this creator (operator; scoped rebuild)",
                        "operator") as rec:
            rec["outcome"] = json.dumps(H.run_ml("search_creator", str(creator_id)),
                                        default=str)
        with steps.step(i, "B7", "build-clusters for this creator (operator)",
                        "operator") as rec:
            rec["outcome"] = json.dumps(H.run_ml("clusters", str(creator_id)),
                                        default=str)[:200]
    with steps.step(i, "B5b", "POST opportunities/refresh (fully matchable)",
                    "in_request") as rec:
        out = _ok(client.post("/api/v1/creators/me/opportunities/refresh"), rec)
        rec["written"] = out.get("written")


# ---------------------------------------------------------------- flow C: new brand

def flow_brand(ctx: dict, steps: Steps, i: int, warm: bool = False) -> None:
    from hpc.t5.flows import fixtures as fx

    client, brand = ctx["client"], fx.NEW_BRANDS[i % len(fx.NEW_BRANDS)]
    suffix = " (warm-up)" if warm else ""
    email = f"t5-brand-{ctx['tag']}-{i}{'w' if warm else ''}@example.com"
    with steps.step(i, "C1", "POST /auth/register (brand)", "in_request") as rec:
        out = _ok(client.post("/api/v1/auth/register", json={
            "email": email, "password": PASSWORD, "roles": ["BRAND"],
            "brand_profile": {"brand_name": brand["name"] + suffix}, "accepted_terms": True}), rec)
        CURRENT.user_id = out["user"]["id"]
    with steps.step(i, "C2", "POST/PUT /brands: company, products + publish "
                             "(+ BackgroundTask search refresh)", "in_request") as rec:
        out = _ok(client.post("/api/v1/brands", json={"setup_step": "COMPANY", "profile": {
            "brand_name": brand["name"] + suffix, "industry": brand["industry"],
            "city": brand["city"], "contact_name": "T5 Brand Operations",
            "contact_email": f"t5-brand-ops-{ctx['tag']}-{i}@example.com",
            "description": brand["product"][2], "vertical": brand["vertical"]}}), rec)
        brand_id = out["id"]
        name, category, description = brand["product"]
        _ok(client.put(f"/api/v1/brands/{brand_id}", json={
            "setup_step": "PRODUCTS", "products": [{"name": name, "category": category,
                                                    "description": description}],
            "publish": True}), rec)
    pdf = fx.guideline_pdf(brand["name"] + " creator guidelines", brand["guideline"])
    with steps.step(i, "C3a", "POST guideline PDF (+ BackgroundTask ingest)",
                    "in_request") as rec:
        doc = _ok(client.post(f"/api/v1/brands/{brand_id}/documents",
                              files={"file": (f"t5_guideline_{i}.pdf", pdf, "application/pdf")}),
                  rec)
        polled = _ok(client.get(f"/api/v1/brands/me/documents/{doc['id']}"), rec)
        rec["outcome"] = polled.get("ingest_status")
        rec["pdf_bytes"] = len(pdf)
    with steps.step(i, "C3b", "embed pending guideline chunks (operator; no caller in the app)",
                    "operator") as rec:
        rec["outcome"] = json.dumps(H.run_ml("embed_pending"))
    with steps.step(i, "C4", "search vector via the script path (operator; whole corpus)",
                    "operator") as rec:
        rec["outcome"] = json.dumps(H.run_ml("search_rebuild"), default=str)[:300]


def _git_sha() -> str:
    import subprocess

    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True,
                         text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=REPO, capture_output=True,
                           text=True).stdout.strip()
    return sha + ("+dirty" if dirty else "")


FLOWS = {"campaign": flow_campaign, "creator": flow_creator, "brand": flow_brand}


# ---------------------------------------------------------------- main

def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--flow", choices=sorted(FLOWS), required=True)
    p.add_argument("--n", type=int, default=5)
    p.add_argument("--repeats", type=int, default=1)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--cold", action="store_true", default=True)
    g.add_argument("--warm", action="store_true")
    p.add_argument("--keep-clone", action="store_true", help="debug only: do not drop the clone")
    p.add_argument("--template", choices=H.TEMPLATES, default=H.TEMPLATE,
                   help="clone template (bb_t5_throwaway_e5: search index on E5 fd1525a9)")
    p.add_argument("--label", default="", help="baseline label, recorded in the run summary")
    a = p.parse_args()

    source = os.environ.get("DATABASE_URL") or ""
    H.check_source(source)
    jobs = H.other_jobs()
    tag = datetime.now(UTC).strftime("%m%d%H%M%S")
    clone = f"bb_t5_flow_{a.flow}_{tag}"
    run_dir = REPO / "profiles" / "flows" / clone
    run_dir.mkdir(parents=True, exist_ok=True)
    print(f"flow {a.flow}: clone {clone}; other jobs: {jobs or 'none'}", flush=True)
    try:
        clone_s = H.create_clone(clone, a.template)
    except H.TemplateBusy as busy:
        print("TEMPLATE BUSY, nothing terminated, stopping: " + str(busy), flush=True)
        return 3
    print(f"clone created in {clone_s:.1f} s", flush=True)
    url = H.clone_url(source, clone)
    status, summary = 1, {}
    try:
        status, summary = run(a, url, clone, run_dir, tag, jobs, clone_s)
    finally:
        with contextlib.suppress(Exception):
            from app.database.session import engine
            engine.dispose()
        if a.flow == "creator" and a.label and os.environ.get("T5_PREDICTIONS_DUMP") == "1":
            # P14: the worker's outputs for this run's new creators, before the clone goes
            out_p = T5 / "checks" / "ref" / "predictions" / f"{a.label}.parquet"
            r = subprocess.run([sys.executable, str(T5 / "checks" / "same_predictions.py"),
                                "dump", "--out", str(out_p)], cwd=H.BACKEND,
                               env=dict(os.environ, DATABASE_URL=url), capture_output=True,
                               text=True, encoding="utf-8")
            print(f"predictions dump: exit {r.returncode} {r.stdout.strip()[-200:]}", flush=True)
        if not a.keep_clone:
            H.drop_clone(clone)
            print(f"clone {clone} dropped", flush=True)
        shutil.rmtree(run_dir / "uploads", ignore_errors=True)
        for ch in summary.get("youtube_channels", []):
            with contextlib.suppress(OSError):
                (REPO / "data" / "raw" / "social_connections" / "youtube" / "combined"
                 / f"{ch}.json").unlink()
    return status


def run(a: Any, url: str, clone: str, run_dir: Path, tag: str, jobs: list[str],
        clone_s: float) -> tuple[int, dict]:
    from hpc.t5 import fake_llm

    llm = fake_llm.start(delay=fake_llm.DEFAULT_DELAY_S)
    env = H.prepare_env(url, run_dir, llm.url)
    os.environ.update({"T5_RUN_DIR": str(run_dir), "T5_AS_OF": AS_OF.isoformat()})
    app = H.import_app(env)
    from hpc.profiling import spans
    from hpc.t5 import instrument
    from hpc.t5.checks.common import frozen_date
    from hpc.t5.flows import win_compat

    applied = instrument.apply(force=True)
    win = win_compat.apply()
    run_id = spans.new_run_id(f"flow-{a.flow}")
    spans.configure(enabled=True, run_id=run_id)
    H.install_login_override(app)
    youtube = H.YouTubeStub()
    youtube.install()

    from app.database.session import SessionLocal
    from fastapi.testclient import TestClient

    steps = Steps(a.flow)
    ctx: dict[str, Any] = {"client": TestClient(app), "db": SessionLocal, "tag": tag,
                           "youtube": youtube}
    with SessionLocal() as db:
        from hpc.t5.flows import fixtures as fx

        ctx["brands"] = fx.pinned_brands(db, PIN["campaign_ids"], 5)
        ctx["sources"] = fx.synthetic_sources(db, 5)
    status, started = 0, time.perf_counter()
    warm_worker: dict = {}
    with frozen_date(AS_OF):
        try:
            with spans.span(f"flow.{a.flow}", flow=a.flow, n=a.n, repeats=a.repeats,
                            mode="warm" if a.warm else "cold"):
                if WARM_WORKER and a.flow in ("creator", "brand"):
                    with spans.span("flow.warm_worker_start"):  # once per run, before events
                        warm_worker["start"] = H.WARM.start()
                if a.warm:
                    FLOWS[a.flow](ctx, Steps(a.flow + "-warmup"), 0, warm=True)
                for r in range(a.repeats):
                    for i in range(a.n):
                        FLOWS[a.flow](ctx, steps, r * a.n + i)
        except Exception:
            status = 1
            traceback.print_exc(limit=6)
        finally:
            if WARM_WORKER:
                warm_worker.update(H.WARM.stop())
    spans.flush()
    llm_stats = llm.stats()
    llm.stop()
    summary = {
        "run_id": run_id, "flow": a.flow, "n": a.n, "repeats": a.repeats,
        "git_sha": _git_sha(), "manifest": os.environ.get("T5_MANIFEST_SHA", ""),
        "ts_utc": run_id.split("-")[2] if run_id.count("-") >= 2 else "",
        "mode": "warm" if a.warm else "cold", "as_of": AS_OF.isoformat(), "clone": clone,
        "clone_create_s": round(clone_s, 3), "total_s": round(time.perf_counter() - started, 3),
        "template": a.template, "label": a.label,
        "other_jobs": jobs, "contended": bool(jobs), "status": "ok" if status == 0 else "error",
        "wrapped": len(applied.wrapped), "missing": applied.missing, "win_compat": win,
        "fake_llm": {"delay_s": fake_llm.DEFAULT_DELAY_S, **llm_stats},
        "youtube_stub_calls": youtube.calls,
        "youtube_channels": sorted(youtube.recorded),
        "steps": steps.rows,
        "worker_warm": warm_worker or None,
        "flags": {k: v for k, v in os.environ.items() if k.startswith("T5_")
                  and k not in ("T5_RUN_DIR", "T5_AS_OF", "T5_SPAWN_TS", "T5_MANIFEST_SHA")},
    }
    out = T5 / "reports" / "data" / f"flows_{a.flow}_{run_id}.json"
    out.write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    print(f"run {run_id}: {summary['status']}, {len(steps.rows)} steps, "
          f"{summary['total_s']} s -> {out.relative_to(REPO)}", flush=True)
    return status, summary


if __name__ == "__main__":
    raise SystemExit(main())
