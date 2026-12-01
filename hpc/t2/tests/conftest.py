"""Shared set-up for the HPC Topic 2 tests: import paths and the mock LLM server.

Run from the repository root with the backend virtualenv (Rule A: a dead DATABASE_URL):

    DATABASE_URL=postgresql+psycopg://x:x@127.0.0.1:1/x backend/.venv/bin/python -m pytest hpc/t2/tests
"""

import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
for path in (ROOT / "backend", ROOT / "hpc" / "t2" / "mock_llm"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))


@pytest.fixture(scope="session")
def base_url():
    """The mock LLM on a free 127.0.0.1 port, for the whole test session."""
    import server as mock
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(mock.app, host="127.0.0.1", port=0,
                                           log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}/v1"
    server.should_exit = True
    thread.join(timeout=5)
