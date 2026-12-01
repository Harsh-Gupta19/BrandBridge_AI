"""B5 spike: how do the Groq models stream the Ask answer? Synthetic text only, never real data.

    cd backend
    python -m scripts.rag_streaming_spike raw=qwen/qwen3.8-27b plain=openai/gpt-oss-120b

Each argument is ``<mode>=<model>``, one real Groq call each (keep it to a handful: the limits
are shared with the live site):
  raw     the v2 structured answer as a json_schema response, streamed; shows how many content
          chunks arrive (1 = the whole JSON at once, i.e. no token streaming)
  plain   the same prompt asked for plain text, streamed
The key and base URL are LLM_FALLBACK2_* from the root .env; nothing is printed but timings and
the first few chunks of a made-up answer. Findings: docs/rag/B5_streaming_findings.md.
"""

from __future__ import annotations

import json
import sys
import time

from langchain.chat_models import init_chat_model
from langchain_core.messages import HumanMessage

from app.ai.prompts.knowledge_answer_v2 import AnswerOutputV2, build_messages
from app.core.config import settings

EXCERPTS = [
    ("c1", "Acme Millet Bar sample guideline", "Usage rights", 1, 1,
     "We can reuse your content for 60 days, in organic posts only, not in paid ads."),
    ("c2", "Acme Millet Bar sample guideline", "Payment", 1, 1,
     "You will be paid within 15 days once the content is live."),
]


def _model(name: str):
    key = settings.llm_fallback2_api_key
    if key is None or not settings.llm_fallback2_base_url:
        raise SystemExit("LLM_FALLBACK2_API_KEY and LLM_FALLBACK2_BASE_URL must be set in .env")
    return init_chat_model(
        model=name, model_provider="openai", base_url=settings.llm_fallback2_base_url,
        api_key=key.get_secret_value(), temperature=settings.llm_temperature,
        timeout=settings.llm_timeout_seconds, max_tokens=settings.llm_max_tokens, max_retries=0)


def _chunks(stream) -> tuple[list[str], float | None, float]:
    started = time.perf_counter()
    first, deltas = None, []
    for chunk in stream:
        text = chunk.content if isinstance(chunk.content, str) else ""
        if text:
            first = first or time.perf_counter() - started
            deltas.append(text)
    return deltas, first, time.perf_counter() - started


def run(mode: str, name: str) -> None:
    messages = build_messages("What are the usage rights?", EXCERPTS)
    model = _model(name)
    if mode == "raw":
        model = model.bind(response_format={"type": "json_schema", "json_schema": {
            "name": "AnswerOutputV2", "schema": AnswerOutputV2.model_json_schema(),
            "strict": False}})
    else:
        messages = [*messages[:-1], HumanMessage(
            content=messages[-1].content + "\n\nReply in plain text only (no JSON).")]
    try:
        deltas, first, total = _chunks(model.stream(messages))
    except Exception as exc:  # a provider error is a finding too
        print(f"[{name}] {mode} failed: {type(exc).__name__}")
        return
    print(f"[{name}] {mode}: {len(deltas)} chunks, first {first and round(first, 2)} s, "
          f"total {round(total, 2)} s")
    print("  first chunks:", " | ".join(deltas[:6])[:160])
    if mode == "raw":
        try:
            print("  key order:", list(json.loads("".join(deltas))))
        except ValueError:
            print("  the reply was not valid JSON")


def main(argv: list[str]) -> int:
    for step in argv:
        mode, _, name = step.partition("=")
        if mode not in ("raw", "plain") or not name:
            print(f"unknown step {step!r}: use raw=<model> or plain=<model>")
            return 2
        run(mode, name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
