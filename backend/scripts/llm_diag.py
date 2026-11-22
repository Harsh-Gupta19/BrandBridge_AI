"""Diagnose which request fields Gemini's OpenAI-compatible endpoint accepts. No database.

Raw ``openai`` client (not LangChain), base URL and key from settings. One call per
variant, about 5 s apart. Prints status, exception type, the endpoint's error message,
finish_reason, usage and the start of the reply. Never prints the key.

Then shows the request bodies langchain-openai sends for the adapter's structured calls
(json_schema and function_calling), captured with an httpx request hook. Headers, which
carry the key, are not printed.

Run from backend/:
    python -m scripts.llm_diag
"""

from __future__ import annotations

import json
import sys
import time
from typing import Any

import httpx
import openai

from app.core.config import settings

MODEL = "gemini-3.5-flash-lite"
PAUSE_S = 5
MESSAGE = [{"role": "user", "content": "Reply with the word OK."}]
JSON_MESSAGE = [{"role": "user", "content": "Reply in JSON with status ANSWERED and answer OK."}]
SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["ANSWERED", "NOT_COVERED"]},
        "answer": {"type": "string"},
    },
    "required": ["status", "answer"],
    "additionalProperties": False,
}
TOOL = {
    "type": "function",
    "function": {
        "name": "give_answer",
        "description": "Return the answer.",
        "parameters": SCHEMA,
    },
}

VARIANTS: list[tuple[str, dict[str, Any]]] = [
    ("a baseline", {}),
    ("b max_tokens=400", {"max_tokens": 400}),
    ("c max_completion_tokens=400", {"max_completion_tokens": 400}),
    ("d reasoning_effort=low", {"reasoning_effort": "low"}),
    ("e temperature=0", {"temperature": 0}),
    ("f json_schema strict=true", {"response_format": {
        "type": "json_schema", "json_schema": {"name": "answer", "schema": SCHEMA, "strict": True}}}),
    ("g json_schema strict=false", {"response_format": {
        "type": "json_schema", "json_schema": {"name": "answer", "schema": SCHEMA, "strict": False}}}),
    ("h json_object", {"response_format": {"type": "json_object"}, "_messages": JSON_MESSAGE}),
    ("i tools + tool_choice=auto", {"tools": [TOOL], "tool_choice": "auto"}),
    ("j tools + forced tool, parallel_tool_calls=False", {
        "tools": [TOOL], "tool_choice": {"type": "function", "function": {"name": "give_answer"}},
        "parallel_tool_calls": False}),
]


def _client(**kwargs: Any) -> openai.OpenAI:
    return openai.OpenAI(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key.get_secret_value(),
        timeout=20,
        max_retries=0,
        **kwargs,
    )


def _error_message(exc: openai.APIStatusError) -> str:
    body = exc.body
    if isinstance(body, list) and body:
        body = body[0]
    if isinstance(body, dict):
        error = body.get("error", body)
        message = error.get("message") if isinstance(error, dict) else str(error)
    else:
        message = exc.message
    return " ".join(str(message).split())[:300]


def run_variant(client: openai.OpenAI, label: str, extra: dict[str, Any]) -> bool:
    extra = dict(extra)
    messages = extra.pop("_messages", MESSAGE)
    print(f"\n[{label}]")
    try:
        response = client.chat.completions.create(model=MODEL, messages=messages, **extra)
    except openai.APIStatusError as exc:
        print(f"  FAILED status={exc.status_code} type={type(exc).__name__}")
        print(f"  message: {_error_message(exc)}")
        return False
    except openai.APIError as exc:
        print(f"  FAILED status=None type={type(exc).__name__}")
        print(f"  message: {' '.join(str(exc).split())[:300]}")
        return False
    choice = response.choices[0]
    reply = choice.message.content or ""
    if choice.message.tool_calls:
        call = choice.message.tool_calls[0]
        reply = f"tool_call {call.function.name}({call.function.arguments})"
    usage = response.usage.model_dump(exclude_none=True) if response.usage else None
    print("  ok status=200")
    print(f"  finish_reason={choice.finish_reason} usage={usage}")
    print(f"  reply: {reply[:80]!r}")
    return True


def langchain_request_bodies() -> None:
    """The JSON bodies langchain-openai sends for the adapter's structured calls."""
    from langchain_core.messages import HumanMessage
    from langchain_openai import ChatOpenAI
    from pydantic import BaseModel

    from app.ai.llm.provider import model_kwargs

    class Answer(BaseModel):
        status: str
        answer: str

    bodies: list[dict[str, Any]] = []

    def capture(request: httpx.Request) -> None:
        try:
            bodies.append(json.loads(request.content or b"{}"))
        except ValueError:
            bodies.append({"unparsed_body_bytes": len(request.content or b"")})

    # The adapter's own arguments (app/ai/llm/provider.py), plus a hooked httpx client.
    kwargs = model_kwargs(settings)
    kwargs.pop("model_provider")
    kwargs["max_retries"] = 0
    model = ChatOpenAI(
        api_key=settings.llm_api_key.get_secret_value(),
        http_client=httpx.Client(event_hooks={"request": [capture]}),
        **kwargs,
    )
    for method in ("json_schema", "function_calling"):
        time.sleep(PAUSE_S)
        before = len(bodies)
        print(f"\n[langchain-openai body, method={method}]")
        try:
            model.with_structured_output(Answer, method=method).invoke(
                [HumanMessage(content="Reply with status ANSWERED and answer OK.")])
            print("  call ok")
        except openai.APIStatusError as exc:
            print(f"  call FAILED status={exc.status_code} type={type(exc).__name__}: "
                  f"{_error_message(exc)}")
        except Exception as exc:  # noqa: BLE001 - diagnostic output only
            print(f"  call FAILED type={type(exc).__name__}")
        for body in bodies[before:]:
            body.pop("messages", None)
            print("  body (messages omitted): " + json.dumps(body, ensure_ascii=False))


def main() -> int:
    if settings.llm_api_key is None:
        print("LLM_API_KEY is not set.")
        return 2
    print(f"endpoint host={httpx.URL(settings.llm_base_url).host} model={MODEL}")
    client = _client()
    for index, (label, extra) in enumerate(VARIANTS):
        if index:
            time.sleep(PAUSE_S)
        ok = run_variant(client, label, extra)
        if index == 0 and not ok:
            print("\nBaseline failed: the endpoint or the model ID itself is the problem. Stopping.")
            return 1
    langchain_request_bodies()
    return 0


if __name__ == "__main__":
    sys.exit(main())
