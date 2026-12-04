"""Flow-harness plumbing: DB clone, isolated settings, app import, login override, stubs.

Safety, in order of use:
- the source DATABASE_URL must pass hpc/t5/db/guard.py and be bb_t5_throwaway; every run works on
  ``CREATE DATABASE bb_t5_flow_<run> TEMPLATE bb_t5_throwaway`` and drops that clone afterwards.
  The template itself is never written. If the template is busy, the harness lists
  (pid, application_name) of its connections, terminates nothing and stops;
- the app's settings never read the root .env: while the app is imported, Path.is_file/exists
  report False for that one file (pydantic-settings and the two social-integration modules that
  copy .env into os.environ at import). Afterwards the harness checks that os.environ gained no
  key it did not set, and that the database and both LLM slots are the harness values;
- both LLM slots point at hpc/t5/fake_llm.py on 127.0.0.1 with a fake key; provider keys are
  removed from this process's environment;
- YouTube: only the Google calls are stubbed (lookup, OAuth URL, token exchange, channel check,
  Data/Analytics/captions reads). Encryption, the raw-JSON save, the adapter import and every DB
  write are the app's own. Recorded posts come from synthetic creators (fixtures.py);
- models load only from local folders (.local/models, the pinned E5 snapshot, C:\\bb_t5_runtimes);
  nothing is downloaded.
"""

from __future__ import annotations

import contextlib
import json
import os
import pathlib
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

T5 = Path(__file__).resolve().parents[1]
REPO = T5.parents[1]
BACKEND = REPO / "backend"
for p in (str(BACKEND), str(REPO)):
    if p not in sys.path:
        sys.path.insert(0, p)

TEMPLATE = os.environ.get("T5_TEMPLATE") or "bb_t5_throwaway"  # e2e: other copies
# Templates a run may clone from: the original copy, and the same data with the search index
# rebuilt on E5 fd1525a9 (baseline item d). Neither is ever written by a flow run.
TEMPLATES = (TEMPLATE, TEMPLATE + "_e5")
CLONE_PREFIXES = ("bb_t5_flow_", "bb_t5_base_")
CONTAINER = "bb-t5-throwaway"
MODELS = REPO / ".local" / "models" / "brandbridge_models_2026-11-21"
E5_SNAPSHOT = MODELS / "output01" / "encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98"
RUNTIMES = Path(r"C:\bb_t5_runtimes")
FAKE_KEY = "t5-fake-key-not-a-real-provider"
BACKGROUND_SPANS = ("creator.sync.read_account", "ingest.background", "search.refresh_on_save")
SECRET_HINTS = ("API_KEY", "SECRET", "TOKEN", "PASSWORD", "SAS", "CONNECTION_STRING", "GROQ",
                "GEMINI", "OPENAI", "AZURE", "SUPABASE", "LANGCHAIN", "LANGSMITH", "HF_TOKEN")


class HarnessError(RuntimeError):
    pass


class TemplateBusy(HarnessError):
    pass


# ---------------------------------------------------------------- database clone

def _psql(db: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", "exec", CONTAINER, "psql", "-U", "postgres", "-At",
                           "-v", "ON_ERROR_STOP=1", "-d", db, "-c", sql],
                          capture_output=True, text=True)


def template_connections(template: str = TEMPLATE) -> list[tuple[str, str]]:
    r = _psql("postgres", "SELECT pid, coalesce(application_name, '') FROM pg_stat_activity "
                          f"WHERE datname = '{template}'")
    return [tuple(line.split("|", 1)) for line in r.stdout.splitlines() if line.strip()]


def create_clone(name: str, template: str = TEMPLATE) -> float:
    if template not in TEMPLATES or not name.startswith(CLONE_PREFIXES):
        raise HarnessError("clone name or template not allowed")
    started = time.perf_counter()
    r = _psql("postgres", f"CREATE DATABASE {name} TEMPLATE {template}")
    if r.returncode != 0:
        if "being accessed by other users" in r.stderr:
            raise TemplateBusy(json.dumps({"template": template,
                                           "connections(pid, application_name)":
                                               template_connections(template)}))
        raise HarnessError("CREATE DATABASE failed: " + r.stderr.strip()[-300:])
    return time.perf_counter() - started


def drop_clone(name: str) -> None:
    if not name.startswith(CLONE_PREFIXES):
        raise HarnessError("refusing to drop a database that is not a flow clone")
    r = _psql("postgres", f"DROP DATABASE IF EXISTS {name}")
    if r.returncode != 0:
        raise HarnessError("DROP DATABASE failed: " + r.stderr.strip()[-300:])


def clone_url(source_url: str, name: str) -> str:
    parts = urlsplit(source_url)
    return urlunsplit((parts.scheme, parts.netloc, "/" + name, parts.query, parts.fragment))


def check_source(url: str) -> None:
    sys.path.insert(0, str(T5 / "db"))
    from guard import assert_safe_db  # type: ignore[import-not-found]

    assert_safe_db(url)
    if urlsplit(url).path.lstrip("/") != TEMPLATE:
        raise HarnessError(f"DATABASE_URL must point at {TEMPLATE} (the clone template)")


def check_clone(url: str) -> None:
    """A URL a baseline step may write to: guarded, and a bb_t5_flow_* / bb_t5_base_* clone."""
    sys.path.insert(0, str(T5 / "db"))
    from guard import assert_safe_db  # type: ignore[import-not-found]

    assert_safe_db(url)
    if not urlsplit(url).path.lstrip("/").startswith(CLONE_PREFIXES):
        raise HarnessError("refusing to write: not a bb_t5_flow_*/bb_t5_base_* clone")


# ---------------------------------------------------------------- other load on the machine

def other_jobs() -> list[str]:
    """Python processes other than this one that are known heavy jobs (contention flag)."""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
             "ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }"],
            capture_output=True, text=True, timeout=60).stdout
    except Exception:  # noqa: BLE001
        return ["unknown (process list failed)"]
    me = {os.getpid(), os.getppid()}
    jobs = []
    for line in out.splitlines():
        pid, _, cmd = line.partition("\t")
        if not pid.strip().isdigit() or int(pid) in me:
            continue
        for marker in ("generate-all", "eval_guidelines", "guideline", "pytest", "pip install",
                       "smoke_generate", "run_flow", "rag_eval", "overnight"):
            if marker in cmd:
                jobs.append(f"{pid.strip()} {marker}")
                break
    return jobs


# ---------------------------------------------------------------- environment and app import

@contextlib.contextmanager
def dotenv_hidden() -> Iterator[None]:
    target = (REPO / ".env").resolve()
    real_is_file, real_exists = pathlib.Path.is_file, pathlib.Path.exists

    def _hidden(path: pathlib.Path) -> bool:
        try:
            return path.resolve() == target
        except OSError:
            return False

    pathlib.Path.is_file = lambda self, *a, **k: False if _hidden(self) else real_is_file(self)
    pathlib.Path.exists = lambda self, *a, **k: False if _hidden(self) else real_exists(self)
    try:
        yield
    finally:
        pathlib.Path.is_file, pathlib.Path.exists = real_is_file, real_exists


@dataclass
class Env:
    database_url: str
    run_dir: Path
    llm_url: str
    set_keys: dict[str, str] = field(default_factory=dict)
    removed_keys: list[str] = field(default_factory=list)


def prepare_env(database_url: str, run_dir: Path, llm_url: str) -> Env:
    import base64

    for key in list(os.environ):
        # AI_MAX_TOKENS_BY_PROMPT is a Topic 2 flag (output token limits), not a secret
        if key != "AI_MAX_TOKENS_BY_PROMPT" and any(h in key.upper() for h in SECRET_HINTS):
            os.environ.pop(key)
    env = Env(database_url, run_dir, llm_url)
    env.removed_keys = []  # names only were checked; nothing printed
    values = {
        "DATABASE_URL": database_url,
        "PIPELINE_TIMERS": "1",
        "MATCHING_V2_ENABLED": "true",
        "AI_CHAINS_ENABLED": "true",
        "GROQ_ZDR_CONFIRMED": "false",
        "RAG_ENABLED": "false",
        "SEARCH_REFRESH_ON_SAVE": "true",
        "SEARCH_MODEL_PATH": str(E5_SNAPSHOT),
        "UPLOADS_DIR": str(run_dir / "uploads"),
        "CORS_ORIGINS": "http://localhost:5173",
        "SOCIAL_TOKEN_ENCRYPTION_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode(),
        "LLM_PROVIDER": "openai_compatible", "LLM_BASE_URL": llm_url, "LLM_MODEL": "fake-llm",
        "LLM_API_KEY": FAKE_KEY,
        "LLM_FALLBACK_PROVIDER": "openai_compatible", "LLM_FALLBACK_BASE_URL": llm_url,
        "LLM_FALLBACK_MODEL": "fake-llm", "LLM_FALLBACK_API_KEY": FAKE_KEY,
        "OUTPUT01_BUNDLE_DIR": str(MODELS / "output01" / "bundle"),
        "OUTPUT01_ENCODER_DIR": str(E5_SNAPSHOT),
        "OUTPUT02_BUNDLE_DIR": str(MODELS / "output02" / "bundle"),
        "OUTPUT03_BUNDLE_DIR": str(MODELS / "output03" / "bundle"),
        "OUTPUT02_PYTHON": str(RUNTIMES / "output02_py312" / "Scripts" / "python.exe"),
        "OUTPUT03_PYTHON": str(RUNTIMES / "output03_py312" / "Scripts" / "python.exe"),
        "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    os.environ.update(values)
    env.set_keys = values
    (run_dir / "uploads").mkdir(parents=True, exist_ok=True)
    return env


def import_app(env: Env) -> Any:
    """Import the FastAPI app with the root .env hidden, then verify the settings."""
    before = set(os.environ)
    with dotenv_hidden():
        import app.integrations.social_oauth.config  # noqa: F401  (copies .env when visible)
        import app.integrations.social_oauth.youtube  # noqa: F401
        import app.main as main
        for mod in ("app.integrations.bsky", "app.integrations.instagram.instagram_api_all_fields"):
            with contextlib.suppress(Exception):
                __import__(mod)
    from app.core.config import get_settings, settings

    added = set(os.environ) - before
    problems = []
    if added:
        problems.append(f"os.environ gained {len(added)} keys during import")
    if get_settings() is not settings:
        problems.append("settings singleton changed")
    if settings.database_url != env.database_url:
        problems.append("database_url is not the clone")
    for slot in ("llm", "llm_fallback"):
        if getattr(settings, f"{slot}_base_url") != env.llm_url:
            problems.append(f"{slot} base_url is not the fake LLM")
        key = getattr(settings, f"{slot}_api_key")
        if key is None or key.get_secret_value() != FAKE_KEY:
            problems.append(f"{slot} key is not the fake key")
    if problems:
        raise HarnessError("unsafe settings, refusing to run: " + "; ".join(problems))
    return main.app


# ---------------------------------------------------------------- login override

@dataclass
class Session_:
    user_id: Any = None


CURRENT = Session_()


def install_login_override(app: Any) -> None:
    from app.api.deps import get_current_user
    from app.database.session import get_db
    from app.models.user import User
    from fastapi import Depends, HTTPException
    from sqlalchemy.orm import Session

    def fixture_user(db: Session = Depends(get_db)) -> User:  # noqa: B008
        user = db.get(User, CURRENT.user_id) if CURRENT.user_id else None
        if user is None:
            raise HTTPException(status_code=401, detail="no fixture user")
        return user

    app.dependency_overrides[get_current_user] = fixture_user


# ---------------------------------------------------------------- YouTube stubs (Google only)

@dataclass
class YouTubeStub:
    recorded: dict[str, dict[str, Any]] = field(default_factory=dict)  # channel_id -> recording
    by_handle: dict[str, str] = field(default_factory=dict)
    by_state: dict[str, str] = field(default_factory=dict)
    calls: dict[str, int] = field(default_factory=dict)

    def add(self, handle: str, channel_id: str, recording: dict[str, Any]) -> None:
        self.by_handle[handle.lstrip("@").lower()] = channel_id
        self.recorded[channel_id] = recording

    def _count(self, name: str) -> None:
        self.calls[name] = self.calls.get(name, 0) + 1

    def install(self) -> None:
        from app.integrations.social_oauth import youtube as yt
        from google.oauth2.credentials import Credentials

        stub = self

        def lookup(handle: str, *a: Any, **k: Any) -> dict:
            stub._count("public_lookup")
            ch = stub.by_handle[handle.lstrip("@").lower()]
            stub._pending = ch
            title = stub.recorded[ch]["channel"]["snippet"]["title"]
            return {"selected": {"channel_id": ch, "title": title, "thumbnail_url": None}}

        def auth_request(state: str, redirect_uri: str | None = None, *a: Any, **k: Any):
            stub._count("authorization_request")
            return f"https://accounts.google.invalid/o/oauth2/auth?state={state}", "t5-verifier"

        def credentials(*a: Any, code: str | None = None, state: str | None = None, **k: Any):
            stub._count("token_exchange")
            channel = stub.by_state[state or ""]
            return Credentials(token=f"t5-fake-{channel}", refresh_token="t5-fake-refresh",
                               token_uri="https://oauth2.googleapis.invalid/token",
                               client_id="t5-fake-client", client_secret="t5-fake-secret",
                               scopes=["https://www.googleapis.com/auth/youtube.readonly"],
                               expiry=(datetime.now(UTC) + timedelta(hours=1)).replace(tzinfo=None))

        def verify(creds: Any, *a: Any, **k: Any) -> dict:
            stub._count("verify_channel")
            ch = creds.token.removeprefix("t5-fake-")
            c = stub.recorded[ch]["channel"]
            return {"channel_id": ch, "title": c["snippet"]["title"],
                    "statistics": c["statistics"]}

        def data(creds: Any, channel_id: str, *a: Any, **k: Any) -> dict:
            stub._count("data_api")
            rec = stub.recorded[channel_id]
            videos = rec["videos"]
            return {"status": "success", "channel": rec["channel"],
                    "uploads_playlist_id": rec["channel"]["contentDetails"]["relatedPlaylists"][
                        "uploads"],
                    "playlist_items": {"available": True, "items": [], "pages": 1,
                                       "truncated": False, "error": None},
                    "videos": videos,
                    "video_collection": {"available": True, "items": videos, "error": None},
                    "comments": {},
                    "playlists": {"available": False, "latency_ms": 0.0, "items": [],
                                  "error": "not recorded (T5 harness)"},
                    "collection_config": {"max_videos": len(videos),
                                          "max_comment_threads_per_video": 0, "max_playlists": 0},
                    "collection_timestamp": datetime.now(UTC).isoformat()}

        def analytics(*a: Any, **k: Any) -> dict:
            stub._count("analytics")
            return {"status": "error", "api_version": "v2", "reports": None,
                    "error": "not recorded (T5 harness)"}

        def transcripts(*a: Any, **k: Any) -> dict:
            stub._count("transcripts")
            return {"status": "skipped", "reason": "not recorded (T5 harness)", "top_n": 0,
                    "selection_method": "view_count_desc", "videos": [], "latency_ms": 0.0}

        real_auth = auth_request

        def auth_and_remember(state: str, redirect_uri: str | None = None, *a: Any, **k: Any):
            # the state is created right after the lookup of the handle being connected
            stub.by_state[state] = stub._pending
            return real_auth(state, redirect_uri)

        yt.youtube_public_lookup = lookup
        yt.youtube_authorization_request = auth_and_remember
        yt.youtube_credentials_from_callback = credentials
        yt.verify_authorized_channel = verify
        yt.collect_youtube_data = data
        yt.collect_youtube_analytics_for_videos = analytics
        yt.collect_youtube_transcripts = transcripts

    _pending: str = ""


# ---------------------------------------------------------------- explanation modes

def set_explain_mode(mode: str) -> None:
    """'production': routing decides (ZDR off: template for non-synthetic data).
    'llm': GROQ_ZDR_CONFIRMED=true in this process only, so routing sends non-synthetic pairs
    to the fallback slot (the fake LLM). Both slots are the fake LLM in either mode."""
    from app.core.config import settings
    from app.services import match_explanation

    settings.groq_zdr_confirmed = mode == "llm"
    match_explanation._default_cache = None  # a fresh cache: no answer carried across modes


# ---------------------------------------------------------------- ML steps (worker environment)

WORKER_PY = RUNTIMES / "worker_py312" / "Scripts" / "python.exe"


def run_ml(step: str, arg: str | None = None, timeout_s: int = 1800) -> dict[str, Any]:
    """Run hpc/t5/flows/ml_step.py in the worker venv (torch, as the worker image); its spans
    nest under the current span. Returns the step's JSON result; raises on failure with the
    tail of stderr (no environment values are printed by ml_step)."""
    from hpc.profiling import spans

    if not WORKER_PY.is_file():
        raise HarnessError(f"worker venv missing: {WORKER_PY}")
    if os.environ.get("T5_WORKER_WARM") == "1":  # P14 W1: the long-lived worker process
        return WARM.call(step, arg, timeout_s)
    try:  # the parent runs under frozen_date; the child's start stamp is real time
        from freezegun.api import real_time as wall_now
    except ImportError:
        wall_now = time.time
    spans.flush()
    cur = spans.current()
    env = dict(os.environ, PIPELINE_PARENT_SPAN=getattr(cur, "name", "") or "",
               PIPELINE_PARENT_SPAN_ID=getattr(cur, "span_id", "") or "",
               T5_SPAWN_TS=repr(wall_now()), PYTHONIOENCODING="utf-8")
    r = subprocess.run([str(WORKER_PY), "-X", "utf8", str(Path(__file__).with_name("ml_step.py")),
                        step, *([arg] if arg else [])], cwd=BACKEND, env=env,
                       capture_output=True, text=True, encoding="utf-8", timeout=timeout_s)
    lines = [x for x in r.stdout.splitlines() if x.startswith('{"ok"')]
    if r.returncode != 0 or not lines:
        raise HarnessError(f"ML step {step} exit {r.returncode}: {r.stderr.strip()[-600:]}")
    return json.loads(lines[-1])["result"]


class WarmWorker:
    """T5_WORKER_WARM: one ml_step.py --serve process in the worker venv for a whole flow run
    (models and child runtimes stay loaded). start() waits for its ready line; call() sends one
    step and reads its result; stop() ends it. Peak RSS covers the process and its children
    (the Output02/03 interpreters), sampled with psutil after every request."""

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.info: dict[str, Any] = {}
        self.peak_rss_mb = 0.0
        self.requests: list[dict[str, Any]] = []

    def _sample(self) -> None:
        try:
            import psutil

            root = psutil.Process(self.proc.pid)
            total = root.memory_info().rss + sum(
                c.memory_info().rss for c in root.children(recursive=True))
            self.peak_rss_mb = max(self.peak_rss_mb, total / 2**20)
        except Exception:
            pass

    def start(self) -> dict[str, Any]:
        if self.proc is not None:
            return self.info
        try:
            from freezegun.api import real_time as wall_now
        except ImportError:
            wall_now = time.time
        from hpc.profiling import spans

        spans.flush()
        cur = spans.current()
        env = dict(os.environ, PIPELINE_PARENT_SPAN=getattr(cur, "name", "") or "",
                   PIPELINE_PARENT_SPAN_ID=getattr(cur, "span_id", "") or "",
                   T5_SPAWN_TS=repr(wall_now()), PYTHONIOENCODING="utf-8")
        t0 = time.perf_counter()
        err = open(Path(os.environ.get("T5_RUN_DIR", str(REPO))) / "warm_worker.err", "w",
                   encoding="utf-8")
        self.proc = subprocess.Popen(
            [str(WORKER_PY), "-X", "utf8", str(Path(__file__).with_name("ml_step.py")),
             "--serve"], cwd=BACKEND, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=err, text=True, encoding="utf-8", bufsize=1)
        line = self._read('{"ready"')
        self.info = {**json.loads(line), "start_s": round(time.perf_counter() - t0, 3),
                     "pid": self.proc.pid}
        self._sample()
        return self.info

    def _read(self, prefix: str) -> str:
        assert self.proc is not None and self.proc.stdout is not None
        for line in self.proc.stdout:
            if line.startswith(prefix):
                return line
        raise HarnessError(f"warm worker ended (exit {self.proc.poll()}); see warm_worker.err")

    def call(self, step: str, arg: str | None, timeout_s: int = 1800) -> Any:
        self.start()
        assert self.proc is not None and self.proc.stdin is not None
        t0 = time.perf_counter()
        self.proc.stdin.write(json.dumps({"step": step, "arg": arg}) + "\n")
        self.proc.stdin.flush()
        out = json.loads(self._read('{"ok"'))
        self._sample()
        self.requests.append({"step": step, "seconds": out.get("seconds"),
                              "round_trip_s": round(time.perf_counter() - t0, 3)})
        return out["result"]

    def stop(self) -> dict[str, Any]:
        if self.proc is None:
            return {}
        stopped: dict[str, Any] = {}
        try:
            self._sample()
            self.proc.stdin.write(json.dumps({"step": "shutdown"}) + "\n")
            self.proc.stdin.flush()
            stopped = json.loads(self._read('{"stopped"'))
            self.proc.wait(timeout=60)
        except Exception:
            self.proc.kill()
        out = {**self.info, "requests": self.requests,
               "peak_rss_tree_mb": round(self.peak_rss_mb, 1),
               "peak_rss_process_mb": stopped.get("peak_rss_mb")}
        self.proc, self.info, self.requests, self.peak_rss_mb = None, {}, [], 0.0
        return out


WARM = WarmWorker()


# ---------------------------------------------------------------- spans of a run

def load_spans(run_id: str) -> list[dict[str, Any]]:
    """The run's spans, including those of child processes (<run_id>.<pid>.jsonl)."""
    folder = REPO / "profiles" / "spans"
    out = []
    for path in [folder / f"{run_id}.jsonl", *sorted(folder.glob(f"{run_id}.*.jsonl"))]:
        if path.is_file():
            out += [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()
                    if x.strip()]
    return out
