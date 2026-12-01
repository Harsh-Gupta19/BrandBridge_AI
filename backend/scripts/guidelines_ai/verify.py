"""The second-model verifier for the AI-written sample guidelines (Prompts 3-5).

One call per brand (app/ai/prompts/guideline_verifier_v4.md): every model-written sentence that
is not verified yet, each with the fact ids it names, and the card once as compact JSON (fact id
-> value, each fact once). Code-written sections (phrasings.py) are never sent: code checks them
against the card. The verifier lists unsupported sentences and contradictions by sentence id.

Results are cached per sentence in <base>/verifier_cache/s_<key>.json, key = sha256(sentence
text, the text of the facts it names, verifier prompt, model), so a sentence that is unchanged
after a repair, or on a re-run, is never sent again. The model is GUIDELINE_VERIFIER:
gpt-oss-20b or gpt-oss-120b (Groq), recorded on every document.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

VERIFIER_PROMPT = "guideline_verifier_v4"
VERIFIERS = {"gpt-oss-20b": "openai/gpt-oss-20b", "gpt-oss-120b": "openai/gpt-oss-120b",
             "qwen": None}  # qwen: the LLM_FALLBACK_MODEL; only for documents Gemini wrote
VERIFIER_MODEL = VERIFIERS["gpt-oss-120b"]
DEFAULT_VERIFIER = "gpt-oss-20b"
FAILING_KINDS = frozenset({"rule", "process", "timeline", "payment", "tool", "promise"})


class Unsupported(BaseModel):
    id: str
    why: str = ""
    kind: Literal["rule", "process", "timeline", "payment", "tool", "promise", "wording"]


class Contradiction(BaseModel):
    id: str
    card_says: str = ""


class VerifierOutput(BaseModel):
    unsupported: list[Unsupported] = Field(default_factory=list)
    contradictions: list[Contradiction] = Field(default_factory=list)


def card_json(card: dict[str, Any]) -> str:
    from scripts.guidelines_ai.validate import fact_table

    return json.dumps(fact_table(card), ensure_ascii=False, separators=(",", ":"))


def document(units: list[dict[str, Any]]) -> str:
    return "\n".join(f"[{u['id']}] (facts: {', '.join(u.get('fact_ids') or []) or '-'}) "
                     f"{u['text']}" for u in units)


def messages(card: dict[str, Any], units: list[dict[str, Any]]):
    from langchain_core.messages import HumanMessage, SystemMessage

    from app.ai.prompts.loader import system_prompt

    human = (f"<card>{card_json(card)}</card>\n<sentences>\n{document(units)}\n</sentences>")
    return [SystemMessage(content=system_prompt(VERIFIER_PROMPT)), HumanMessage(content=human)]


def sentence_key(card: dict[str, Any], unit: dict[str, Any], model: str) -> str:
    """The cache key of one sentence: its text and the text of the facts it names."""
    from scripts.guidelines_ai.validate import fact_table

    table = fact_table(card)
    facts = "|".join(f"{i}={table.get(i, '?')}" for i in sorted(unit.get("fact_ids") or []))
    return hashlib.sha256(f"{unit['text']}|{facts}|{VERIFIER_PROMPT}|{model}"
                          .encode()).hexdigest()


def findings(result: dict[str, Any], units: list[dict[str, str]]) -> list[dict[str, str]]:
    """Failing verifier findings as issues (section, id, text, reason), like validate.issues.
    Ids the verifier invents (not among the units sent) are dropped."""
    sent = {u["id"]: u for u in units}
    found = []
    for u in result.get("unsupported", []):
        if u.get("kind") in FAILING_KINDS and u.get("id") in sent:
            unit = sent[u["id"]]
            found.append({"section": unit["section"], "id": unit["id"], "text": unit["text"],
                          "reason": f"verifier: unsupported {u['kind']}: {u.get('why', '')}"})
    for c in result.get("contradictions", []):
        if c.get("id") in sent:
            unit = sent[c["id"]]
            found.append({"section": unit["section"], "id": unit["id"], "text": unit["text"],
                          "reason": f"verifier: contradicts the card ({c.get('card_says', '')})"})
    return found


def per_sentence(result: dict[str, Any], units: list[dict[str, Any]]) -> dict[str, dict]:
    """A call's result split by sentence id: {id: {"unsupported": [...], "contradictions": [...]}}
    (empty lists for a clean sentence)."""
    out = {u["id"]: {"unsupported": [], "contradictions": []} for u in units}
    for field in ("unsupported", "contradictions"):
        for x in result.get(field, []):
            if x.get("id") in out:
                out[x["id"]][field].append({k: val for k, val in x.items() if k != "id"})
    return out


def verifier_model(name: str = DEFAULT_VERIFIER) -> tuple[Any, str, dict[str, str | None]]:
    from app.ai.llm.provider import fallback_configured, fallback_info, get_fallback_chat_model
    from app.core.config import settings
    from scripts.guidelines_ai.generate import VERIFIER_MAX_TOKENS

    if name not in VERIFIERS:
        raise SystemExit(f"GUIDELINE_VERIFIER must be one of {tuple(VERIFIERS)}, not {name!r}.")
    update = {} if VERIFIERS[name] is None else {"llm_fallback_model": VERIFIERS[name]}
    config = settings.model_copy(update={**update, "llm_temperature": 0.0,
                                         "llm_max_tokens": VERIFIER_MAX_TOKENS,
                                         "llm_timeout_seconds": 120, "llm_max_retries": 0})
    if not fallback_configured(config):
        raise SystemExit("LLM_FALLBACK_* (Groq) is not configured. Stopping.")
    chat = get_fallback_chat_model(config)
    if chat is None:
        raise SystemExit("The verifier model could not be built. Stopping.")
    info = fallback_info(config)
    return chat, f"{info['model']}@{info['base_url_host'] or info['provider']}", info


def cached_sentence(base: Path, key: str) -> dict[str, Any] | None:
    path = base / "verifier_cache" / f"s_{key}.json"
    return json.loads(path.read_text(encoding="utf-8"))["result"] if path.exists() else None


def store_sentence(base: Path, key: str, model: str, brand_id: str, unit: dict[str, Any],
                   result: dict[str, Any]) -> None:
    path = base / "verifier_cache" / f"s_{key}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"brand_id": brand_id, "model": model,
                                "prompt_version": VERIFIER_PROMPT, "text": unit["text"],
                                "fact_ids": unit.get("fact_ids") or [], "result": result},
                               ensure_ascii=False, indent=1), encoding="utf-8")
