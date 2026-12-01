"""Harness-side spans for the real code: wrap existing functions, change no app file.

    import instrument; instrument.apply()     # does nothing unless PIPELINE_TIMERS=1
    instrument.restore()                      # puts every original back (tests)

Each TARGETS entry names an existing function or method and what to record around it:
  span     a span named as FLOW_MAP.md section 4 (name may depend on the arguments)
  rows     count_rows(n) on the span (or, for a "counter" entry, on the innermost open span)
  encode   encode_call(n_texts, ms) for an encoder batch
  llm      llm_attempt(provider, attempt, ms, outcome) for one provider attempt
  idle     the worker's sleep between ticks -> mark_idle(seconds)

Wrapping is by attribute: a method on its class, a function on its module (plus any module that
imported it by name: ``aliases``). Stages that sit INSIDE a larger function cannot be wrapped
from outside; those few are in-code ``with span(...)`` blocks (app/services/pair_scoring.py, via
the no-op-safe shim app/core/profiling.py). Nothing here runs per pair or per creator in matching.
"""

from __future__ import annotations

import contextvars
import functools
import importlib
import inspect
import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

T5 = Path(__file__).resolve().parent
REPO = T5.parents[1]
for _p in (str(REPO), str(REPO / "backend")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from hpc.profiling import spans  # noqa: E402  (after the path insert)

Fn = Callable[..., Any]


@dataclass(frozen=True)
class Target:
    module: str
    qualname: str  # "Class.method" or "function"
    kind: str  # span | counter | encode | llm | idle
    name: str | Callable[[tuple, dict], str] = ""
    attrs: Callable[[tuple, dict], dict] | None = None
    rows: Callable[[tuple, dict, Any], int] | None = None
    after: Callable[[Any, Any], dict] | None = None  # (result) -> attrs set on the span
    aliases: tuple[tuple[str, str], ...] = ()  # (module, attribute) that hold the same function
    in_flow: str = ""  # FLOW_MAP step, for the report
    note: str = ""


def _arg(args: tuple, kwargs: dict, i: int, key: str, default: Any = None) -> Any:
    return kwargs[key] if key in kwargs else (args[i] if len(args) > i else default)


def _len(i: int, key: str) -> Callable[[tuple, dict, Any], int]:
    return lambda a, k, r: len(_arg(a, k, i, key) or ())


def _signup(a: tuple, k: dict) -> str:
    roles = {str(getattr(r, "value", r)).upper() for r in (k.get("roles") or ())}
    return "creator.signup" if "CREATOR" in roles else "brand.signup" if "BRAND" in roles \
        else "auth.register"


def _route_attrs(a: tuple, k: dict) -> dict:
    route = _arg(a, k, 2, "route")
    calls = bool(route is not None and getattr(route, "calls_llm", False))
    return {"route": getattr(route, "name", None), "decision": "llm" if calls else "template"}


def _creator_tops_rows(a: tuple, k: dict, r: Any) -> int:
    return len(k.get("scores") or ()) + len(k.get("ranks") or {})


def _status(result: Any) -> dict:
    return {"outcome": result} if isinstance(result, str) else {}


def _confirm_attrs(a: tuple, k: dict) -> dict:
    return {"timeout_s": k.get("timeout")}


def _dry(a: tuple, k: dict) -> dict:
    return {"dry_run": bool(k.get("dry_run", False))}


M = "app.services."
R = "app.repositories."
TARGETS: list[Target] = [
    # ---- flow A: new campaign ----------------------------------------------------------------
    Target(M + "campaign", "CampaignService.create", "span", "campaign.create", in_flow="A1"),
    Target(M + "campaign", "CampaignService.update", "span", "campaign.update",
           attrs=lambda a, k: {"check": getattr(_arg(a, k, 3, "body"), "check", None) is not None},
           in_flow="A2/A3"),
    Target(M + "campaign", "CampaignService._save", "span", "campaign.save", in_flow="A1-A3"),
    Target(M + "brief_reader", "read_brief", "span", "campaign.parse.rules", in_flow="A1"),
    Target(M + "campaign", "CampaignService._apply_check", "span", "campaign.check",
           in_flow="A3"),
    Target(M + "discovery", "generate_after_confirm", "span", "campaign.confirm",
           attrs=_confirm_attrs, after=_status, in_flow="A4",
           note="lazy import inside CampaignService.update, so the module attribute is enough"),
    Target(M + "discovery", "DiscoveryService.generate_for_campaign", "span", "match.generate",
           attrs=_dry, in_flow="A4"),
    Target(M + "discovery", "DiscoveryService.generate_both", "span", "match.generate",
           attrs=_dry, in_flow="D"),
    Target(M + "discovery", "DiscoveryService._write_campaign", "span", "match.write",
           attrs=_dry, after=lambda r: {"would_write": dict(r[1])}, in_flow="A4d/D"),
    Target(M + "discovery", "DiscoveryService.write_creator_tops", "span",
           "match.write_creator_tops", attrs=_dry,
           after=lambda r: {"would_write": dict(r)}, in_flow="D/A8"),
    Target(R + "match_repo", "MatchRepository.replace_scores", "counter",
           rows=_len(99, "scores"), in_flow="A4d/B5/D"),
    Target(R + "match_repo", "MatchRepository.replace_summary", "counter",
           rows=lambda a, k, r: 1, in_flow="A4d/D"),
    Target(R + "match_repo", "MatchRepository.put_run", "counter",
           rows=lambda a, k, r: 1, in_flow="A4d/D"),
    Target(R + "match_repo", "MatchRepository.replace_creator_tops", "counter",
           rows=_creator_tops_rows, in_flow="D"),
    Target(M + "discovery", "DiscoveryService.recommendations", "span",
           "campaign.recommendations", in_flow="A5"),
    Target(M + "discovery", "DiscoveryService.exclusions", "span", "campaign.exclusions",
           in_flow="A5"),
    Target(M + "match_explanation", "MatchExplanationService.explain", "span",
           "campaign.explain", in_flow="A6"),
    Target("app.ai.chains.base", "run_routed", "span", "llm.route", attrs=_route_attrs,
           aliases=tuple((f"app.ai.chains.{m}", "run_routed") for m in
                         ("explain_match", "campaign_parser", "proposal_draft", "agreement_draft")),
           in_flow="A6", note="imported by name into each chain module"),
    Target("app.ai.chains.base", "run_chain", "span", "llm.chain", in_flow="A6"),
    Target("app.ai.chains.base", "_once", "llm", in_flow="A6",
           note="one provider attempt; model None (unconfigured) is not an attempt"),
    Target("scripts.discovery", "generate_all", "span", "discovery.generate_all",
           aliases=(("scripts.discovery", "COMMANDS['generate-all']"),), in_flow="D"),
    # ---- flow B: new creator -----------------------------------------------------------------
    Target(M + "auth_service", "AuthService.register", "span", _signup, in_flow="B1/C1"),
    Target(M + "social_connection", "SocialConnectionService.start", "span",
           "creator.sync.start", in_flow="B2a"),
    Target(M + "social_connection", "SocialConnectionService.handle_youtube_callback", "span",
           "creator.sync.oauth_complete", attrs=lambda a, k: {"platform": "YOUTUBE"},
           in_flow="B2a"),
    Target(M + "social_connection", "SocialConnectionService.handle_instagram_callback",
           "span", "creator.sync.oauth_complete", attrs=lambda a, k: {"platform": "INSTAGRAM"},
           in_flow="B2a"),
    Target(M + "social_connection", "run_connection", "span", "creator.sync.read_account",
           aliases=(("app.api.v1.endpoints.integrations", "run_connection"),), in_flow="B2b"),
    Target(M + "social_connection", "SocialConnectionService.import_connection", "span",
           "creator.sync.import", in_flow="B2c"),
    Target(M + "creator_content_analysis", "CreatorContentAnalysisService.request_run", "span",
           "creator.analysis.request", in_flow="B3"),
    Target("scripts.content_intelligence", "watch", "idle", "worker.watch", in_flow="B4",
           note="the sleep between ticks -> mark_idle"),
    Target(M + "content_analysis_runs", "ContentAnalysisQueue.process", "span", "worker.tick",
           in_flow="B4"),
    Target(M + "content_worker", "ContentWorker.run", "span", "worker.run", in_flow="B4"),
    Target(M + "content_worker", "ContentWorker.select_models", "span", "worker.models",
           in_flow="B4"),
    Target(M + "content_worker", "ContentWorker._output01", "span", "worker.predict",
           attrs=lambda a, k: {"output": "output01"}, in_flow="B4",
           note="per claimed creator (<= 20 per tick) and output: predict + write its rows"),
    Target(M + "content_worker", "ContentWorker._commercial", "span", "worker.predict",
           attrs=lambda a, k: {"output": "commercial"}, in_flow="B4"),
    Target(M + "content_worker", "ContentWorker._language", "span", "worker.predict",
           attrs=lambda a, k: {"output": "language"}, in_flow="B4"),
    Target(M + "content_storage", "ContentStorageService.record_prediction", "counter",
           rows=lambda a, k, r: int(bool(r[1])), in_flow="B4 (worker.write rows)"),
    Target(M + "content_storage", "ContentStorageService.record_embedding", "counter",
           rows=lambda a, k, r: int(bool(r)), in_flow="B4 (worker.write rows)"),
    Target(M + "content_worker", "CaptureEncoder.encode", "encode", in_flow="B4"),
    Target(M + "content_signals", "ContentSignalsService.refresh_creator", "span",
           "worker.summary", in_flow="B4"),
    Target(M + "discovery", "DiscoveryService.refresh_for_creator", "span",
           "creator.opportunities.refresh", attrs=_dry, in_flow="B5"),
    Target(M + "discovery", "DiscoveryService.opportunities_for_user", "span",
           "creator.opportunities", in_flow="B5"),
    Target(M + "search", "SearchIndexService.rebuild", "span", "search.rebuild",
           after=lambda r: dict(r) if isinstance(r, dict) else {}, in_flow="B6/C4/E"),
    Target(R + "search_repo", "SearchRepository.documents", "span", "search.split",
           attrs=lambda a, k: {"part": "sources"}, in_flow="B6/C4/E"),
    Target(R + "search_repo", "SearchRepresentationRepository.current", "span", "search.split",
           attrs=lambda a, k: {"part": "current"}, in_flow="B6/C4/E"),
    Target(R + "search_repo", "SearchRepresentationRepository.save", "counter",
           rows=lambda a, k, r: int(bool(r)), in_flow="B6/C4/E (search.write rows)"),
    Target("app.ai.embeddings.search_encoder", "E5SearchEncoder.documents", "encode",
           in_flow="B6/C4/E (search.encode)"),
    Target("app.ai.embeddings.search_encoder", "E5SearchEncoder.passages", "encode",
           in_flow="C3b/F (ingest.embed)"),
    Target("app.ai.embeddings.search_encoder", "E5SearchEncoder.query", "encode",
           in_flow="search queries"),
    Target(M + "content_clusters", "ContentClusterService.rebuild", "span",
           "worker.clusters.rebuild", rows=lambda a, k, r: int((r or {}).get("clusters", 0) or 0),
           in_flow="B7", note="one span per creator of the build-clusters run"),
    # ---- flow C: new brand -------------------------------------------------------------------
    Target(M + "brand", "BrandService._save", "span", "brand.setup", in_flow="C2"),
    Target(M + "brand", "BrandService.upload_document", "span", "brand.upload", in_flow="C3a"),
    Target(M + "knowledge", "KnowledgeService.ingest", "span", "ingest.document", in_flow="C3b/F"),
    Target(M + "knowledge", "ingest_in_background", "span", "ingest.background",
           in_flow="C3b", note="the BackgroundTask root (own session) around ingest.document"),
    Target(M + "search_refresh", "_refresh", "span", "search.refresh_on_save",
           attrs=lambda a, k: {"kind": "brand" if k.get("brand_id") else "campaign"},
           in_flow="A1-A3/C2", note="PR #63: BackgroundTask after a brand or campaign save"),
    Target(M + "knowledge", "KnowledgeService._extract", "span", "ingest.extract",
           in_flow="C3b/F"),
    Target(M + "knowledge", "chunk", "span", "ingest.chunk",
           rows=lambda a, k, r: len(r or ()), in_flow="C3b/F",
           note="imported by name into knowledge; the knowledge module attribute is wrapped"),
    Target(M + "knowledge", "KnowledgeService._embed", "span", "ingest.embed",
           attrs=lambda a, k: {"texts": len(_arg(a, k, 1, "texts") or ())}, in_flow="C3b/F"),
    Target(R + "document_repo", "DocumentRepository.replace_chunks", "span", "ingest.write",
           rows=_len(2, "chunks"), in_flow="C3b/F"),
    Target(M + "knowledge", "KnowledgeService.ingest_many", "span", "ingest.group",
           attrs=lambda a, k: {"documents": len(_arg(a, k, 1, "document_ids") or ())},
           in_flow="F", note="P13: T5_INGEST_BATCH / T5_INGEST_BULKWRITE"),
    Target(M + "knowledge", "KnowledgeService._embed_group", "span", "ingest.embed",
           in_flow="F", note="P13: T5_INGEST_BATCH"),
    Target(R + "document_repo", "DocumentRepository.replace_chunks_copy", "span",
           "ingest.write", in_flow="F", note="P13: T5_INGEST_WRITE_MODE=copy"),
    Target("scripts.load_product_docs", "main", "span", "product_docs.load", in_flow="F"),
]

# ---- wrapping -----------------------------------------------------------------------------------

_attempt: contextvars.ContextVar[int] = contextvars.ContextVar("t5_llm_attempt", default=0)
_patched: list[tuple[Any, str, Any, Any]] = []  # (owner, attribute, original raw, wrapper raw)


@dataclass
class Applied:
    wrapped: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


def _name(t: Target, a: tuple, k: dict) -> str:
    return t.name(a, k) if callable(t.name) else t.name


def _wrap(fn: Fn, t: Target) -> Fn:
    if t.kind == "counter":
        def body(*a, **k):
            result = fn(*a, **k)
            if spans.enabled():
                spans.count_rows(t.rows(a, k, result))
            return result
    elif t.kind == "encode":
        def body(*a, **k):
            if not spans.enabled():
                return fn(*a, **k)
            t0 = time.perf_counter()
            result = fn(*a, **k)
            texts = _arg(a, k, 1, "texts", _arg(a, k, 1, "documents", ()))
            n = 1 if isinstance(texts, str) else len(texts or ())
            spans.encode_call(n, (time.perf_counter() - t0) * 1000.0)
            return result
    elif t.kind == "llm":
        def body(*a, **k):
            model, info = _arg(a, k, 2, "model"), _arg(a, k, 3, "info") or {}
            if not spans.enabled() or model is None:
                return fn(*a, **k)
            attempt = _attempt.get() + 1
            _attempt.set(attempt)
            t0 = time.perf_counter()
            result = fn(*a, **k)
            outcome = "ok" if getattr(result, "ok", False) else str(
                getattr(result, "failure", None) or "failed")
            spans.llm_attempt(str(info.get("provider") or "unknown"), attempt,
                              (time.perf_counter() - t0) * 1000.0, outcome)
            return result
    elif t.kind == "idle":
        def body(*a, **k):
            if not spans.enabled():
                return fn(*a, **k)
            deps = _arg(a, k, 1, "deps")
            sleep = deps.sleep

            def idle_sleep(seconds: float) -> None:
                spans.mark_idle(float(seconds))
                sleep(seconds)
            deps.sleep = idle_sleep
            try:
                with spans.span(_name(t, a, k)):
                    return fn(*a, **k)
            finally:
                deps.sleep = sleep
    else:
        def body(*a, **k):
            if not spans.enabled():
                return fn(*a, **k)
            token = _attempt.set(0) if t.qualname in ("run_routed", "run_chain") else None
            try:
                with spans.span(_name(t, a, k), **(t.attrs(a, k) if t.attrs else {})) as sp:
                    result = fn(*a, **k)
                    if t.rows:
                        spans.count_rows(t.rows(a, k, result))
                    if t.after:
                        sp.set(**t.after(result))
                    return result
            finally:
                if token is not None:
                    _attempt.reset(token)
    if inspect.iscoroutinefunction(fn):  # an async route or service: span kind only
        async def async_body(*a, **k):
            if not spans.enabled():
                return await fn(*a, **k)
            with spans.span(_name(t, a, k), **(t.attrs(a, k) if t.attrs else {})):
                return await fn(*a, **k)
        body = async_body
    wrapper = functools.wraps(fn)(body)
    wrapper.__t5_wrapped__ = fn  # type: ignore[attr-defined]
    return wrapper


def _resolve(module: str, qualname: str) -> tuple[Any, str]:
    owner: Any = importlib.import_module(module)
    *path, attr = qualname.split(".")
    for part in path:
        owner = getattr(owner, part)
    return owner, attr


def _set(owner: Any, attr: str, raw: Any) -> None:
    if attr.startswith("COMMANDS["):
        owner.COMMANDS[attr[len("COMMANDS['"):-2]] = raw
    else:
        setattr(owner, attr, raw)


def _get_raw(owner: Any, attr: str) -> Any:
    if attr.startswith("COMMANDS["):
        return owner.COMMANDS[attr[len("COMMANDS['"):-2]]
    return owner.__dict__[attr] if attr in getattr(owner, "__dict__", {}) else getattr(owner, attr)


def apply(*, force: bool = False) -> Applied:
    """Wrap every target (PIPELINE_TIMERS=1, or force for tests). Idempotent."""
    out = Applied()
    if not force and os.environ.get("PIPELINE_TIMERS") != "1":
        return out
    spans.instrument_sqlalchemy()
    shim = sys.modules.get("app.core.profiling") or importlib.import_module("app.core.profiling")
    if getattr(shim, "_span", None) is None:  # imported before hpc/ was on the path
        shim._span = spans.span
    if getattr(shim, "_enabled", None) is None:
        shim._enabled = spans.enabled
    for t in TARGETS:
        try:
            owner, attr = _resolve(t.module, t.qualname)
            raw = _get_raw(owner, attr)
        except (ImportError, AttributeError, KeyError) as exc:
            out.missing.append(f"{t.module}:{t.qualname} ({type(exc).__name__})")
            continue
        fn = raw.__func__ if isinstance(raw, (staticmethod, classmethod)) else raw
        if getattr(fn, "__t5_wrapped__", None) is not None:
            out.wrapped.append(f"{t.module}:{t.qualname}")
            continue
        wrapped = _wrap(fn, t)
        new_raw = type(raw)(wrapped) if isinstance(raw, (staticmethod, classmethod)) else wrapped
        _set(owner, attr, new_raw)
        _patched.append((owner, attr, raw, new_raw))
        for mod_name, alias in t.aliases:
            try:
                alias_owner = importlib.import_module(mod_name)
                if _get_raw(alias_owner, alias) is raw:
                    _set(alias_owner, alias, new_raw)
                    _patched.append((alias_owner, alias, raw, new_raw))
            except (ImportError, AttributeError, KeyError):
                out.missing.append(f"{mod_name}:{alias} (alias)")
        out.wrapped.append(f"{t.module}:{t.qualname}")
    return out


def restore() -> None:
    while _patched:
        owner, attr, raw, _ = _patched.pop()
        _set(owner, attr, raw)
