"""Write the AI-written sample guidelines from the cards (Prompts 2-4). Files only; no database.

    python -m scripts.guidelines_ai.generate run --pilot | --brands published|all | --ids ID,...
                                                 [--limit N] [--resume] [--no-verifier]
    python -m scripts.guidelines_ai.generate report

The writer is GUIDELINE_WRITER: "gemini" (default; the LLM_* settings, gemini-3.5-flash-lite,
reasoning_effort low; the cards and data are synthetic) or "qwen" (the LLM_FALLBACK_* Groq model,
which the RESERVE_FOR_JUDGE file keeps for the run 3 judge). It gets one card at a time as a
numbered fact list and a section plan, and returns structured JSON (``GuidelineOutput``): per
section sentences, items or Q/A pairs, each with the fact ids it states, no Markdown.

Per brand: code drops every unit with no or unknown fact ids, renders the Markdown and checks
every unit by id (scripts/guidelines_ai/validate.py); the sections that pass go to the verifier,
Groq gpt-oss-120b (scripts/guidelines_ai/verify.py), which checks each unit against the facts it
names and the whole card. Anything flagged gets ONE repair round that rewrites only the failing
sections; the sections that passed keep their results. After the repair, code deletes any unit
still flagged and accepts the brand only if every section keeps its minimum words and item
counts and nothing else fails; otherwise it is rejected with reasons. The whole document is
never retried. Statuses: passed, passed_repair, passed_deletes, rejected (call_failed retries).

Determinism comes from the caches (temperature 0.7): the writer's JSON in cache/<key>.json, key =
sha256(brand, card sha256, prompt version, pipeline, writer, model, variation); repairs by the
exact repair message; the verifier by the exact units sent (verifier_cache/).

Budgets (budget.GroqBudget): 6 requests a minute in total; Gemini at most GUIDELINE_GEMINI_PER_DAY
(150) requests per quota day for this pipeline (the RAG eval shares the key at 8 a minute), a 429
stops at once with the time to resume; the verifier 200 requests a day, 8,000 tokens a minute
and GUIDELINE_VERIFIER_DAILY_TOKEN_BUDGET (120,000) tokens per rolling 24 h from our own call log
(guidelines_token_log.jsonl); Qwen, when it writes, GUIDELINE_DAILY_TOKEN_BUDGET. Before each
brand its cost is estimated; a brand that doesn't fit stops the run cleanly with the time to
resume. --resume skips the brands already finished on this pipeline.

Output: docs/<brand_id>.md (UTF-8, LF), docs_manifest.jsonl (with the writer), reports/ (run_*,
daily_<date>.json, report.json, verifier_findings.jsonl, samples/).
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

# v1 -> v2 during the pilot (27 Nov): explicit length targets, a prohibitions-only don'ts
# section, "official" named as forbidden. v2 -> v3 (Prompt 3): the hard rule against anything not
# on the card, payment wording per trigger, no model FAQ, structured output, section-only repair.
# v3 -> v4 (Prompt 4): fact ids on every sentence, the numbered fact list, 20-word minimums for
# the thin sections, deletes after the repair, Gemini as the writer.
PROMPT_VERSION = "guideline_sample_v8"
# factids_v1: the first v4 pilot (27 Nov). factids_v2: thin sections need 1 unit, card codes as
# plain words, near-duplicate units dropped by code (caches of v1 are not reused).
# codesections_v1: Prompt 5 (code writes the fact-only sections; one verifier call).
# codesections_v2: unit counts follow the fact count; a short section's repair names the facts it
# hasn't stated yet. codesections_v3: at least 1 unit everywhere; the word minimum sets length.
# codesections_v4: Prompt 6 (code writes the about opening; each section cites only its own
# facts; cross-section repeats dropped; optional sections dropped when they still fail).
# codesections_v5: Prompt 7 (optional sections planned only with 2+ facts of their own; Hindi
# summary 2-5 lines; the unattended run).
PIPELINE = "codesections_v5"
FINISHED = ("passed", "passed_repair", "passed_deletes", "passed_optional_dropped",
            "rejected")
ACCEPTED = ("passed", "passed_repair", "passed_deletes", "passed_optional_dropped")
WRITERS = ("gemini", "qwen")
GEMINI_PER_DAY = 150
# Groq console (free plan, each of gpt-oss-20b, gpt-oss-120b, qwen3.8-27b): 30 requests and
# 8,000 tokens a minute, 1,000 requests and 200,000 tokens a day. The verifiers use 90% of a
# day (180,000 tokens per rolling 24 h, 900 requests) and stay under 7,000 tokens a minute.
VERIFIER_PER_DAY = 900
VERIFIER_TOKEN_BUDGET = 180_000
VERIFIER_TOKENS_PER_MINUTE = 7000
DAILY_CAP = VERIFIER_PER_DAY
PER_MINUTE = 6
TOKENS_PER_MINUTE = 8000
DEFAULT_TOKEN_BUDGET = 120_000
TEMPERATURE = 0.7
BACKOFF_SECONDS = (30, 60, 120)
TPD_MAX_WAIT = 900               # Groq's daily window frees within 15 min: wait; longer: stop
TPD_MAX_WAITS = 8
JUDGE_QUIET_SECONDS = 120
PILOT_SIZE = 20
CHARS_PER_TOKEN = 3.4            # measured on Groq's count of 3 writer requests: 3.49
WRITER_OUTPUT_TOKENS = 1100      # estimates (fact ids add ~25%); the call log keeps real usage
VERIFIER_OUTPUT_TOKENS = 1600
# max_tokens per call. Groq counts prompt + max_tokens against its per-minute limit; Gemini's
# reasoning tokens count against it too, so the Gemini writer gets more room.
WRITER_MAX_TOKENS = {"gemini": 4000, "qwen": 1800}
VERIFIER_MAX_TOKENS = 3000
REPAIR_SHARE = 0.3               # a brand's expected extra cost for a repair round
CALLS_PER_BRAND = 2              # writer requests a brand may need (first draft and a repair)
BASELINE_BRANDS = 20
THIN_TARGET = 26                 # target words of a thin section (its minimum is 20)


class Sentence(BaseModel):
    text: str
    fact_ids: list[str] = Field(default_factory=list)


class QA(BaseModel):
    q: str
    a: str
    fact_ids: list[str] = Field(default_factory=list)


class SectionOut(BaseModel):
    key: str
    sentences: list[Sentence] = Field(default_factory=list)
    items: list[Sentence] = Field(default_factory=list)
    qa: list[QA] = Field(default_factory=list)


class GuidelineOutput(BaseModel):
    sections: list[SectionOut]
    off_topic: list[Sentence] = Field(default_factory=list)
    devanagari_summary: list[Sentence] = Field(default_factory=list)


class Stop(SystemExit):
    """A clean stop (budget, daily cap, judge reserve, rate limit); --resume continues.
    ``resume_at`` (an epoch) says when there will be room again, when it is known."""

    def __init__(self, message: str, resume_at: float | None = None) -> None:
        super().__init__(message)
        self.resume_at = resume_at


# ---- inputs ---------------------------------------------------------------------------------------


def fact_lines(card: dict[str, Any], ids: list[str] | None = None) -> str:
    """The card as "<id>: <value>" lines (all of them, or those whose id starts with one of
    ``ids``' prefixes), as the writer and the verifier see it."""
    from scripts.guidelines_ai.validate import fact_table

    table = fact_table(card)
    keep = [k for k in table if ids is None or any(k == i or k.startswith(i) for i in ids)]
    return "\n".join(f"{k}: {table[k]}" for k in keep)


def style_lines(card: dict[str, Any]) -> list[str]:
    s, p = card["style"], card["policy"]
    noise = {k: v for k, v in s["noise"].items() if v and k != "last_updated"}
    lines = [f"Style: tone {s['tone']}; format {s['format']}; noise "
             f"{json.dumps(noise, sort_keys=True) if noise else 'none'}.",
             f"numbers_allowed: {', '.join(p['text_numbers_allowed']) or 'none'}."]
    if p.get("terms_withheld"):
        lines.append(f"terms_withheld: {p['terms_withheld']} (never mention it).")
    return lines


def model_keys(card: dict[str, Any]) -> list[str]:
    """The sections the model writes (the others are code-written, phrasings.py)."""
    from scripts.guidelines_ai.phrasings import CODE_SECTIONS
    from scripts.guidelines_ai.validate import writable_keys

    return [k for k in writable_keys(card) if k not in CODE_SECTIONS]


def word_targets(card: dict[str, Any]) -> tuple[dict[str, int], int]:
    """(target words per model-written section, document total): the card's range midpoint
    less the code-written words, spread over the model sections (34-100 each, and at least 8
    above the section's minimum)."""
    from scripts.guidelines_ai.phrasings import add_code_sections
    from scripts.guidelines_ai.validate import section_minimum, units, words

    s = card["style"]
    keys = model_keys(card)
    code_words = sum(words(u["text"]) for u in units(card, add_code_sections(card, {}))
                     if u.get("written_by") == "code")
    total = (s["word_min"] + s["word_max"]) // 2
    per = max(34, min(100, (total - code_words) // max(1, len(keys))))
    targets = {k: max(per, section_minimum(card, k) + 8) for k in keys}
    if "about" in targets:  # the model adds to the code-written opening
        opening = words(about_opening_text(card))
        targets["about"] = max(14, section_minimum(card, "about") - opening + 8)
    return targets, code_words + sum(targets.values())


def about_opening_text(card: dict[str, Any]) -> str:
    from scripts.guidelines_ai.phrasings import about_opening

    return about_opening(card)[2]


def plan_lines(card: dict[str, Any], keys: list[str] | None = None) -> list[str]:
    from scripts.guidelines_ai.validate import section_minimum, shape, unit_counts

    targets, _ = word_targets(card)
    lines = []
    from scripts.guidelines_ai.validate import allowed_fact_ids, words

    for key in keys or model_keys(card):
        want = shape(card, key)
        unit = "pairs" if want == "qa" else want
        cites = ", ".join(x + ("*" if x.endswith(".") or x.endswith("_") else "")
                          for x in allowed_fact_ids(key, card))
        if key == "about":  # code writes the opening sentence; the model adds 1-2
            opening = about_opening_text(card)
            lines.append(f"- about: code writes the opening: \"{opening}\" Add 1-2 \"{want}\" "
                         f"{unit} in the brand's tone (about {targets.get(key, 20)} words) so "
                         f"the whole section has at least {section_minimum(card, key)} words "
                         f"(the opening has {words(opening)}); cite only: {cites}")
            continue
        lo, hi = unit_counts(key, want, card)
        lines.append(f"- {key}: \"{want}\", {lo}-{hi} {unit}, at least "
                     f"{section_minimum(card, key)} words, about {targets.get(key, 40)}; cite "
                     f"only: {cites}")
    return lines


def _code_written_line(card: dict[str, Any]) -> list[str]:
    from scripts.guidelines_ai.phrasings import CODE_SECTIONS
    from scripts.guidelines_ai.validate import writable_keys

    keys = [k for k in writable_keys(card) if k in CODE_SECTIONS]
    return ([f"Code writes these sections; do not write them: {', '.join(keys)}."]
            if keys else [])


def _no_campaign_line(card: dict[str, Any]) -> list[str]:
    if card["policy"]["campaigns"]:
        return []
    return ["This brand has no campaign: never write the words \"campaign\" or \"brief\"; write "
            "about the brand's products and the content."]


def messages(card: dict[str, Any], variation: int):
    from langchain_core.messages import HumanMessage, SystemMessage

    from app.ai.prompts.loader import system_prompt

    _, total = word_targets(card)
    s = card["style"]
    human = "\n".join([
        f"Variation: {variation}",
        *_no_campaign_line(card),
        *_code_written_line(card),
        f"Section plan (key: field, count, words); the whole document about {total} words, under "
        f"{round(s['word_max'] * 1.15)}:",
        *plan_lines(card),
        *style_lines(card),
        "Facts (cite their ids in fact_ids):",
        fact_lines(card)])
    return [SystemMessage(content=system_prompt(PROMPT_VERSION)), HumanMessage(content=human)]


SECTION_FACT_IDS = {  # the fact ids a section is written from (for a repair)
    "about": ["brand.", "product.", "story."],
    "dos": ["do.", "check."],
    "must_not": ["must_not."],
    "disclosure": ["terms.disclosure_"],
    "approval": ["terms.draft_lead_hours", "terms.approval_working_days",
                 "terms.revision_rounds"],
    "usage_rights": ["terms.usage_"],
    "payment": ["terms.payment_"],
    "exclusivity": ["terms.exclusivity_days"],
    "posting": ["terms.posting_window", "campaign."],
    "off_topic": ["story."],
    "devanagari": ["do.", "check.", "must_not.", "terms."],
}
OPTIONAL_FACT_IDS = ["brand.", "product.", "do.", "must_not.", "campaign."]


def repair_messages(card: dict[str, Any], out: dict[str, Any],
                    failing: dict[str, list[dict[str, str]]]):
    """Rewrite only the failing sections: their plan, their current units with ids and fact ids,
    the reason each unit (or the section) failed, and the facts for those sections."""
    from langchain_core.messages import HumanMessage, SystemMessage

    from app.ai.prompts.loader import system_prompt
    from scripts.guidelines_ai.validate import by_section, units, unused_facts

    keys = list(failing)
    current = by_section(units(card, out))
    problems = []
    for key in keys:
        for issue in failing[key]:
            where = f"[{issue['id']}] \"{issue['text']}\"" if issue.get("id") else f"[{key}]"
            reason = issue["reason"]
            if not issue.get("id") and ("words" in reason or reason.startswith("format")):
                left = unused_facts(card, key, {i for u in current.get(key, [])
                                                for i in u["fact_ids"]})
                if left:  # reach the length with facts, not filler
                    reason += f"; also state these facts: {', '.join(left)}"
            problems.append(f"- {where}: {reason}")
    from scripts.guidelines_ai.validate import allowed_fact_ids

    shown = [f"[{u['id']}] (facts: {', '.join(u['fact_ids'])}) {u['text']}"
             for key in keys for u in current.get(key, []) if u.get("written_by") != "code"]
    plan_keys = [k for k in keys if k not in ("off_topic", "devanagari")]
    ids = sorted({i for k in keys for i in allowed_fact_ids(k, card)})
    human = "\n".join([
        "REPAIR: rewrite only these sections and return only them, in the same JSON shape: "
        + ", ".join(keys) + ".",
        *_no_campaign_line(card),
        *(["Section plan:", *plan_lines(card, plan_keys)] if plan_keys else []),
        *(["\"off_topic\": 2-3 sentences, 30-50 words, from story.* only."]
          if "off_topic" in keys else []),
        *(["\"devanagari_summary\": 3-5 short Hindi lines."] if "devanagari" in keys else []),
        "Current units:", *shown,
        "Why they failed (fix every one; a quoted unit must be rewritten or removed):",
        *problems,
        *style_lines(card),
        "Facts (cite their ids in fact_ids):",
        fact_lines(card, ids)])
    return [SystemMessage(content=system_prompt(PROMPT_VERSION)), HumanMessage(content=human)]


def merge(out: dict[str, Any], repaired: dict[str, Any], keys: list[str]) -> dict[str, Any]:
    """The first output with the repaired sections (and off-topic / summary) swapped in."""
    merged = copy.deepcopy(out)
    new = {x["key"]: x for x in repaired.get("sections", []) if x.get("key") in keys}
    merged["sections"] = [new.get(x["key"], x) for x in merged["sections"]]
    merged["sections"] += [x for k, x in new.items()
                           if k not in {s["key"] for s in out["sections"]}]
    if "off_topic" in keys:
        merged["off_topic"] = repaired.get("off_topic", [])
    if "devanagari" in keys:
        merged["devanagari_summary"] = repaired.get("devanagari_summary", [])
    return merged


def cache_key(brand_id: str, card_sha: str, model: str, variation: int,
              writer: str = "gemini") -> str:
    return hashlib.sha256(f"{brand_id}|{card_sha}|{PROMPT_VERSION}|{PIPELINE}|{writer}|{model}|"
                          f"{variation}".encode()).hexdigest()


def estimate_tokens(msgs: list[Any], output_tokens: int) -> int:
    return int(sum(len(str(m.content)) for m in msgs) / CHARS_PER_TOKEN) + output_tokens


def brand_estimate(card: dict[str, Any]) -> tuple[int, int]:
    """(writer tokens, verifier tokens) a brand is expected to use, with a repair share."""
    from app.ai.prompts.loader import system_prompt
    from scripts.guidelines_ai.verify import VERIFIER_PROMPT, card_json

    writer = estimate_tokens(messages(card, 0), WRITER_OUTPUT_TOKENS)
    # one verifier call: its prompt, the card as JSON and the model's sentences (about the
    # writer's output)
    verifier_in = (len(system_prompt(VERIFIER_PROMPT)) + len(card_json(card))) / CHARS_PER_TOKEN
    verifier = int(verifier_in) + WRITER_OUTPUT_TOKENS + VERIFIER_OUTPUT_TOKENS
    return int(writer * (1 + REPAIR_SHARE)), int(verifier * (1 + REPAIR_SHARE))


# ---- the models -----------------------------------------------------------------------------------


def gemini_model() -> tuple[Any, str, dict[str, str | None]]:
    """The LLM_* model (Gemini, reasoning_effort as set: low), writer settings."""
    from app.ai.llm.provider import get_chat_model, is_configured, model_info
    from app.core.config import settings

    config = settings.model_copy(update={"llm_temperature": TEMPERATURE,
                                         "llm_max_tokens": WRITER_MAX_TOKENS["gemini"],
                                         "llm_timeout_seconds": 120, "llm_max_retries": 0})
    if not is_configured(config):
        raise SystemExit("LLM_* (Gemini) is not configured. Stopping.")
    chat = get_chat_model(config)
    if chat is None:
        raise SystemExit("The LLM_* model could not be built. Stopping.")
    info = model_info(config)
    return chat, f"{info['model']}@{info['base_url_host'] or info['provider']}", info


def writer_model(name: str) -> tuple[Any, str, dict[str, str | None]]:
    if name not in WRITERS:
        raise SystemExit(f"GUIDELINE_WRITER must be one of {WRITERS}, not {name!r}.")
    return gemini_model() if name == "gemini" else groq_model()


def groq_model() -> tuple[Any, str, dict[str, str | None]]:
    from app.ai.llm.provider import fallback_configured, fallback_info, get_fallback_chat_model
    from app.core.config import settings

    config = settings.model_copy(update={"llm_temperature": TEMPERATURE,
                                         "llm_max_tokens": WRITER_MAX_TOKENS["qwen"],
                                         "llm_timeout_seconds": 90, "llm_max_retries": 0})
    if not fallback_configured(config):
        raise SystemExit("LLM_FALLBACK_* (Groq) is not configured. Stopping.")
    chat = get_fallback_chat_model(config)
    if chat is None:
        raise SystemExit("The LLM_FALLBACK_* provider could not be built. Stopping.")
    info = fallback_info(config)
    return chat, f"{info['model']}@{info['base_url_host'] or info['provider']}", info


class ErrorCapture:
    """A chat model wrapper that keeps the provider's error text of the last failed call (the
    shared plumbing, app.ai.llm.structured, reports only a category), so a 429 on Groq's daily
    token limit can be told apart without an extra request. Never holds the key."""

    def __init__(self, chat: Any) -> None:
        self.chat, self.last_error = chat, None

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Any:
        inner, outer = self.chat.with_structured_output(schema, **kwargs), self

        class Runnable:
            def invoke(self, messages: list[Any]) -> Any:
                outer.last_error = None
                try:
                    return inner.invoke(messages)
                except Exception as exc:
                    outer.last_error = str(exc)
                    raise

        return Runnable()

    def __getattr__(self, name: str) -> Any:
        return getattr(self.chat, name)


class Writer:
    """The writer, repair and verifier calls, cached; budgets, pacing, backoff on 429, the judge
    reserve and pause. ``verifier`` is (chat, model name, info) or None (code checks only)."""

    def __init__(self, base: Path, chat: Any = None, model: str = "fake",
                 budget: Any = None, sleep=time.sleep, judge_cache: Path | None = None,
                 info: dict[str, str | None] | None = None,
                 verifier: tuple[Any, str, dict[str, str | None] | None] | None = None,
                 daily_limit: Any = None, reserve: Any = None,
                 writer_name: str = "gemini") -> None:
        from scripts.guidelines_ai.budget import groq_daily_limit

        self.base, self.model, self.budget, self.sleep = base, model, budget, sleep
        self.writer_name = writer_name
        self.chat = ErrorCapture(chat) if chat is not None else None
        if verifier is not None:
            verifier = (ErrorCapture(verifier[0]), verifier[1], verifier[2])
        self.judge_cache, self.info, self.verifier = judge_cache, info, verifier
        # after a 429: Groq's daily token limit? read from the failed call's error text
        self.daily_limit = daily_limit or groq_daily_limit
        # -> why Qwen is kept for the run 3 judge, or None; checked before Qwen writer calls
        self.reserve = reserve or (lambda: None)
        (base / "cache").mkdir(parents=True, exist_ok=True)
        self.calls: Counter = Counter()   # writer / repair / verifier successes, rate_limited...
        self.tokens: Counter = Counter()  # writer_in, writer_out, verifier_in, verifier_out

    def set_verifier(self, verifier: tuple[Any, str, Any] | None) -> None:
        """Use another verifier (chat, model id, info) for the next brands."""
        self.verifier = None if verifier is None else (ErrorCapture(verifier[0]), verifier[1],
                                                       verifier[2])

    def _wait_for_judge(self) -> None:
        while (self.judge_cache and self.judge_cache.exists()
               and time.time() - self.judge_cache.stat().st_mtime < JUDGE_QUIET_SECONDS):
            print("  the run 3 judge is using Groq; waiting 30 s")
            self.sleep(30)

    def check_reserve(self) -> None:
        why = self.reserve()
        if why:
            raise Stop(f"Reserved for the run 3 judge ({why}): no guideline calls. Clear it and "
                       "re-run with --resume.")

    def _call(self, role: str, schema: type[BaseModel], msgs: list[Any], chat: Any, model: str,
              info: dict[str, str | None] | None, output_tokens: int) -> dict[str, Any]:
        """One structured call with backoff; the model JSON or {"error": category}."""
        from app.ai.llm.structured import ParseFailed, extract_with_stats
        from scripts.guidelines_ai.budget import when

        estimate = estimate_tokens(msgs, output_tokens)
        bucket = "verifier" if role == "verifier" else "writer"
        backoffs, tpd_waits = list(BACKOFF_SECONDS), 0
        gemini = role != "verifier" and self.writer_name == "gemini"
        while True:
            if role != "verifier" and self.writer_name == "qwen":
                self.check_reserve()
            if not gemini:
                self._wait_for_judge()
            if self.budget is not None:
                if not self.budget.fits(model, estimate):
                    at = self.budget.resume_at(model, estimate)
                    raise Stop(f"The 24 h token budget for {model} is used up "
                               f"({self.budget.used_24h(model)}/{self.budget.budget_for(model)}); "
                               f"resume after {when(at)}.", at)
                try:
                    self.budget.before_call(model, estimate)
                except SystemExit as cap:
                    from scripts.guidelines_ai.budget import next_quota_day_start

                    raise Stop(str(cap), next_quota_day_start()) from None
            outcome = extract_with_stats(schema, msgs, model=chat, info=info)
            t_in, t_out = outcome.stats.input_tokens, outcome.stats.output_tokens
            if isinstance(outcome.result, ParseFailed):
                limited = outcome.result.category == "rate_limited"
                self.calls["rate_limited" if limited else "failed"] += 1
                self.tokens[f"{bucket}_in"] += t_in
                self.tokens[f"{bucket}_out"] += t_out
                if self.budget is not None:
                    self.budget.after_call(model, "rate_limited" if limited else "failed",
                                           (t_in + t_out) or None, role=role, tokens_in=t_in,
                                           tokens_out=t_out)
                if limited and gemini:  # the key is shared with the RAG eval: stop at once
                    from scripts.guidelines_ai.budget import gemini_rate_limit

                    what, resume_at = gemini_rate_limit(getattr(chat, "last_error", None))
                    raise Stop(f"{what} ({role}): 429 from Gemini. Resume after "
                               f"{when(resume_at)} with --resume.", resume_at)
                daily = self.daily_limit(getattr(chat, "last_error", None)) if limited else None
                if daily:  # Groq's own TPD, shared with the key's other uses: wait or stop
                    message, wait = daily
                    if wait is not None and wait <= TPD_MAX_WAIT and tpd_waits < TPD_MAX_WAITS:
                        tpd_waits += 1
                        print(f"  Groq daily token window full ({role}); it fits in {wait:.0f} s:"
                              " waiting", flush=True)
                        self.sleep(wait + 5)
                        continue
                    resume = (f"; resume after {when(time.time() + wait)}" if wait is not None
                              else "")
                    raise Stop(f"Groq daily token limit ({role}): {message}{resume}. Re-run "
                               "with --resume.", time.time() + (wait or 3600))
                if limited and backoffs:
                    pause = backoffs.pop(0)
                    print(f"  429 from Groq ({role}); backing off {pause} s "
                          f"(try {len(BACKOFF_SECONDS) - len(backoffs)})", flush=True)
                    self.sleep(pause)
                    continue
                if limited:
                    raise Stop("Groq keeps rate-limiting. Stopping; re-run with --resume.",
                               time.time() + 600)
                return {"error": outcome.result.category}
            self.calls[role] += 1
            self.tokens[f"{bucket}_in"] += t_in
            self.tokens[f"{bucket}_out"] += t_out
            if self.budget is not None:
                self.budget.after_call(model, "ok", (t_in + t_out) or None, role=role,
                                       tokens_in=t_in, tokens_out=t_out)
            return outcome.result.model_dump()

    def _cached_call(self, path: Path, meta: dict[str, Any], role: str,
                     msgs_fn) -> dict[str, Any]:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))["output"]
        out = self._call(role, GuidelineOutput, msgs_fn(), self.chat, self.model, self.info,
                         WRITER_OUTPUT_TOKENS)
        if "error" not in out:
            path.write_text(json.dumps({**meta, "model": self.model,
                                        "prompt_version": PROMPT_VERSION, "pipeline": PIPELINE,
                                        "output": out}, ensure_ascii=False, indent=1),
                            encoding="utf-8")
        return out

    def write(self, card: dict[str, Any], card_sha: str, variation: int = 0) -> dict[str, Any]:
        brand_id = card["policy"]["brand"]["id"]
        key = cache_key(brand_id, card_sha, self.model, variation, self.writer_name)
        path = self.base / "cache" / f"{key}.json"
        return self._cached_call(path, {"brand_id": brand_id, "card_sha256": card_sha,
                                        "writer": self.writer_name, "variation": variation},
                                 "writer",
                                 lambda: messages(card, variation))

    def repair(self, card: dict[str, Any], card_sha: str, out: dict[str, Any],
               failing: dict[str, list[dict[str, str]]]) -> dict[str, Any]:
        msgs = repair_messages(card, out, failing)
        key = hashlib.sha256(f"{card_sha}|{PROMPT_VERSION}|{PIPELINE}|{self.writer_name}|"
                             f"{self.model}|repair|"
                             f"{msgs[1].content}".encode()).hexdigest()
        return self._cached_call(self.base / "cache" / f"{key}.json",
                                 {"brand_id": card["policy"]["brand"]["id"],
                                  "card_sha256": card_sha, "writer": self.writer_name,
                                  "repair_of": sorted(failing)},
                                 "repair", lambda: msgs)

    def verify(self, card: dict[str, Any], card_sha: str,
               us: list[dict[str, Any]]) -> dict[str, Any] | None:
        """The verifier's findings on these sentences: one call with the ones not verified yet
        (cached per sentence: text and the facts it names), or None without a verifier or
        sentences. "_sent" / "_cached" count the sentences."""
        from scripts.guidelines_ai import verify as ver

        if self.verifier is None or not us:
            return None
        chat, model, info = self.verifier
        results: dict[str, dict] = {}
        todo = []
        for u in us:
            key = ver.sentence_key(card, u, model)
            hit = ver.cached_sentence(self.base, key)
            if hit is None:
                todo.append((u, key))
            else:
                results[u["id"]] = hit
        if todo:
            sent = [u for u, _ in todo]
            raw = self._call("verifier", ver.VerifierOutput, ver.messages(card, sent), chat,
                             model, info, VERIFIER_OUTPUT_TOKENS)
            if "error" in raw:
                return raw
            split = ver.per_sentence(raw, sent)
            for u, key in todo:
                ver.store_sentence(self.base, key, model, card["policy"]["brand"]["id"], u,
                                   split[u["id"]])
                results[u["id"]] = split[u["id"]]
        return {"unsupported": [{"id": i, **x} for i, r in results.items()
                                for x in r["unsupported"]],
                "contradictions": [{"id": i, **x} for i, r in results.items()
                                   for x in r["contradictions"]],
                "_sent": len(todo), "_cached": len(us) - len(todo)}


# ---- one brand ------------------------------------------------------------------------------------


def _verifier_pass(card: dict[str, Any], card_sha: str, out: dict[str, Any], writer: Writer,
                   code: list[dict[str, str]]) -> dict[str, Any]:
    """One verifier pass on every model-written sentence of the sections that pass the code
    checks (code-written sentences are never sent; cached sentences aren't sent again)."""
    from scripts.guidelines_ai import validate as v
    from scripts.guidelines_ai import verify as ver

    failed = {i["section"] for i in code}
    to_verify = [u for u in v.units(card, out)
                 if u.get("written_by") != "code" and u["section"] not in failed]
    raw = writer.verify(card, card_sha, to_verify)
    if raw is not None and "error" in raw:
        flags = [{"section": s, "reason": f"verifier call failed: {raw['error']}"}
                 for s in sorted({u["section"] for u in to_verify})]
    else:
        flags = ver.findings(raw or {}, to_verify)
    return {"verifier": flags, "verifier_raw": raw,
            "verified_sections": sorted({u["section"] for u in to_verify}),
            "sentences_sent": (raw or {}).get("_sent", 0),
            "sentences_cached": (raw or {}).get("_cached", 0)}


def _repair(card: dict[str, Any], card_sha: str, out: dict[str, Any], writer: Writer,
            failing: dict[str, list[dict[str, str]]]) -> tuple[dict[str, Any] | None, list[dict]]:
    """One repair of the failing model-written sections: (the merged output, its drops), or
    (None, []) when the call failed."""
    from scripts.guidelines_ai import validate as v
    from scripts.guidelines_ai.phrasings import add_code_sections

    repaired = writer.repair(card, card_sha, out, failing)
    if "error" in repaired:
        return None, []
    merged = merge(v.normalize(card, out), repaired, list(failing))
    return v.fact_id_drops(card, add_code_sections(card, merged))


def generate_one(card: dict[str, Any], writer: Writer, brand_names: list[str]) -> dict[str, Any]:
    from scripts.guidelines_ai import validate as v
    from scripts.guidelines_ai.cards import card_sha256
    from scripts.guidelines_ai.phrasings import CODE_SECTIONS, add_code_sections

    card = v.plan_view(card)  # optional sections only with 2+ facts of their own
    card_sha = card_sha256(card)
    brand_id = card["policy"]["brand"]["id"]
    started = time.perf_counter()
    tokens_before, calls_before = Counter(writer.tokens), Counter(writer.calls)
    drops: list[dict[str, Any]] = []
    rounds: list[dict[str, Any]] = []

    def result(status: str, markdown: str | None, repaired: list[str],
               deleted: list[dict] | None = None, final: dict | None = None,
               dropped_sections: list[str] | None = None) -> dict[str, Any]:
        used, calls = Counter(writer.tokens), Counter(writer.calls)
        used.subtract(tokens_before)
        calls.subtract(calls_before)
        final_units = v.units(card, final) if final else []
        words = {k: sum(v.words(u["text"]) for u in us)
                 for k, us in v.by_section(final_units).items()}
        written_by = {u["section"]: u.get("written_by", "model") for u in final_units}
        return {"brand_id": brand_id, "status": status, "repair_rounds": int(bool(repaired)),
                "repaired_sections": repaired, "rounds": rounds, "markdown": markdown,
                "card_sha256": card_sha, "drops": drops, "deleted": deleted or [],
                "dropped_sections": dropped_sections or [],
                "planned_optional": list(card["style"]["optional_sections"]),
                "unplanned_optional": list(card["style"].get("unplanned_optional", [])),
                "section_words": words, "written_by": written_by,
                "final_units": [{k: u[k] for k in ("id", "section", "text", "fact_ids",
                                                   "written_by")} for u in final_units],
                "tokens": {k: n for k, n in used.items() if n},
                "calls": {k: n for k, n in calls.items() if n},
                "seconds": round(time.perf_counter() - started, 1)}

    out = writer.write(card, card_sha)
    if "error" in out:  # not finished: --resume tries again
        rounds.append({"code": [{"section": "-", "reason": f"writer call failed: {out['error']}"}]})
        return result("call_failed", None, [])
    out, dropped = v.fact_id_drops(card, add_code_sections(card, out))
    drops += [{**d, "round": 1} for d in dropped]
    code = v.issues(card, out, brand_names)
    rounds.append({"stage": "first draft", "code": code})
    repaired: list[str] = []
    model_failing = {k: x for k, x in v.by_section(code).items() if k not in CODE_SECTIONS}
    if model_failing:  # the code checks failed: the one repair round goes to them
        merged, dropped = _repair(card, card_sha, out, writer, model_failing)
        if merged is None:
            return result("rejected", None, list(model_failing), final=out)
        out, repaired = merged, list(model_failing)
        drops += [{**d, "round": 2} for d in dropped]
        code = v.issues(card, out, brand_names)
        rounds.append({"stage": "after repair", "code": code})
    check = _verifier_pass(card, card_sha, out, writer, code)
    rounds[-1].update(check)
    flags = check["verifier"]
    if flags and not repaired:  # the verifier flagged sentences: the one repair goes to them
        failing = v.by_section([f for f in flags if f.get("id")])
        merged, dropped = _repair(card, card_sha, out, writer, failing)
        if merged is not None:
            out, repaired = merged, list(failing)
            drops += [{**d, "round": 2} for d in dropped]
            code = v.issues(card, out, brand_names)
            check = _verifier_pass(card, card_sha, out, writer, code)  # changed sentences only
            rounds.append({"stage": "after repair", "code": code, **check})
            flags = check["verifier"]
    if not code and not flags:
        return result("passed_repair" if repaired else "passed", v.render(card, out), repaired,
                      final=out)
    # after the one repair: delete what is still flagged; accept only if nothing else fails
    flagged = [i for i in code + flags if i.get("id")]
    deleted = [{"id": i["id"], "section": i["section"], "text": i["text"],
                "reason": i["reason"]} for i in flagged]
    pruned = v.without_units(card, out, {i["id"] for i in flagged})
    left = v.issues(card, pruned, brand_names)
    rounds[-1]["after_deletes"] = left
    unverified = [f for f in flags if not f.get("id")]  # a verifier call that failed
    if flagged and not left and not unverified:
        return result("passed_deletes", v.render(card, pruned), repaired, deleted, final=pruned)
    if not unverified:  # optional sections that still fail are dropped; required ones decide
        view, kept, dropped_keys, left = v.drop_failing_optional(card, pruned, brand_names)
        rounds[-1]["after_optional_drop"] = {"dropped": dropped_keys, "left": left}
        if dropped_keys and not left:
            return result("passed_optional_dropped", v.render(view, kept), repaired, deleted,
                          final=kept, dropped_sections=dropped_keys)
    return result("rejected", None, repaired, deleted, final=pruned)


# ---- selection ---------------------------------------------------------------------------------------


def pilot(cards: list[dict[str, Any]], size: int = PILOT_SIZE) -> list[dict[str, Any]]:
    """Deterministic 20 covering: every vertical, format and tone; omitted payment and one other
    omitted section; 0-day payment; a brand with no campaign; devanagari; the Hinglish brand; an
    FAQ section; an off-topic paragraph."""
    by_id = {c["policy"]["brand"]["id"]: c for c in sorted(
        cards, key=lambda c: c["policy"]["brand"]["id"])}
    must = [
        lambda c: c["style"]["noise"]["hinglish_line"],
        lambda c: c["policy"]["terms"]["payment_terms_days"] == 0,
        lambda c: c["style"]["noise"]["omitted_section"] == "payment",
        lambda c: c["style"]["noise"]["omitted_section"] not in (None, "payment"),
        lambda c: not c["policy"]["campaigns"],
        lambda c: c["style"]["noise"]["devanagari_summary"],
        lambda c: c["style"]["noise"]["faq_section"],
        lambda c: c["style"]["noise"]["off_topic_paragraph"],
        lambda c: c["style"]["format"] == "do_dont_table",
    ]
    chosen: list[str] = []
    for test in must:
        for brand_id, card in by_id.items():
            if test(card) and brand_id not in chosen:
                chosen.append(brand_id)
                break

    def covered() -> set[tuple[str, str]]:
        out = set()
        for bid in chosen:
            c = by_id[bid]
            out |= {("vertical", c["policy"]["brand"]["vertical"]), ("format", c["style"]["format"]),
                    ("tone", c["style"]["tone"])}
        return out

    while len(chosen) < size:
        have = covered()
        best, gain = None, -1
        for brand_id, c in by_id.items():
            if brand_id in chosen:
                continue
            new = len({("vertical", c["policy"]["brand"]["vertical"]),
                       ("format", c["style"]["format"]), ("tone", c["style"]["tone"])} - have)
            if new > gain:
                best, gain = brand_id, new
        chosen.append(best)
    return [by_id[b] for b in chosen]


# ---- diversity --------------------------------------------------------------------------------------


def doc_text(markdown: str) -> str:
    return "\n".join(markdown.split("\n")[1:])  # without the label line


def model_written(markdown: str, card: dict[str, Any]) -> str:
    """The model-written part of a document: section bodies without the code-added FAQ, contact
    and "Last updated" line, list markers and table bars, and without the brand name."""
    from scripts.guidelines_ai.validate import FAQ_HEADING, _bodies, heading_for

    skip = {FAQ_HEADING, heading_for("contact", card)}
    text = "\n".join(b for h, b in _bodies(markdown).items() if h not in skip)
    text = re.sub(r"(?m)^Last updated:.*$|^\s*(?:[-*]|\d{1,2}\.)\s+|^\|\s*(?:Do|Don't)\s*\|$|"
                  r"^\|-+\|$|\||\*\*Q:\*\*|^A:", " ", text)
    return text.replace(card["policy"]["brand"]["name"], " ")


def about_opening(markdown: str, card: dict[str, Any], n: int = 6) -> str:
    from scripts.guidelines_ai.validate import _bodies, heading_for

    body = _bodies(markdown).get(heading_for("about", card), "")
    body = re.sub(r"^\s*(?:[-*]|\d{1,2}\.)\s+|\*\*Q:\*\*", " ", body)
    return " ".join(re.findall(r"[\w'’]+", body.lower())[:n])


def ngrams(text: str, n: int = 8) -> set[str]:
    tokens = re.findall(r"[\w'’₹#@]+", text.lower())
    return {" ".join(tokens[i:i + n]) for i in range(len(tokens) - n + 1)}


def _drop_phrases(text: str, phrases: list[str]) -> str:
    low = text.lower()
    for phrase in sorted(phrases, key=len, reverse=True):
        low = low.replace(phrase.lower(), " ")
    return low


def jaccard_neighbours(sets: dict[str, set[str]]) -> dict[str, tuple[str | None, float]]:
    """Nearest neighbour of each document by word 5-gram Jaccard."""
    from scripts.guidelines_ai.validate import jaccard

    ids = sorted(sets)
    out = {}
    for a in ids:
        best = max(((b, jaccard(sets[a], sets[b])) for b in ids if b != a), key=lambda x: x[1],
                   default=(None, 0.0))
        out[a] = (best[0], round(best[1], 4))
    return out


def pct(values: list[float], q: float) -> float | None:
    import numpy as np

    return round(float(np.percentile(values, q)), 4) if values else None


def product_sheet_baseline(product_docs: Path, n: int = BASELINE_BRANDS) -> dict[str, Any]:
    """Nearest-neighbour 5-gram Jaccard among the first product sheet of ``n`` brand folders
    (sorted): what normal overlap looks like between documents of different brands."""
    from app.ai.rag.extract import extract_pdf
    from scripts.guidelines_ai.validate import shingles

    sets: dict[str, set[str]] = {}
    for folder in sorted(p for p in product_docs.iterdir() if p.is_dir()):
        pdfs = sorted(folder.glob("*.pdf"))
        if not pdfs:
            continue
        try:
            doc = extract_pdf(pdfs[0], folder.name)
        except Exception:  # no text layer, broken file: take the next brand
            continue
        text = "\n".join(p.text for p in doc.pages).lower().replace(folder.name.replace("-", " "),
                                                                    " ")
        sets[folder.name] = shingles(text)
        if len(sets) == n:
            break
    nn = jaccard_neighbours(sets)
    sims = [s for _, s in nn.values()]
    return {"brands": len(sets), "files": "first PDF (sorted) of the first brand folders (sorted)",
            "p50": pct(sims, 50), "p95": pct(sims, 95), "max": max(sims) if sims else None}


def diversity(docs: dict[str, str], cards: dict[str, dict[str, Any]],
              baseline: dict[str, Any] | None = None) -> dict:
    from scripts.guidelines_ai.validate import _bodies, card_phrases, shingles, words

    openings = Counter(about_opening(docs[b], cards[b]) for b in docs)
    shared = {o: n for o, n in openings.items() if n >= 2}
    written = {b: model_written(docs[b], cards[b]) for b in docs}
    drop = {b: card_phrases(cards[b]) for b in docs}
    sets = {b: shingles(written[b], drop=drop[b]) for b in docs}
    nn = jaccard_neighbours(sets) if len(docs) > 1 else {}
    sims = [s for _, s in nn.values()]
    limit = baseline.get("p95") if baseline else None
    grams = Counter(g for b in docs for g in ngrams(_drop_phrases(written[b], drop[b])))
    headings = Counter(tuple(k for k in _bodies(docs[b])) for b in docs)
    planned: Counter = Counter()
    realised: Counter = Counter()
    for b, md in docs.items():
        noise = cards[b]["style"]["noise"]
        sections = _bodies(md)
        for flag, present in (
                ("faq_section", "Frequently asked questions" in sections),
                ("devanagari_summary", "मुख्य नियम" in sections),
                ("last_updated", "Last updated:" in md),
                ("omitted_section", not any(x["key"] == noise["omitted_section"]
                                            for x in cards[b]["style"]["sections"]))):
            want = bool(noise[flag])
            planned[flag] += want
            realised[flag] += want and present
    return {
        "docs": len(docs),
        "shared_about_openings": len(shared),
        "top_openings": openings.most_common(5),
        "jaccard_5gram_nearest_neighbour": {"p50": pct(sims, 50), "p95": pct(sims, 95),
                                            "max": max(sims) if sims else None},
        "baseline_product_sheets": baseline,
        "flagged_over_baseline_p95": sorted(
            [(a, b, s) for a, (b, s) in nn.items() if limit is not None and s > limit],
            key=lambda x: -x[2]),
        "top_8gram_phrases": [(g, n) for g, n in grams.most_common(10) if n > 1],
        "distinct_heading_sequences": len(headings),
        "average_words": round(sum(words(doc_text(t)) for t in docs.values()) / len(docs), 1)
        if docs else None,
        "noise_planned_vs_realised": {k: f"{realised[k]}/{planned[k]}" for k in planned},
    }


# ---- run and report ------------------------------------------------------------------------------------


def _manifest(base: Path) -> dict[str, dict[str, Any]]:
    path = base / "docs_manifest.jsonl"
    if not path.exists():
        return {}
    return {r["brand_id"]: r for r in map(json.loads, path.read_text(encoding="utf-8")
                                          .splitlines()) if r}


def _write_manifest(base: Path, manifest: dict[str, dict[str, Any]]) -> None:
    lines = [json.dumps(manifest[b], sort_keys=True, ensure_ascii=False) for b in sorted(manifest)]
    (base / "docs_manifest.jsonl").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))


def finished(entry: dict[str, Any] | None) -> bool:
    return bool(entry) and entry.get("pipeline") == PIPELINE and entry.get("status") in FINISHED


def record(result: dict[str, Any], writer: Writer, base: Path) -> dict[str, Any]:
    from scripts.guidelines_ai.verify import VERIFIER_PROMPT

    entry = {k: result[k] for k in ("brand_id", "status", "repair_rounds", "repaired_sections",
                                    "rounds", "card_sha256", "tokens", "seconds")}
    lists = ("drops", "deleted", "final_units", "dropped_sections", "planned_optional",
             "unplanned_optional")
    for k in ("section_words", "calls", "written_by", *lists):
        entry[k] = result.get(k, [] if k in lists else {})
    entry.update(writer=writer.writer_name, model=writer.model, prompt_version=PROMPT_VERSION,
                 pipeline=PIPELINE,
                 verifier_model=writer.verifier[1] if writer.verifier else None,
                 verifier_prompt=VERIFIER_PROMPT if writer.verifier else None,
                 file=None, sha256=None)
    if result["markdown"]:
        path = base / "docs" / f"{result['brand_id']}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(result["markdown"].encode("utf-8"))
        entry.update(file=f"docs/{path.name}",
                     sha256=hashlib.sha256(result["markdown"].encode("utf-8")).hexdigest())
    return entry


def daily_report(base: Path, day: str, run: dict[str, Any]) -> Path:
    """reports/daily_<day>.json: this quota day's runs, added up."""
    path = base / "reports" / f"daily_{day}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.loads(path.read_text(encoding="utf-8")) if path.exists()
            else {"day": day, "runs": []})
    data["runs"].append(run)
    total: Counter = Counter()
    for r in data["runs"]:
        total.update({k: v for k, v in r.items()
                      if isinstance(v, int | float) and not isinstance(v, bool)})
        total.update({f"status_{k}": v for k, v in r.get("status", {}).items()})
    data["totals"] = dict(total)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def budget_stop(card: dict[str, Any], budget: Any, model: str,
                v_model: str | None) -> str | None:
    """Why the next brand can't start within the 24 h budgets (with the time to resume), or
    None when its estimated cost fits."""
    from scripts.guidelines_ai.budget import next_quota_day_start, when

    cap = budget.request_caps.get(model)
    if cap is not None and budget.requests_today(model) + CALLS_PER_BRAND > cap:
        return (f"Daily request cap: {model} has {budget.requests_today(model)}/{cap} requests "
                f"today and a brand may need {CALLS_PER_BRAND}. Resume after "
                f"{when(next_quota_day_start())} with --resume.")
    est_w, est_v = brand_estimate(card)
    if budget.fits(model, est_w) and (v_model is None or budget.fits(v_model, est_v)):
        return None
    resume = max(budget.resume_at(model, est_w),
                 budget.resume_at(v_model, est_v) if v_model else 0)
    return (f"Budget: the next brand ({card['policy']['brand']['id'][:8]}) needs about {est_w} "
            f"writer and {est_v} verifier tokens; used in the last 24 h: writer "
            f"{budget.used_24h(model)}/{budget.budget_for(model)}"
            + (f", verifier {budget.used_24h(v_model)}/{budget.budget_for(v_model)}"
               if v_model else "")
            + f". Resume after {when(resume)} with --resume.")


def guideline_settings() -> Any:
    """GUIDELINE_* values from the environment or the root .env (scripts only)."""
    from pydantic_settings import BaseSettings, SettingsConfigDict

    from app.core.config import Settings

    class GuidelineSettings(BaseSettings):
        model_config = SettingsConfigDict(env_file=Settings.model_config.get("env_file"),
                                          env_file_encoding="utf-8", extra="ignore")
        guideline_daily_token_budget: int = DEFAULT_TOKEN_BUDGET
        guideline_verifier_daily_token_budget: int = DEFAULT_TOKEN_BUDGET
        guideline_reserve_for_judge: bool = False
        guideline_writer: str = "gemini"
        guideline_gemini_per_day: int = GEMINI_PER_DAY
        guideline_verifier: str = "gpt-oss-20b"
        guideline_verifier_20b_daily_token_budget: int = VERIFIER_TOKEN_BUDGET
        guideline_verifier_120b_daily_token_budget: int = VERIFIER_TOKEN_BUDGET
        guideline_verifier_qwen_daily_token_budget: int = VERIFIER_TOKEN_BUDGET
        guideline_verifier_per_day: int = VERIFIER_PER_DAY
        guideline_verifier_tokens_per_minute: int = VERIFIER_TOKENS_PER_MINUTE

    return GuidelineSettings()


def verifier_budget(env: Any, name: str) -> int:
    return {"gpt-oss-120b": env.guideline_verifier_120b_daily_token_budget,
            "qwen": env.guideline_verifier_qwen_daily_token_budget}.get(
        name, env.guideline_verifier_20b_daily_token_budget)


def select(cards: dict[str, dict[str, Any]], args: argparse.Namespace) -> list[dict[str, Any]]:
    if args.pilot:
        return pilot(list(cards.values()))
    if args.ids:
        wanted = [x.strip() for x in args.ids.split(",") if x.strip()]
        return [c for w in wanted for b, c in sorted(cards.items()) if b.startswith(w)]
    todo = sorted(cards.values(), key=lambda c: c["policy"]["brand"]["id"])
    if args.brands == "published":
        todo = [c for c in todo if c["policy"]["brand"]["has_published_campaign"]]
    return todo


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Write AI sample guidelines from the cards.")
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    group = r.add_mutually_exclusive_group(required=True)
    group.add_argument("--pilot", action="store_true")
    group.add_argument("--brands", choices=("published", "all"))
    group.add_argument("--ids", help="comma-separated brand ids or id prefixes")
    r.add_argument("--limit", type=int)
    r.add_argument("--resume", action="store_true",
                   help="skip brands already finished on this pipeline")
    r.add_argument("--no-verifier", action="store_true", help="code checks only")
    r.add_argument("--until-done", action="store_true",
                   help="unattended: sleep through budget stops and 429s until every brand is "
                        "finished (create STOP_GUIDELINES in the data folder to stop)")
    sub.add_parser("report")
    sub.add_parser("recheck-v6", help="keep accepted v6 documents that pass the new checks")
    rv = sub.add_parser("reverify", help="re-verify accepted brands with another verifier model")
    rv.add_argument("--verifier", default="gpt-oss-120b")
    rv.add_argument("--limit", type=int)
    args = p.parse_args(argv)

    from app.core.config import settings
    from scripts.guidelines_ai.budget import GroqBudget, quota_day, reserved
    from scripts.guidelines_ai.cards import read_cards
    from scripts.guidelines_ai.verify import VERIFIER_MODEL, verifier_model

    base = Path(settings.bb_data) / "guidelines_ai_v1"
    env = guideline_settings()
    writer_name = env.guideline_writer.strip().lower()
    if args.command == "run" and writer_name == "qwen":
        why = reserved(base, env.guideline_reserve_for_judge)
        if why:  # Qwen is kept for the run 3 judge: before anything is read, built or sent
            print(f"Qwen is reserved for the run 3 judge ({why}): no guideline calls made. Use "
                  "GUIDELINE_WRITER=gemini.")
            return 0
    cards = {c["policy"]["brand"]["id"]: c for c in read_cards(base)}
    brand_names = sorted({c["policy"]["brand"]["name"] for c in cards.values()})
    manifest = _manifest(base)

    if args.command == "report":
        return report(base, cards, manifest, Path(settings.bb_data) / "product_docs")
    if args.command == "reverify":
        return reverify(base, cards, manifest, args.verifier, args.limit, env)
    if args.command == "recheck-v6":
        return recheck_v6(base, cards, manifest, brand_names)

    if args.until_done:
        from scripts.guidelines_ai.runner import run_until_done

        return run_until_done(base, cards, brand_names, env, select(cards, args),
                              reload_env=guideline_settings)
    todo = select(cards, args)
    (base / "reports").mkdir(parents=True, exist_ok=True)
    if args.pilot:  # the whole pilot, before --resume narrows it
        (base / "reports" / "pilot_brands.txt").write_text(
            "\n".join(c["policy"]["brand"]["id"] for c in todo) + "\n", encoding="utf-8")
    if args.resume:
        todo = [c for c in todo if not finished(manifest.get(c["policy"]["brand"]["id"]))]
    todo = todo[: args.limit] if args.limit else todo

    chat, model, info = writer_model(writer_name)
    v_name = env.guideline_verifier.strip().lower()
    verifier = None if args.no_verifier else verifier_model(v_name)
    v_model = verifier[1] if verifier else f"{VERIFIER_MODEL}@off"
    token_budgets = {v_model: verifier_budget(env, v_name)}
    caps = {v_model: VERIFIER_PER_DAY}
    if writer_name == "qwen":
        token_budgets[model] = env.guideline_daily_token_budget
    else:
        caps[model] = env.guideline_gemini_per_day
    budget = GroqBudget(base / "guidelines_calls.json", per_minute=PER_MINUTE, per_day=None,
                        tokens_per_minute=TOKENS_PER_MINUTE, token_budgets=token_budgets,
                        request_caps=caps, log_path=base / "guidelines_token_log.jsonl")
    writer = Writer(base, chat, model, budget, info=info, verifier=verifier,
                    reserve=lambda: reserved(base, env.guideline_reserve_for_judge),
                    writer_name=writer_name,
                    judge_cache=Path(settings.bb_data) / "rag_eval" / "judge_cache.json")
    started = time.perf_counter()
    status: Counter = Counter()
    stop_reason = None
    print(f"writer {writer_name} {model}: {budget.requests_today(model)} requests today"
          + (f" (cap {caps[model]})" if model in caps else "")
          + f"; verifier {v_model}: {budget.used_24h(v_model)}/"
          f"{verifier_budget(env, v_name)} tokens in the last 24 h, "
          f"{budget.requests_today(v_model)}/{VERIFIER_PER_DAY} requests today; {len(todo)} "
          "brands", flush=True)
    try:
        for n, card in enumerate(todo, 1):
            if writer_name == "qwen":
                writer.check_reserve()
            stop = budget_stop(card, budget, model, v_model if verifier else None)
            if stop:
                raise Stop(stop)
            result = generate_one(card, writer, brand_names)
            manifest[result["brand_id"]] = record(result, writer, base)
            _write_manifest(base, manifest)
            status[result["status"]] += 1
            t = result["tokens"]
            print(f"  {n}/{len(todo)} {result['brand_id'][:8]} {result['status']} "
                  f"(dropped {len(result['drops'])}, repaired "
                  f"{result['repaired_sections'] or '-'}, deleted {len(result['deleted'])}; writer "
                  f"{t.get('writer_in', 0) + t.get('writer_out', 0)}, verifier "
                  f"{t.get('verifier_in', 0) + t.get('verifier_out', 0)} tokens; "
                  f"{result['seconds']} s)", flush=True)
    except Stop as stop:
        stop_reason = str(stop)
        print(stop_reason)
    finally:
        run = {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "brands_planned": len(todo),
               "brands_done": sum(status.values()), "status": dict(status), "writer": model,
               "writer_name": writer_name,
               "verifier": verifier[1] if verifier else None, "prompt_version": PROMPT_VERSION,
               "pipeline": PIPELINE, "writer_calls": writer.calls["writer"],
               "repair_calls": writer.calls["repair"], "verifier_calls": writer.calls["verifier"],
               "rate_limited_429": writer.calls["rate_limited"],
               "failed_calls": writer.calls["failed"], **dict(writer.tokens),
               "writer_tokens_24h": budget.used_24h(model),
               "verifier_tokens_24h": budget.used_24h(v_model),
               "paced_wait_seconds": round(budget.waited_seconds, 1),
               "seconds": round(time.perf_counter() - started, 1),
               "writer_requests_today": budget.requests_today(model),
               "verifier_requests_today": budget.requests_today(v_model),
               "stopped": stop_reason}
        (base / "reports" / f"run_{time.strftime('%Y%m%d_%H%M%S')}.json").write_text(
            json.dumps(run, indent=2), encoding="utf-8")
        daily_report(base, quota_day(), run)
        print(json.dumps(run, indent=2))
    return 0


V6_PIPELINE = "codesections_v3"


def out_from_units(card: dict[str, Any], final_units: list[dict[str, Any]]) -> dict[str, Any]:
    """A document's structured output rebuilt from the units recorded in the manifest."""
    from scripts.guidelines_ai.validate import DEVANAGARI_KEY, OFF_TOPIC, shape

    out: dict[str, Any] = {"sections": [], "off_topic": [], "devanagari_summary": []}
    sections: dict[str, dict[str, Any]] = {}
    for u in final_units:
        key = u["section"]
        entry = {"text": u["text"], "fact_ids": u.get("fact_ids") or [], "id": u["id"],
                 "written_by": u.get("written_by", "model")}
        if key == OFF_TOPIC:
            out["off_topic"].append(entry)
            continue
        if key == DEVANAGARI_KEY:
            out["devanagari_summary"].append(entry)
            continue
        sec = sections.setdefault(key, {"key": key})
        want = shape(card, key)
        if want == "qa":
            n = int(re.sub(r"\D", "", u["id"].split(".")[-1]) or 1)
            pairs = sec.setdefault("qa", [])
            pair = next((x for x in pairs if x["n"] == n), None)
            if pair is None:
                pair = {"q": "", "a": "", "n": n, "fact_ids": entry["fact_ids"],
                        "written_by": entry["written_by"]}
                pairs.append(pair)
            pair["q" if ".q" in u["id"] else "a"] = u["text"]
        else:
            sec.setdefault(want, []).append(entry)
    out["sections"] = list(sections.values())
    return out


def recheck_v6(base: Path, cards: dict[str, dict[str, Any]], manifest: dict[str, dict],
               brand_names: list[str]) -> int:
    """Accepted v6 documents (codesections_v3) that pass every current check are kept."""
    out = recheck(base, cards, manifest, brand_names, V6_PIPELINE, "archive_v6_pilot",
                  "recheck_v6.json")
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def recheck(base: Path, cards: dict[str, dict[str, Any]], manifest: dict[str, dict],
            brand_names: list[str], from_pipeline: str, archive_name: str,
            report_name: str) -> dict[str, Any]:
    """Accepted documents of ``from_pipeline`` that pass every check of this pipeline are kept
    on it ("kept_from"), re-rendered by code when an optional section is no longer planned; the
    others are left unfinished, so the next run re-writes them. They are archived first, since
    a re-run overwrites docs/."""
    import shutil

    from scripts.guidelines_ai import validate as v

    archive = base / archive_name / "docs"
    archive.mkdir(parents=True, exist_ok=True)
    rows = []
    for b, m in sorted(manifest.items()):
        if m.get("pipeline") != from_pipeline or m.get("status") not in ACCEPTED \
                or not m.get("file") or b not in cards:
            continue
        shutil.copyfile(base / m["file"], archive / Path(m["file"]).name)
        card = v.plan_view(cards[b])
        # an optional section dropped after the repair (accepted that way) stays dropped
        card["style"]["optional_sections"] = [k for k in card["style"]["optional_sections"]
                                              if k not in m.get("dropped_sections", [])]
        out = out_from_units(card, m.get("final_units", []))
        _kept, drops = v.fact_id_drops(card, out)
        found = v.issues(card, out, brand_names)
        reasons = ([f"{d['id']}: {d['type']}" for d in drops]
                   + [f"{i.get('id', i['section'])}: {i['reason']}" for i in found])
        rows.append({"brand_id": b, "kept": not reasons, "reasons": reasons})
        if not reasons:
            markdown = v.render(card, out)
            (base / m["file"]).write_bytes(markdown.encode("utf-8"))
            units = v.units(card, out)
            manifest[b] = {**m, "pipeline": PIPELINE, "kept_from": from_pipeline,
                           "sha256": hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
                           "final_units": [{k: u[k] for k in ("id", "section", "text",
                                                              "fact_ids", "written_by")}
                                           for u in units],
                           "planned_optional": card["style"]["optional_sections"],
                           "unplanned_optional": card["style"].get("unplanned_optional", [])}
    (base / archive_name / "docs_manifest.jsonl").write_text(
        "\n".join(json.dumps(manifest[r["brand_id"]], sort_keys=True, ensure_ascii=False)
                  for r in rows) + "\n", encoding="utf-8")
    _write_manifest(base, manifest)
    out = {"from": from_pipeline, "checked": len(rows), "kept": sum(r["kept"] for r in rows),
           "rows": rows}
    (base / "reports").mkdir(parents=True, exist_ok=True)
    (base / "reports" / report_name).write_text(json.dumps(out, indent=2, ensure_ascii=False),
                                                encoding="utf-8")
    return out


def reverify(base: Path, cards: dict[str, dict[str, Any]], manifest: dict[str, dict],
             name: str, limit: int | None, env: Any) -> int:
    """Re-verify the accepted brands' model-written sentences with another verifier model
    (one call per brand, cached per sentence and model) and report agreement: a sentence the
    other model fails is a possible miss of the model that accepted it."""
    from scripts.guidelines_ai import verify as ver
    from scripts.guidelines_ai.budget import GroqBudget

    chat, model, info = ver.verifier_model(name)
    budget = GroqBudget(base / "guidelines_calls.json", per_minute=PER_MINUTE, per_day=None,
                        tokens_per_minute=TOKENS_PER_MINUTE,
                        token_budgets={model: verifier_budget(env, name)},
                        request_caps={model: VERIFIER_PER_DAY},
                        log_path=base / "guidelines_token_log.jsonl")
    writer = Writer(base, None, "none", budget, verifier=(chat, model, info))
    accepted = sorted(b for b, m in manifest.items()
                      if m.get("pipeline") == PIPELINE and m.get("status") in ACCEPTED)
    rows = []
    try:
        for b in accepted[:limit] if limit else accepted:
            m = manifest[b]
            us = [u for u in m.get("final_units", []) if u.get("written_by") != "code"]
            raw = writer.verify(cards[b], m["card_sha256"], us) or {}
            flags = ver.findings(raw, us)
            m.setdefault("reverified", {})[name] = {"model": model, "flags": flags,
                                                    "raw": {k: raw.get(k) for k in
                                                            ("unsupported", "contradictions")}}
            rows.append({"brand_id": b, "accepted_by": m.get("verifier_model"),
                         "flags": flags, "sentences": len(us)})
            print(f"  {b[:8]} {len(us)} sentences: {len(flags)} failing flags from {name}",
                  flush=True)
    except Stop as stop:
        print(str(stop))
    _write_manifest(base, manifest)
    agree = sum(not r["flags"] for r in rows)
    out = {"verifier": model, "brands": len(rows), "agree_no_failing_flags": agree,
           "possible_misses": [{"brand_id": r["brand_id"], **f} for r in rows
                               for f in r["flags"]]}
    (base / "reports" / f"reverify_{name}.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def _units_in(markdown: str) -> list[int]:
    """[1] per model-written unit of a rendered document (list lines, table rows, Q/A pairs,
    prose sentences), without the label, title, FAQ and contact: for the drop rate."""
    from scripts.guidelines_ai.validate import FAQ_HEADING, SENTENCE, _bodies

    count = []
    for heading, body in _bodies(markdown).items():
        if heading in (FAQ_HEADING,) or heading.lower().startswith("contact"):
            continue
        for line in body.split("\n"):
            line = line.strip()
            if not line or re.fullmatch(r"\|\s*(?:Do|Don't)\s*\||\|-+\|", line) or \
                    line.startswith("A:") or line.startswith("Last updated"):
                continue
            if re.match(r"^(?:[-*]|\d{1,2}\.)\s|^\||^\*\*Q:", line):
                count.append(1)
            else:
                count += [1] * len([x for x in SENTENCE.split(line) if x.strip()])
    return count


def _reason_kind(reason: str) -> str:
    if reason.startswith("verifier"):
        return ":".join(reason.split(":")[:2])
    kind = reason.split(":")[0].split("(")[0].strip()
    return re.sub(r"\d+", "N", kind)


def report(base: Path, cards: dict[str, dict[str, Any]], manifest: dict[str, dict],
           product_docs: Path | None = None, remaining: int | None = None) -> int:
    import shutil

    from app.services.knowledge import default_encoder
    from scripts.guidelines_ai import validate as v
    from scripts.guidelines_ai.budget import GroqBudget

    current = {b: m for b, m in manifest.items() if m.get("pipeline") == PIPELINE}
    docs = {b: (base / m["file"]).read_text(encoding="utf-8") for b, m in current.items()
            if m.get("file")}
    encoder = default_encoder()
    count = encoder.count_tokens if encoder is not None else (lambda t: int(len(t.split()) * 1.4))
    chunk_words, per_doc = [], []
    for b, md in docs.items():
        stats = v.chunk_stats(md, f"{cards[b]['policy']['brand']['name']} - sample guideline "
                                  "(AI-written)", count)
        per_doc.append(stats["chunks"])
        chunk_words += stats["words"]
    status = Counter(m["status"] for m in current.values())
    code_kinds = Counter(_reason_kind(i["reason"]) for m in current.values()
                         for rnd in m.get("rounds", []) for i in rnd.get("code", []))
    flags = Counter(u["kind"] for m in current.values() for rnd in m.get("rounds", [])
                    for u in (rnd.get("verifier_raw") or {}).get("unsupported", []))
    contradictions = sum(len((rnd.get("verifier_raw") or {}).get("contradictions", []))
                         for m in current.values() for rnd in m.get("rounds", []))
    units_written = sum(len(m.get("drops", [])) for m in current.values()) + sum(
        sum(_units_in(md)) for md in docs.values())
    drops = Counter(d["type"] for m in current.values() for d in m.get("drops", []))
    deletes = Counter(_reason_kind(d["reason"]) for m in current.values()
                      for d in m.get("deleted", []))
    gemini_calls = [m.get("calls", {}).get("writer", 0) + m.get("calls", {}).get("repair", 0)
                    for m in current.values()]
    verifier_calls = [m.get("calls", {}).get("verifier", 0) for m in current.values()]
    seconds = [m.get("seconds", 0) for m in current.values()]
    code_words = model_words = 0
    share = {}
    for b, m in current.items():
        cw = sum(v.words(u["text"]) for u in m.get("final_units", [])
                 if u.get("written_by") == "code")
        mw = sum(v.words(u["text"]) for u in m.get("final_units", [])
                 if u.get("written_by") != "code")
        if m.get("file"):
            code_words, model_words = code_words + cw, model_words + mw
            share[b] = cw / (cw + mw) if cw + mw else 0.0
    w_tok = [m["tokens"].get("writer_in", 0) + m["tokens"].get("writer_out", 0)
             for m in current.values()]
    v_tok = [m["tokens"].get("verifier_in", 0) + m["tokens"].get("verifier_out", 0)
             for m in current.values()]
    env = guideline_settings()
    left = remaining if remaining is not None else len(cards) - len(
        [m for m in current.values() if m["status"] in FINISHED])
    per_brand = (sum(w_tok) / len(w_tok)) if w_tok else None
    per_brand_v = (sum(v_tok) / len(v_tok)) if v_tok else None
    per_brand_calls = (sum(gemini_calls) / len(gemini_calls)) if gemini_calls else None
    v_budget = verifier_budget(env, env.guideline_verifier.strip().lower())
    days = (None if not per_brand_calls else round(max(
        left * per_brand_calls / env.guideline_gemini_per_day,
        left * (per_brand_v or 0) / v_budget), 1))
    published = sum(c["policy"]["brand"]["has_published_campaign"] for c in cards.values())
    avg_seconds = sum(seconds) / len(seconds) if seconds else 0
    published_time = None if not per_brand_calls else {
        "brands": published,
        "days_by_gemini_cap": round(published * per_brand_calls / env.guideline_gemini_per_day,
                                    1),
        "days_by_verifier_budget": {
            name: round(published * (per_brand_v or 0) / verifier_budget(env, name), 1)
            for name in ("gpt-oss-20b", "gpt-oss-120b")},
        "verifier_budgets": {name: verifier_budget(env, name)
                             for name in ("gpt-oss-20b", "gpt-oss-120b")},
        "hours_of_running": round(published * avg_seconds / 3600, 1)}
    dropped_by_section = Counter(k for m in current.values() for k in m.get("dropped_sections", []))
    about_model_words = {b: sum(v.words(u["text"]) for u in m.get("final_units", [])
                                if u["section"] == "about" and u.get("written_by") != "code")
                         for b, m in current.items() if m.get("file")}
    baseline = (product_sheet_baseline(product_docs)
                if product_docs is not None and product_docs.is_dir() else None)
    # every verifier finding with its unit text, for reading (real invention or false flag)
    findings_path = base / "reports" / "verifier_findings.jsonl"
    findings_path.parent.mkdir(parents=True, exist_ok=True)
    with findings_path.open("w", encoding="utf-8", newline="\n") as f:
        for b, m in sorted(current.items()):
            for n, rnd in enumerate(m.get("rounds", []), 1):
                raw = rnd.get("verifier_raw") or {}
                for u in raw.get("unsupported", []) + raw.get("contradictions", []):
                    f.write(json.dumps({"brand_id": b, "round": n, **u}, ensure_ascii=False)
                            + "\n")
    # four accepted documents for reading: 2 typical, the shortest, the most repaired
    accepted = {b: m for b, m in current.items() if m.get("file")}
    samples = {}
    if accepted:
        length = {b: v.words(doc_text(docs[b])) for b in accepted}
        ordered = sorted(accepted, key=lambda b: length[b])
        samples["shortest"] = ordered[0]
        dropped = [b for b in accepted if accepted[b].get("dropped_sections")]
        if dropped:
            samples["optional_dropped"] = max(dropped, key=lambda b: (
                len(accepted[b]["dropped_sections"]), b))
        if about_model_words:
            samples["longest_model_about"] = max(about_model_words,
                                                 key=lambda b: (about_model_words[b], b))
        median = length[ordered[len(ordered) // 2]]
        typical = [b for b in sorted(accepted, key=lambda b: (abs(length[b] - median), b))
                   if b not in samples.values()]
        for n, b in enumerate(typical[:2], 1):
            samples[f"typical_{n}"] = b
        folder = base / "reports" / "samples"
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
        for label, b in samples.items():
            name = re.sub(r"[^a-z0-9]+", "-", cards[b]["policy"]["brand"]["name"].lower())
            shutil.copyfile(base / accepted[b]["file"], folder / f"{label}_{name}_{b[:8]}.md")
            (folder / f"{label}_{name}_{b[:8]}.card.json").write_text(
                json.dumps(cards[b], ensure_ascii=False, indent=1), encoding="utf-8")
    budget = GroqBudget(base / "guidelines_calls.json", log_path=base / "guidelines_token_log.jsonl")
    def archived(folder: str) -> dict[str, str]:
        path = base / folder / "docs"
        return ({f.stem: f.read_text(encoding="utf-8") for f in sorted(path.glob("*.md"))
                 if f.stem in cards} if path.is_dir() else {})

    v2_docs, v6_docs = archived("archive_v2_pilot"), archived("archive_v6_pilot")
    out = {"prompt_version": PROMPT_VERSION, "pipeline": PIPELINE,
           "writers": dict(Counter(m.get("writer") for m in current.values())),
           "status": dict(status), "brands": len(current),
           "fact_id_drops": {"by_type": dict(drops), "dropped": sum(drops.values()),
                             "units_written": units_written,
                             "rate": round(sum(drops.values()) / units_written, 4)
                             if units_written else None},
           "deletes_after_repair_by_kind": dict(deletes.most_common()),
           "optional_sections_dropped": {"brands": sum(bool(m.get("dropped_sections"))
                                                       for m in current.values()),
                                         "by_section": dict(dropped_by_section.most_common())},
           "kept_from_v6": sum(bool(m.get("kept_from")) for m in current.values()),
           "gemini_requests_per_brand": {"avg": round(per_brand_calls, 2)
                                         if per_brand_calls else None,
                                         "p95": pct(gemini_calls, 95)},
           "verifier_calls_per_brand": {"avg": round(sum(verifier_calls) / len(verifier_calls), 2)
                                        if verifier_calls else None,
                                        "max": max(verifier_calls) if verifier_calls else None},
           "verifier_models": dict(Counter(m.get("verifier_model") for m in current.values())),
           "text_written_by": {"code_words": code_words, "model_words": model_words,
                               "code_share": round(code_words / (code_words + model_words), 3)
                               if code_words + model_words else None,
                               "note": "section text of accepted documents; the label line, "
                                       "title, headings, FAQ and contact are code-written too"},
           "published_brands_time": published_time,
           "code_check_failures_by_kind": dict(code_kinds.most_common()),
           "verifier_flags_by_kind": dict(flags), "verifier_contradictions": contradictions,
           "writer_tokens_per_brand": {"avg": round(per_brand) if per_brand else None,
                                       "p95": pct(w_tok, 95), "total": sum(w_tok)},
           "verifier_tokens_per_brand": {"avg": round(per_brand_v) if per_brand_v else None,
                                         "p95": pct(v_tok, 95), "total": sum(v_tok)},
           "tokens_in_last_24h": {e: budget.used_24h(e) for e in sorted(
               {x["model"] for x in budget._log()})},
           "remaining_brands": left, "days_at_budget": days,
           "budgets": {"gemini_requests_per_day": env.guideline_gemini_per_day,
                       "verifier_tokens_per_24h": v_budget,
                       "verifier": env.guideline_verifier},
           "chunks_per_doc": {"p50": pct(per_doc, 50), "max": max(per_doc) if per_doc else None},
           "words_per_chunk": {"p50": pct(chunk_words, 50),
                               "max": max(chunk_words) if chunk_words else None,
                               "over_150": sum(w > 150 for w in chunk_words)},
           "token_counter": "E5 tokenizer" if encoder is not None else "words x 1.4",
           "samples": samples,
           "diversity": diversity(docs, cards, baseline),
           "diversity_v2_qwen_pilot": diversity(v2_docs, cards, baseline) if v2_docs else None,
           "diversity_v6_pilot": diversity(v6_docs, cards, baseline) if v6_docs else None}
    (base / "reports").mkdir(parents=True, exist_ok=True)
    (base / "reports" / "report.json").write_text(json.dumps(out, indent=2, ensure_ascii=False),
                                                  encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
