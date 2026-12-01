"""Mock LLM (HPC Topic 2, P5): an OpenAI-compatible ``/v1/chat/completions`` with realistic timing.

Why: we measure and optimise everything *around* the model (client set-up, retries, parallel
calls, prompt and answer length) without spending Gemini quota or sending real data anywhere.
The timing follows the anatomy of a real call:

    TTFT   = queue wait + MOCK_LLM_TTFT_MS + prompt_tokens × MOCK_LLM_PREFILL_MS_PER_1K / 1000
    decode = output_tokens × MOCK_LLM_TOKEN_MS          (one token at a time, like a real model)

Replies are **schema-valid** and pass BrandBridge's own checks, so the app follows its normal
path rather than its fallbacks:

- ``response_format`` ``json_schema`` → JSON content matching the schema;
- ``tools`` (function calling) → one ``tool_calls`` entry with JSON arguments;
- free text is made of digit-free words taken from the prompt (so "every number must come from
  the facts" checks pass), citation lists copy ids like ``c1`` found in the prompt, and a
  ``clauses`` list echoes the prompt's ``<clauses>`` lines (agreement draft).

Errors can be injected at a rate (env, or per request with a header):
``timeout`` (sleeps MOCK_LLM_TIMEOUT_SLEEP_S), ``429``, ``400``, ``422``, ``500``, ``503``,
``invalid_json`` (cut-off JSON), ``reject_json_schema`` (400 only when ``json_schema`` is asked:
the method fallback path), ``runaway`` (the reply never ends: it is written until ``max_tokens``
and cut there with ``finish_reason: length``, like the looping brief prompt on Kaggle, O5).

Settings (env, prefix ``MOCK_LLM_``) and per-request header overrides (``X-Mock-…``):

    MOCK_LLM_TTFT_MS=300            X-Mock-Ttft-Ms
    MOCK_LLM_TOKEN_MS=25            X-Mock-Token-Ms
    MOCK_LLM_PREFILL_MS_PER_1K=0    X-Mock-Prefill-Ms-Per-1k
    MOCK_LLM_OUTPUT_TOKENS=         X-Mock-Output-Tokens   (default: the schema's profile)
    MOCK_LLM_ERROR=                 X-Mock-Error
    MOCK_LLM_ERROR_RATE=1.0         X-Mock-Error-Rate      (0..1, used when an error is set)
    MOCK_LLM_ERROR_MODELS=          X-Mock-Error-Models    (comma list: only these models fail)
    MOCK_LLM_ERROR_EVERY=0          X-Mock-Error-Every     (n: exactly every n-th request fails)
    MOCK_LLM_MAX_CONCURRENCY=0      (0 = unlimited; >0 queues requests like a busy GPU)
    MOCK_LLM_REJECT_STATUS=400      X-Mock-Reject-Status   (status for reject_json_schema)
    MOCK_LLM_ERROR_LATENCY_MS=0     X-Mock-Error-Latency-Ms (an error reply's delay: a real
                                                           provider's round trip, O4)
    MOCK_LLM_TIMEOUT_SLEEP_S=30
    MOCK_LLM_SEED=0

Usage is returned like OpenAI (``prompt_tokens``, ``completion_tokens``) plus Groq-style
``queue_time`` / ``prompt_time`` / ``completion_time`` (seconds). Tokens are estimated as
characters ÷ 4. Run it on 127.0.0.1 only (see README.md).
"""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
import json
import os
import random
import re
import threading
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse

CHARS_PER_TOKEN = 4
# Output length per schema / tool name, in tokens (roughly what the real prompts ask for).
PROFILES: dict[str, int] = {
    "AnswerOutput": 120,          # RAG answer, <= 120 words
    "ExplanationOutput": 60,      # one sentence
    "ProposalDraftOutput": 220,
    "AgreementDraftOutput": 300,
    "BriefDraftOutput": 150,
}
DEFAULT_TOKENS = 100
FALLBACK_WORDS = ("brand creator campaign audience content quality engagement story launch "
                  "product review style reach trust guideline partner").split()
WORD = re.compile(r"[A-Za-z][A-Za-z'-]{2,}")
CITATION = re.compile(r"\[?\b(c\d+)\b\]?")
ERRORS = {"timeout", "429", "400", "422", "500", "503", "invalid_json", "reject_json_schema",
          "runaway"}
RUNAWAY_TOKENS = 4096  # a runaway reply without max_tokens stops here


@dataclass
class Config:
    ttft_ms: float
    token_ms: float
    prefill_ms_per_1k: float
    output_tokens: int | None
    error: str | None
    error_rate: float
    timeout_sleep_s: float


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(f"MOCK_LLM_{name}")
    return value if value not in (None, "") else default


def request_config(headers: Any) -> Config:
    def pick(header: str, env: str, default: str | None) -> str | None:
        return headers.get(header) or _env(env, default)

    tokens = pick("x-mock-output-tokens", "OUTPUT_TOKENS", None)
    error = pick("x-mock-error", "ERROR", None)
    return Config(
        ttft_ms=float(pick("x-mock-ttft-ms", "TTFT_MS", "300")),
        token_ms=float(pick("x-mock-token-ms", "TOKEN_MS", "25")),
        prefill_ms_per_1k=float(pick("x-mock-prefill-ms-per-1k", "PREFILL_MS_PER_1K", "0")),
        output_tokens=int(tokens) if tokens else None,
        error=error.lower() if error else None,
        error_rate=float(pick("x-mock-error-rate", "ERROR_RATE", "1.0")),
        timeout_sleep_s=float(_env("TIMEOUT_SLEEP_S", "30")),
    )


_rng = random.Random(int(_env("SEED", "0")))
_rng_lock = threading.Lock()
_max_concurrency = int(_env("MAX_CONCURRENCY", "0"))
_slots: asyncio.Semaphore | None = None
stats = {"requests": 0, "errors": 0, "in_flight": 0, "max_in_flight": 0}


def _roll(rate: float) -> bool:
    with _rng_lock:
        return _rng.random() < rate


def estimate_tokens(text: str) -> int:
    return max(1, round(len(text) / CHARS_PER_TOKEN))


def message_text(messages: list[dict[str, Any]]) -> str:
    parts = []
    for message in messages:
        content = message.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):  # [{"type": "text", "text": ...}]
            parts.extend(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return "\n".join(parts)


# ---- schema-valid content ---------------------------------------------------------------------


class Filler:
    """Produces digit-free words from the prompt, in order, so the output looks related to it."""

    def __init__(self, prompt: str) -> None:
        words = [w for w in WORD.findall(prompt) if not any(ch.isdigit() for ch in w)]
        self.words = words[-400:] or FALLBACK_WORDS
        self.citations = list(dict.fromkeys(CITATION.findall(prompt)))
        block = re.search(r"<clauses>\n(.*?)\n</clauses>", prompt, re.DOTALL)
        self.clauses = [line for line in block.group(1).splitlines() if line.strip()] \
            if block else []
        self.i = 0

    def text(self, chars: int) -> str:
        out: list[str] = []
        size = 0
        while size < chars:
            word = self.words[self.i % len(self.words)]
            self.i += 1
            out.append(word)
            size += len(word) + 1
        sentence = " ".join(out)[: max(1, chars)].rstrip()
        return (sentence[:1].upper() + sentence[1:]).rstrip(",;:") + "."


def _resolve(schema: dict[str, Any], root: dict[str, Any]) -> dict[str, Any]:
    while "$ref" in schema:
        ref = schema["$ref"].split("/")[-1]
        schema = (root.get("$defs") or root.get("definitions") or {}).get(ref, {})
    return schema


def _free_text_slots(schema: dict[str, Any], root: dict[str, Any]) -> int:
    """How many free-text strings ``build`` will write (to share the token budget)."""
    schema = _resolve(schema, root)
    options = schema.get("anyOf") or schema.get("oneOf")
    if options:
        non_null = [o for o in options if _resolve(o, root).get("type") != "null"]
        return _free_text_slots(non_null[0], root) if non_null else 0
    kind = schema.get("type")
    if kind == "object":
        return sum(_free_text_slots(p, root) for p in (schema.get("properties") or {}).values())
    if kind == "string" and "enum" not in schema and "format" not in schema \
            and "const" not in schema:
        return 1
    return 0


def build(schema: dict[str, Any], root: dict[str, Any], filler: Filler, chars_per_slot: int,
          name: str = "") -> Any:
    schema = _resolve(schema, root)
    if "const" in schema:
        return schema["const"]
    if "enum" in schema:
        return schema["enum"][0]
    options = schema.get("anyOf") or schema.get("oneOf")
    if options:
        non_null = [o for o in options if _resolve(o, root).get("type") != "null"]
        has_null = len(non_null) < len(options)
        # optional numbers / dates / enums stay null: always valid, nothing to ground
        if has_null and _resolve(non_null[0], root).get("type") not in ("string", "array",
                                                                        "object"):
            return None
        if has_null and "format" in _resolve(non_null[0], root):
            return None
        return build(non_null[0], root, filler, chars_per_slot, name)
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "null")
    if kind == "object":
        props = schema.get("properties") or {}
        return {key: build(sub, root, filler, chars_per_slot, key) for key, sub in props.items()}
    if kind == "array":
        items = _resolve(schema.get("items") or {}, root)
        if "citation" in name.lower():
            return filler.citations[:2] or (["c1"] if items.get("type") == "string" else [])
        if name == "clauses" and filler.clauses:
            return list(filler.clauses)
        count = schema.get("minItems", 0)
        if items.get("type") == "string" and "enum" not in items:
            count = max(count, 1)
        return [build(items, root, filler, chars_per_slot, name) for _ in range(count)]
    if kind == "string":
        if schema.get("format") == "date":
            return "2026-12-01"
        if schema.get("format") in ("date-time", "datetime"):
            return "2026-12-01T00:00:00Z"
        if schema.get("format") == "uuid":
            return str(uuid.UUID(int=0))
        limit = schema.get("maxLength") or 10_000
        return filler.text(min(limit, max(schema.get("minLength", 1), chars_per_slot)))[:limit]
    if kind == "integer":
        return int(schema.get("minimum", 0))
    if kind == "number":
        return float(schema.get("minimum", 0.5 if schema.get("maximum", 1) <= 1 else 0))
    if kind == "boolean":
        return False
    return None


def structured_payload(schema: dict[str, Any], prompt: str, target_tokens: int) -> str:
    filler = Filler(prompt)
    skeleton = json.dumps(build(schema, schema, Filler(""), 1))
    slots = max(1, _free_text_slots(schema, schema))
    budget = max(8, target_tokens * CHARS_PER_TOKEN - len(skeleton))
    return json.dumps(build(schema, schema, filler, budget // slots), ensure_ascii=False)


def plan_reply(body: dict[str, Any], prompt: str, config: Config) -> dict[str, Any]:
    """What to send back: text or a tool call, and its finish reason."""
    response_format = body.get("response_format") or {}
    tools = body.get("tools") or []
    schema, name, tool = None, None, None
    if response_format.get("type") == "json_schema":
        spec = response_format.get("json_schema") or {}
        schema, name = spec.get("schema") or {}, spec.get("name")
    elif tools:
        chosen = body.get("tool_choice")
        wanted = chosen.get("function", {}).get("name") if isinstance(chosen, dict) else None
        tool = next((t for t in tools if t.get("function", {}).get("name") == wanted), tools[0])
        schema, name = tool["function"].get("parameters") or {}, tool["function"]["name"]
    target = config.output_tokens or PROFILES.get(name or "", DEFAULT_TOKENS)
    limit = body.get("max_completion_tokens") or body.get("max_tokens")
    if config.error == "runaway":  # keeps writing until the limit cuts it
        target = int(limit or RUNAWAY_TOKENS) + 1
    if schema is not None:
        text = structured_payload(schema, prompt, target)
    elif response_format.get("type") == "json_object":
        text = json.dumps({"answer": Filler(prompt).text(target * CHARS_PER_TOKEN)})
    else:
        text = Filler(prompt).text(target * CHARS_PER_TOKEN)
    finish = "tool_calls" if tool else "stop"
    if limit and estimate_tokens(text) > int(limit):  # cut off, like a real model
        text, finish = text[: int(limit) * CHARS_PER_TOKEN], "length"
    if config.error == "invalid_json" and schema is not None:
        text = text[: max(1, len(text) // 2)]  # broken JSON
    return {"text": text, "tool": tool["function"]["name"] if tool else None, "finish": finish}


# ---- HTTP ------------------------------------------------------------------------------------

app = FastAPI(title="BrandBridge mock LLM (HPC Topic 2)")


def _error(status: int, message: str, kind: str) -> JSONResponse:
    stats["errors"] += 1
    return JSONResponse(status_code=status,
                        content={"error": {"message": message, "type": kind, "code": status}})


def _usage(prompt_tokens: int, completion_tokens: int, queue_s: float, prefill_s: float,
           decode_s: float) -> dict[str, Any]:
    return {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "queue_time": round(queue_s, 4), "prompt_time": round(prefill_s, 4),
            "completion_time": round(decode_s, 4),
            "total_time": round(queue_s + prefill_s + decode_s, 4)}


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, **stats}


@app.get("/metrics")
def metrics() -> PlainTextResponse:
    """A few vLLM-style Prometheus lines, so the P8 notebook's scraper and summary run
    against the mock (the Kaggle notebook's end-to-end test). Counters only, no histograms."""
    lines = [f'vllm:num_requests_running{{model_name="local"}} {stats["in_flight"]}',
             f'vllm:request_success_total{{model_name="local"}} {stats["requests"]}',
             'vllm:num_preemptions_total{model_name="local"} 0']
    return PlainTextResponse("\n".join(lines) + "\n")


@app.get("/v1/models")
def models() -> dict[str, Any]:
    return {"object": "list", "data": [{"id": "mock-llm", "object": "model", "owned_by": "hpc"}]}


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    global _slots
    body = await request.json()
    config = request_config(request.headers)
    stats["requests"] += 1
    messages = body.get("messages") or []
    prompt = message_text(messages)
    asks_schema = (body.get("response_format") or {}).get("type") == "json_schema"

    only = [m.strip() for m in (request.headers.get("x-mock-error-models")
                                or _env("ERROR_MODELS", "") or "").split(",") if m.strip()]
    eligible = config.error in ERRORS and not (only and body.get("model") not in only)
    every = int(request.headers.get("x-mock-error-every") or _env("ERROR_EVERY", "0"))
    if not eligible:
        error = None
    elif every:  # exactly every n-th eligible request fails (a fixed count, not a dice roll)
        stats["eligible"] = stats.get("eligible", 0) + 1
        error = config.error if stats["eligible"] % every == 0 else None
    else:
        error = config.error if _roll(config.error_rate) else None
    if error == "reject_json_schema" and not asks_schema:
        error = None
    if error and error != "timeout":
        delay_ms = float(request.headers.get("x-mock-error-latency-ms")
                         or _env("ERROR_LATENCY_MS", "0"))
        if delay_ms > 0:
            await asyncio.sleep(delay_ms / 1000)
    if error == "reject_json_schema":  # 400 by default; 422 like some OpenAI-compatible servers
        status = int(request.headers.get("x-mock-reject-status") or _env("REJECT_STATUS", "400"))
        return _error(status, "response_format json_schema is not supported", "invalid_request")
    if error == "400":
        return _error(400, "bad request", "invalid_request")
    if error in ("422", "429", "500", "503"):
        kinds = {"422": "unprocessable_entity", "429": "rate_limit_exceeded",
                 "500": "server_error", "503": "overloaded"}
        return _error(int(error), f"mock {error}", kinds[error])
    if error == "timeout":
        await asyncio.sleep(config.timeout_sleep_s)
    reply = plan_reply(body, prompt, replace_error(config, error))

    model = body.get("model") or "mock-llm"
    prompt_tokens = estimate_tokens(prompt)
    completion_tokens = estimate_tokens(reply["text"])
    prefill_s = config.ttft_ms / 1000 + prompt_tokens * config.prefill_ms_per_1k / 1_000_000
    decode_s = completion_tokens * config.token_ms / 1000
    created = int(time.time())
    completion_id = f"chatcmpl-mock-{uuid.uuid4().hex[:12]}"

    if _max_concurrency and _slots is None:
        _slots = asyncio.Semaphore(_max_concurrency)
    queued = time.perf_counter()
    if _slots is not None:
        await _slots.acquire()
    queue_s = time.perf_counter() - queued
    stats["in_flight"] += 1
    stats["max_in_flight"] = max(stats["max_in_flight"], stats["in_flight"])

    def release() -> None:
        stats["in_flight"] -= 1
        if _slots is not None:
            _slots.release()

    usage = _usage(prompt_tokens, completion_tokens, queue_s, prefill_s, decode_s)
    if not body.get("stream"):
        try:
            await asyncio.sleep(prefill_s + decode_s)
        finally:
            release()
        message: dict[str, Any] = {"role": "assistant", "content": None if reply["tool"]
                                   else reply["text"]}
        if reply["tool"]:
            message["tool_calls"] = [{"id": f"call_{uuid.uuid4().hex[:12]}", "type": "function",
                                      "function": {"name": reply["tool"],
                                                   "arguments": reply["text"]}}]
        return {"id": completion_id, "object": "chat.completion", "created": created,
                "model": model, "choices": [{"index": 0, "message": message,
                                             "finish_reason": reply["finish"]}],
                "usage": usage}

    include_usage = bool((body.get("stream_options") or {}).get("include_usage"))
    return StreamingResponse(
        _stream(reply, model, completion_id, created, prefill_s, config.token_ms, usage,
                include_usage, release),
        media_type="text/event-stream")


def replace_error(config: Config, error: str | None) -> Config:
    return Config(**{**config.__dict__, "error": error})


def _chunk(completion_id: str, created: int, model: str, delta: dict[str, Any],
           finish: str | None = None) -> str:
    payload = {"id": completion_id, "object": "chat.completion.chunk", "created": created,
               "model": model, "choices": [{"index": 0, "delta": delta,
                                            "finish_reason": finish}]}
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _stream(reply: dict[str, Any], model: str, completion_id: str, created: int,
                  prefill_s: float, token_ms: float, usage: dict[str, Any],
                  include_usage: bool, release) -> AsyncIterator[str]:
    try:
        await asyncio.sleep(prefill_s)  # time to first token
        text = reply["text"]
        pieces = [text[i:i + CHARS_PER_TOKEN] for i in range(0, len(text), CHARS_PER_TOKEN)]
        if reply["tool"]:
            yield _chunk(completion_id, created, model, {"role": "assistant", "tool_calls": [
                {"index": 0, "id": f"call_{uuid.uuid4().hex[:12]}", "type": "function",
                 "function": {"name": reply["tool"], "arguments": ""}}]})
        else:
            yield _chunk(completion_id, created, model, {"role": "assistant", "content": ""})
        for index, piece in enumerate(pieces):
            if index:
                await asyncio.sleep(token_ms / 1000)  # one token at a time
            if reply["tool"]:
                delta = {"tool_calls": [{"index": 0, "function": {"arguments": piece}}]}
            else:
                delta = {"content": piece}
            yield _chunk(completion_id, created, model, delta)
        yield _chunk(completion_id, created, model, {}, reply["finish"])
        if include_usage:
            payload = {"id": completion_id, "object": "chat.completion.chunk",
                       "created": created, "model": model, "choices": [], "usage": usage}
            yield f"data: {json.dumps(payload)}\n\n"
        yield "data: [DONE]\n\n"
    finally:
        release()


# ---- command line ------------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description="BrandBridge mock LLM (127.0.0.1 only)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()
    if not ipaddress.ip_address(args.host).is_loopback:
        raise SystemExit("The mock LLM runs on a loopback address only (127.0.0.1).")
    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
