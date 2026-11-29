"""Groq dev check (R5): run 3's frozen answer path on the DEV split with the answer model set to
LLM_FALLBACK_MODEL (Groq), code-scored only, to compare with the Gemini dev numbers.

    python -m scripts.rag_groq_dev_check --db rag-work --app-at <commit>

It runs ``scripts.eval_guidelines --split dev --tag groq_dev`` unchanged apart from the model:
the chat model is built from LLM_FALLBACK_* (no reasoning_effort: Groq rejects it), the run's
labels and config name that model, model requests are counted in their own budget file
(``llm_calls_groq_dev.json``, not the Gemini F6 budget) and paced at 4 a minute (each request
is at most about 1.1k prompt + 400 output tokens, so under 7,000 tokens a minute). The dev data
is synthetic / team-written. Never the test split. Keys are read from the root .env, never
printed.
"""

from __future__ import annotations

import sys

PER_MINUTE = 4
LIMIT = 200


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--split" in argv or "--tag" in argv:
        print("--split and --tag are fixed (dev, groq_dev). Stopping.")
        return 1
    from app.ai.llm import provider, structured
    from app.core.config import settings
    from app.services import knowledge_answer
    from scripts import _llm_budget, eval_guidelines

    if not provider.fallback_configured(settings):
        print("LLM_FALLBACK_* (provider, model, API key) is not set. Stopping.")
        return 1

    def fallback_chat(config, **extra):
        from langchain.chat_models import init_chat_model

        return init_chat_model(
            api_key=config.llm_fallback_api_key.get_secret_value(),
            model=config.llm_fallback_model, model_provider="openai",
            base_url=config.llm_fallback_base_url, temperature=config.llm_temperature,
            timeout=config.llm_timeout_seconds, max_tokens=config.llm_max_tokens,
            max_retries=config.llm_max_retries, **extra)

    # the answer model and every label are the fallback's
    settings.llm_model = settings.llm_fallback_model
    settings.llm_base_url = settings.llm_fallback_base_url
    settings.llm_reasoning_effort = "none"  # label only: not sent to Groq
    provider.get_chat_model = fallback_chat
    for module in (provider, structured, knowledge_answer):
        module.model_info = provider.fallback_info

    real = _llm_budget.LLMBudget

    class GroqDevBudget(real):
        def __init__(self, path, **_kwargs):
            super().__init__(path.with_name("llm_calls_groq_dev.json"), limit=LIMIT,
                             per_minute=PER_MINUTE, per_day=LIMIT)

    _llm_budget.LLMBudget = GroqDevBudget
    sys.argv = ["eval_guidelines", *argv, "--split", "dev", "--tag", "groq_dev"]
    return eval_guidelines.main()


if __name__ == "__main__":
    raise SystemExit(main())
