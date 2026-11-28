"""The fake LLM answers schema-valid JSON without digits, as tool calls when asked, and never
errors unless error injection is switched on."""

from __future__ import annotations

import json
import urllib.request

from hpc.t5 import fake_llm


def _post(url: str, body: dict) -> tuple[int, dict]:
    req = urllib.request.Request(url + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


SCHEMA = {"type": "object", "required": ["summary", "tags", "score", "kind"],
          "properties": {"summary": {"type": "string", "minLength": 1, "maxLength": 400},
                         "tags": {"type": "array", "items": {"type": "string"}, "minItems": 2},
                         "score": {"type": "number", "minimum": 0.5},
                         "kind": {"enum": ["A", "B"]}}}


def test_values_follow_the_schema_and_carry_no_digits():
    value = fake_llm.value_for(SCHEMA)
    assert set(value) == {"summary", "tags", "score", "kind"}
    assert 1 <= len(value["summary"]) <= 400 and not any(c.isdigit() for c in value["summary"])
    assert len(value["tags"]) == 2 and value["score"] == 0.5 and value["kind"] == "A"
    assert fake_llm.value_for({"type": "string", "maxLength": 10}) == fake_llm.PHRASE[:10]


def test_server_answers_json_schema_and_tool_calls_after_the_delay():
    server = fake_llm.start(delay=0.05)
    try:
        status, out = _post(server.url, {"model": "m", "response_format": {
            "type": "json_schema", "json_schema": {"name": "X", "schema": SCHEMA}}})
        assert status == 200
        assert json.loads(out["choices"][0]["message"]["content"])["kind"] == "A"
        status, out = _post(server.url, {"model": "m", "tools": [
            {"type": "function", "function": {"name": "X", "parameters": SCHEMA}}],
            "tool_choice": {"type": "function", "function": {"name": "X"}}})
        call = out["choices"][0]["message"]["tool_calls"][0]["function"]
        assert call["name"] == "X" and json.loads(call["arguments"])["score"] == 0.5
        assert server.stats()["ok"] == 2 and server.stats()["errors"] == 0
    finally:
        server.stop()


def test_error_injection_is_off_by_default_and_works_when_on():
    server = fake_llm.start(delay=0.0, error_rate=1.0)
    try:
        status, out = _post(server.url, {"model": "m"})
        assert status == 503 and out["error"]["message"] == "injected error"
    finally:
        server.stop()
    assert fake_llm.FakeLLMServer.__init__.__defaults__ == (7,)  # only the seed has a default
    assert fake_llm.start.__defaults__[2] == 0.0  # error_rate default: off
