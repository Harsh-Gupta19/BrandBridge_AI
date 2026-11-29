"""Unit-test setup shared by the Output01/02/03 runtime tests.

Their frozen code lives in `<repo>/experiments/` (outside the backend package); the same helper the
runtimes use appends the repository root to `sys.path` after the backend's own entries.

The fixture tests of the ML packages need optional extras that the base requirements (and CI's
`requirements-dev.txt`) do not install: torch and pyarrow (`requirements-ml.txt`). Without them
those test files are not collected, and the pytest header says so.
"""

from importlib.util import find_spec

import pytest

from app.ml.inference.repository_path import ensure_experiments_importable

ensure_experiments_importable()


@pytest.fixture(autouse=True)
def _fresh_llm_clients():
    """HPC P9 O1 (AI_CLIENT_CACHE): tests replace ``init_chat_model`` with fakes, so a client
    cached by one test must never reach the next."""
    from app.ai.llm import provider

    provider.clear_client_cache()
    yield
    provider.clear_client_cache()


@pytest.fixture
def content_db(monkeypatch):
    """SQLite session with the content-intelligence tables (tests/support/content_db.py)."""
    from tests.support.content_db import open_session

    engine, session = open_session(monkeypatch)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()

OPTIONAL_EXTRAS = {
    "test_output01_ac_runtime.py": ("torch", "pyarrow"),
    "test_output02_commercial.py": ("pyarrow",),
    "test_output03_language.py": ("pyarrow",),
}
_missing = {
    name: [module for module in modules if find_spec(module) is None]
    for name, modules in OPTIONAL_EXTRAS.items()
}
collect_ignore = [name for name, missing in _missing.items() if missing]


def pytest_report_header(config):
    if collect_ignore:
        return [
            "not collected (optional ML extras missing): "
            + ", ".join(f"{name} needs {'/'.join(_missing[name])}" for name in collect_ignore)
        ]
    return []
