"""Fake OpenAI-compatible LLM for profiling: fixed delay, schema-valid JSON, no network beyond
127.0.0.1, no real provider.

    python hpc/t5/fake_llm.py --port 18085 [--delay 1.85] [--error-rate 0]

Endpoints: POST /v1/chat/completions (also /chat/completions), GET /v1/models, GET /health.

Every completion sleeps ``delay`` seconds (default 1.85 s, the team's fixed LLM latency), then
answers with JSON that satisfies the request's schema:

- ``response_format = {"type": "json_schema", "json_schema": {"schema": ...}}``: the JSON object
  goes in ``choices[0].message.content``;
- ``tools`` with ``tool_choice`` naming a function (LangChain's function_calling fallback): the
  same object goes in ``message.tool_calls[0].function.arguments``;
- neither: a short plain-text reply.

Values are generated from the JSON schema: strings are short fixed English phrases without digits
(the explanation numbers check rejects digits that are not in the facts), respecting
minLength/maxLength/enum; numbers use the minimum (or 0); arrays use minItems; objects fill every
required property. ``--error-rate p`` answers HTTP 503 for that share of requests (default 0, off).

Never logs request bodies (they carry prompts built from DB rows): only counts and timings.
Usable in-process: ``server = start(port=0)`` returns a running server (``server.url``, stop()).
"""

from __future__ import annotations

import argparse
import json
import random
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

DEFAULT_DELAY_S = 1.85
PHRASE = ("This creator suits the brief: the audience, content style and terms line up with what "
          "the campaign asks for, with no blocking rule.")


def value_for(schema: dict[str, Any], defs: dict[str, Any] | None = None, depth: int = 0) -> Any:
    """A minimal value that validates against ``schema`` (the subset Pydantic emits)."""
    defs = defs if defs is not None else schema.get("$defs", schema.get("definitions", {}))
    if depth > 12:
        return None
    if "$ref" in schema:
        return value_for(defs[schema["$ref"].split("/")[-1]], defs, depth + 1)
    if "const" in schema:
        return schema["const"]
    if "enum" in schema:
        return schema["enum"][0]
    for key in ("anyOf", "oneOf", "allOf"):
        if key in schema:
            options = [s for s in schema[key] if s.get("type") != "null"] or schema[key]
            return value_for(options[0], defs, depth + 1)
    if "default" in schema and schema.get("type") != "object":
        return schema["default"]
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "null")
    if kind == "object" or "properties" in schema:
        props = schema.get("properties", {})
        required = schema.get("required", list(props))
        return {name: value_for(props[name], defs, depth + 1) for name in required if name in props}
    if kind == "array":
        item = schema.get("items", {"type": "string"})
        return [value_for(item, defs, depth + 1) for _ in range(schema.get("minItems", 0))]
    if kind == "string":
        lo, hi = schema.get("minLength", 0), schema.get("maxLength", 400)
        text = PHRASE[:hi]
        while len(text) < lo:
            text = (text + " " + PHRASE)[:hi]
        return text
    if kind == "integer":
        return int(schema.get("minimum", schema.get("exclusiveMinimum", -1) + 1))
    if kind == "number":
        return float(schema.get("minimum", 0.0))
    if kind == "boolean":
        return False
    return None


def answer(body: dict[str, Any]) -> dict[str, Any]:
    fmt = body.get("response_format") or {}
    message: dict[str, Any] = {"role": "assistant", "content": None}
    if fmt.get("type") == "json_schema":
        schema = (fmt.get("json_schema") or {}).get("schema") or {}
        message["content"] = json.dumps(value_for(schema))
    elif body.get("tools"):
        choice = body.get("tool_choice")
        name = (choice.get("function") or {}).get("name") if isinstance(choice, dict) else None
        tool = next((t for t in body["tools"] if (t.get("function") or {}).get("name") == name),
                    body["tools"][0])
        fn = tool.get("function") or {}
        message["tool_calls"] = [{
            "id": f"call_{uuid.uuid4().hex[:12]}", "type": "function",
            "function": {"name": fn.get("name"),
                         "arguments": json.dumps(value_for(fn.get("parameters") or {}))},
        }]
    elif fmt.get("type") == "json_object":
        message["content"] = json.dumps({"summary": PHRASE})
    else:
        message["content"] = PHRASE
    return {
        "id": f"chatcmpl-fake-{uuid.uuid4().hex[:16]}", "object": "chat.completion",
        "created": int(time.time()), "model": body.get("model") or "fake-llm",
        "choices": [{"index": 0, "message": message,
                     "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


class _Handler(BaseHTTPRequestHandler):
    server: FakeLLMServer

    def log_message(self, *args: Any) -> None:  # no request lines (they may carry ids)
        return None

    def _send(self, code: int, payload: dict[str, Any]) -> None:
        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/").endswith("/models"):
            self._send(200, {"object": "list", "data": [{"id": "fake-llm", "object": "model"}]})
        elif self.path.startswith("/health"):
            self._send(200, {"ok": True, **self.server.stats()})
        else:
            self._send(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:  # noqa: N802
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send(404, {"error": {"message": "not found"}})
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        started = time.perf_counter()
        time.sleep(self.server.delay)
        if self.server.error_rate and self.server.rng.random() < self.server.error_rate:
            self.server.count("errors")
            self._send(503, {"error": {"message": "injected error", "type": "server_error"}})
            return
        self.server.count("ok", time.perf_counter() - started)
        self._send(200, answer(body))


class FakeLLMServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, delay: float, error_rate: float, seed: int = 7) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.delay, self.error_rate = delay, error_rate
        self.rng = random.Random(seed)
        self._lock = threading.Lock()
        self._stats = {"ok": 0, "errors": 0, "seconds": 0.0}
        self.thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/v1"

    def count(self, key: str, seconds: float = 0.0) -> None:
        with self._lock:
            self._stats[key] += 1
            self._stats["seconds"] += seconds

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._stats)

    def stop(self) -> None:
        self.shutdown()
        self.server_close()


def start(port: int = 0, delay: float = DEFAULT_DELAY_S, error_rate: float = 0.0) -> FakeLLMServer:
    server = FakeLLMServer(port, delay, error_rate)
    server.thread = threading.Thread(target=server.serve_forever, name="fake-llm", daemon=True)
    server.thread.start()
    return server


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=18085)
    p.add_argument("--delay", type=float, default=DEFAULT_DELAY_S)
    p.add_argument("--error-rate", type=float, default=0.0)
    a = p.parse_args()
    server = FakeLLMServer(a.port, a.delay, a.error_rate)
    print(f"fake LLM on {server.url} (delay {a.delay} s, error rate {a.error_rate})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()
