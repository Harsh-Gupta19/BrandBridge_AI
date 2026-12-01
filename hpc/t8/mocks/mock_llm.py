"""Mock OpenAI-compatible chat endpoint for the Topic 8 test bed. No real model, no network.

Answers POST /v1/chat/completions after MOCK_LLM_DELAY_S (default 1.85 s, the plan's measured
median). If the request asks for structured output (response_format json_schema, or a forced
tool call) the answer is the smallest JSON that is valid against that schema, so the chains
parse it; otherwise a short sentence. The delay is an asyncio sleep, so concurrent requests
overlap like a remote provider's would.

    uvicorn mock_llm:app --app-dir hpc/t8/mocks --port 8901
    # then LLM_BASE_URL=http://127.0.0.1:8901/v1  LLM_FALLBACK_BASE_URL=same
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from typing import Any

from fastapi import FastAPI, Request

DELAY_S = float(os.environ.get("MOCK_LLM_DELAY_S", "1.85"))
TEXT = "Mock answer for load testing."

app = FastAPI(title="mock-llm")
_stats = {"calls": 0}


def instance(schema: dict[str, Any], defs: dict[str, Any] | None = None) -> Any:
    """The smallest value that satisfies ``schema`` (the subset of JSON Schema chains use)."""
    defs = defs if defs is not None else schema.get("$defs", schema.get("definitions", {}))
    if "$ref" in schema:
        return instance(defs.get(schema["$ref"].split("/")[-1], {}), defs)
    if "const" in schema:
        return schema["const"]
    if "enum" in schema:
        return schema["enum"][0]
    for key in ("anyOf", "oneOf", "allOf"):
        if schema.get(key):
            options = [s for s in schema[key] if s.get("type") != "null"] or schema[key]
            return instance(options[0], defs)
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "null")
    if kind == "object" or "properties" in schema:
        props = schema.get("properties", {})
        return {name: instance(props[name], defs) for name in schema.get("required", props)}
    if kind == "array":
        count = schema.get("minItems", 0)
        return [instance(schema.get("items", {}), defs) for _ in range(count)]
    if kind == "string":
        return TEXT[: schema["maxLength"]] if "maxLength" in schema else TEXT
    if kind == "integer":
        return int(schema.get("minimum", 0))
    if kind == "number":
        return float(schema.get("minimum", 0))
    if kind == "boolean":
        return False
    return None


def _message(body: dict[str, Any]) -> tuple[dict[str, Any], str]:
    fmt = body.get("response_format") or {}
    if fmt.get("type") == "json_schema":
        schema = fmt.get("json_schema", {}).get("schema", {})
        return {"role": "assistant", "content": json.dumps(instance(schema))}, "stop"
    if fmt.get("type") == "json_object":
        return {"role": "assistant", "content": "{}"}, "stop"
    tools = body.get("tools") or []
    if tools:
        choice = body.get("tool_choice")
        name = choice["function"]["name"] if isinstance(choice, dict) else None
        tool = next((t for t in tools if t["function"]["name"] == name), tools[0])
        call = {
            "id": f"call_{uuid.uuid4().hex[:12]}",
            "type": "function",
            "function": {
                "name": tool["function"]["name"],
                "arguments": json.dumps(instance(tool["function"].get("parameters", {}))),
            },
        }
        return {"role": "assistant", "content": None, "tool_calls": [call]}, "tool_calls"
    return {"role": "assistant", "content": TEXT}, "stop"


@app.post("/v1/chat/completions")
async def chat(request: Request) -> dict[str, Any]:
    body = await request.json()
    _stats["calls"] += 1
    await asyncio.sleep(DELAY_S)
    message, finish = _message(body)
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:16]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": body.get("model", "mock"),
        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
    }


@app.get("/stats")
def stats() -> dict[str, int]:
    return _stats
