"""The unattended run (Prompt 7): every published brand, in order, until done.

    python -m scripts.guidelines_ai.generate run --brands published --until-done

- Skips brands already finished on the current pipeline (accepted or rejected). Accepted
  documents of the previous pipeline (codesections_v4) are kept if they pass every check.
- Writer: Gemini (GUIDELINE_GEMINI_PER_DAY requests per quota day). Requests per minute: 6 while
  the file RAG_EVAL_DONE is absent from the data folder, 12 once it exists.
- Verifiers, each within its own 24 h token budget (180,000 of Groq's 200,000), 900 requests a
  day and 7,000 tokens a minute (GUIDELINE_VERIFIER_*; re-read at every wake-up and at least
  hourly while waiting), used only after
  passing the canary test (canary.py): gpt-oss-20b, then gpt-oss-120b (its canary runs once it
  has room), then Qwen (only after RESERVE_FOR_JUDGE is deleted; checked before every brand; only
  for documents Gemini wrote). Each brand uses the first one with budget. Once 120b passes, the
  5-brand re-verification with 120b runs once (reports/reverify_gpt-oss-120b_v8.json).
- On a budget stop or a 429: sleep until there is room (checking for STOP_GUIDELINES every
  minute), then go on with the same brand.
- Stops and reports when, over the last 30 brands of this run, more than 20% are rejected; when
  the verifier fails more than 3 sentences of one brand; or when a failure type appears that no
  earlier run had.
- progress.md (in reports/) after every brand and before every sleep.

Stop safely: create an empty file STOP_GUIDELINES in the data folder (or press Ctrl+C); every
model answer is cached, so a stopped run loses nothing. Start again with the same command.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

STOP_FILE = "STOP_GUIDELINES"
RAG_EVAL_DONE = "RAG_EVAL_DONE"
VERIFIER_ORDER = ("gpt-oss-20b", "gpt-oss-120b", "qwen")
PREVIOUS_PIPELINE = "codesections_v4"
CANARY_TOKENS = 22_000          # 5 documents verified from scratch (~3-4k each, with margin)
REVERIFY_TOKENS = 15_000
REJECTION_WINDOW, REJECTION_LIMIT = 30, 0.20
MAX_FLAGS_PER_BRAND = 3
CALL_FAILED_LIMIT = 3           # transient writer failures before a brand is given up
# failure kinds seen in the pilots (codesections_v1-v4); a kind outside these stops the run
KNOWN_FAILURE_KINDS = frozenset({
    "section has N words", "section missing or empty", "format", "document has N words",
    "numbers not on the card", "मुख्य नियम has N lines", "'guaranteed' outside a negative sentence",
    "cites facts outside its section", "bare prohibition", "language codes instead of names",
    "invented or forbidden detail", "verifier: unsupported rule", "verifier: unsupported process",
    "verifier: unsupported timeline", "verifier: unsupported payment",
    "verifier: unsupported tool", "verifier: unsupported promise", "verifier: contradicts the card",
    "verifier call failed", "writer call failed", "Devanagari outside मुख्य नियम",
    "Hinglish sentence beyond the card's allowance", "payment wording doesn't match its trigger",
    "qualifier lost", "mentions the omitted topic payment", "mentions the omitted topic approval",
    "mentions the omitted topic posting", "mentions the omitted topic usage_rights",
    "mentions the omitted topic exclusivity", "writer call failed N times",
    "says [...] but the brand has no campaign",
})


def verifier_id(name: str, verifiers: dict[str, str | None]) -> str:
    """The model id a verifier is logged under ("<model>@<host>"), without building it."""
    from app.ai.llm.provider import fallback_info
    from app.core.config import settings

    config = settings if verifiers[name] is None else settings.model_copy(
        update={"llm_fallback_model": verifiers[name]})
    info = fallback_info(config)
    return f"{info['model']}@{info['base_url_host'] or info['provider']}"


def kind_of(reason: str) -> str:
    """A failure reason without its details: "section has N words", "verifier: unsupported
    rule", "cites facts outside its section"."""
    import re

    kind = ":".join(reason.split(":")[:2]) if reason.startswith("verifier: ") else         reason.split(":")[0]
    kind = re.sub(r"\[.*?\]", "[...]", kind.split("(")[0])
    return re.sub(r"\d+", "N", kind).strip()


def per_minute_now(base: Path) -> int:
    return 12 if (base / RAG_EVAL_DONE).exists() else 6


def failure_kinds(entry: dict[str, Any]) -> set[str]:
    kinds = set()
    for rnd in entry.get("rounds", []):
        for i in rnd.get("code", []) + rnd.get("verifier", []) + rnd.get("after_deletes", []):
            kinds.add(kind_of(i["reason"]))
    return kinds


def failing_flags(entry: dict[str, Any]) -> int:
    return sum(len(rnd.get("verifier", [])) for rnd in entry.get("rounds", []))


def stop_reason(recent: list[str], entry: dict[str, Any], known: set[str]) -> str | None:
    """Why the unattended run must stop after this brand, or None."""
    window = recent[-REJECTION_WINDOW:]
    if len(window) >= REJECTION_WINDOW:
        share = window.count("rejected") / len(window)
        if share > REJECTION_LIMIT:
            return (f"{window.count('rejected')} of the last {len(window)} brands were rejected "
                    f"({share:.0%} > {REJECTION_LIMIT:.0%})")
    flags = failing_flags(entry)
    if flags > MAX_FLAGS_PER_BRAND:
        return f"the verifier failed {flags} sentences of {entry['brand_id'][:8]}"
    new = failure_kinds(entry) - known
    if new:
        return f"a new failure type in {entry['brand_id'][:8]}: {sorted(new)}"
    return None


def choose_verifier(budget: Any, candidates: list[tuple[str, str]], tokens: int,
                    caps: dict[str, int]) -> str | None:
    """The first verifier (name, model id) with room for ``tokens`` and a request left today."""
    for name, model in candidates:
        if budget.fits(model, tokens) and budget.requests_today(model) < caps.get(model, 10**9):
            return name
    return None


def sleep_until(at: float, base: Path, sleep: Callable[[float], None],
                now: Callable[[], float], wake: Callable[[], bool] | None = None) -> bool:
    """Sleep until ``at`` in steps of a minute, or until ``wake()`` (e.g. RESERVE_FOR_JUDGE was
    deleted); False if STOP_GUIDELINES appeared."""
    while now() < at:
        if (base / STOP_FILE).exists():
            return False
        if wake is not None and wake():
            return True
        sleep(min(60.0, max(1.0, at - now())))
    return not (base / STOP_FILE).exists()


def summary(manifest: dict[str, dict], todo: list[str]) -> dict[str, Any]:
    from scripts.guidelines_ai.generate import FINISHED, PIPELINE

    entries = [manifest[b] for b in todo if manifest.get(b, {}).get("pipeline") == PIPELINE
               and manifest[b].get("status") in FINISHED]
    status = Counter(e["status"] for e in entries)
    planned = Counter(k for e in entries for k in e.get("planned_optional", []))
    dropped = Counter(k for e in entries for k in e.get("dropped_sections", []))
    unplanned = Counter(k for e in entries for k in e.get("unplanned_optional", []))
    return {"done": len(entries), "left": len(todo) - len(entries), "status": dict(status),
            "accepted": sum(n for s, n in status.items() if s != "rejected"),
            "rejected": status.get("rejected", 0),
            "optional": {"planned": dict(planned), "dropped": dict(dropped),
                         "not_planned": dict(unplanned)},
            "verifiers": dict(Counter(e.get("verifier_model") for e in entries)),
            "kept_from_previous": sum(bool(e.get("kept_from")) for e in entries)}


def write_progress(base: Path, manifest: dict[str, dict], todo: list[str], budget: Any,
                   models: dict[str, str], state: str, notes: list[str], run: dict[str, Any],
                   capacity: dict[str, float]) -> Path:
    from scripts.guidelines_ai.budget import when

    s = summary(manifest, todo)
    st = s["status"]
    per_day = capacity.get("brands_per_day") or 0
    finish = (time.time() + s["left"] / per_day * 86400) if per_day and s["left"] else None
    lines = [
        "# Guideline run: progress",
        "",
        f"Updated {time.strftime('%Y-%m-%d %H:%M')}. State: {state}",
        "",
        f"- Done {s['done']} / {len(todo)}; left {s['left']}",
        f"- Accepted {s['accepted']}: first try {st.get('passed', 0)}, after repair "
        f"{st.get('passed_repair', 0)}, after deletes {st.get('passed_deletes', 0)}, optional "
        f"sections dropped {st.get('passed_optional_dropped', 0)} (kept from the previous "
        f"pipeline: {s['kept_from_previous']})",
        f"- Rejected {s['rejected']}",
        f"- This run: {run['brands']} brands in {run['seconds'] / 3600:.1f} h of work",
        "",
        "## Optional sections",
        f"- Planned: {s['optional']['planned'] or '-'}",
        f"- Dropped after the repair: {s['optional']['dropped'] or '-'}",
        f"- Not planned (under 2 facts of their own): {s['optional']['not_planned'] or '-'}",
        "",
        "## Tokens and requests (last 24 h, from the call log)",
    ]
    for label, model in models.items():
        cap = budget.request_caps.get(model)
        limit = budget.budget_for(model)
        lines.append(f"- {label} ({model}): {budget.used_24h(model)} tokens"
                     + (f" of {limit}" if limit else "")
                     + f"; {budget.requests_today(model)} requests today"
                     + (f" of {cap}" if cap else ""))
    lines += ["", "## Verifiers", *([f"- {n}" for n in notes] or ["-"]), "",
              f"## Estimated finish: {when(finish) if finish else '-'}"
              + (f" (about {per_day:.0f} brands a day at these budgets)" if per_day else ""), ""]
    path = base / "reports" / "progress.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def run_until_done(base: Path, cards: dict[str, dict], brand_names: list[str], env: Any,
                   selected: list[dict], *, sleep: Callable[[float], None] = time.sleep,
                   now: Callable[[], float] = time.time,
                   build_writer: Callable[[], tuple] | None = None,
                   build_verifier: Callable[[str], tuple] | None = None,
                   max_brands: int | None = None,
                   reload_env: Callable[[], Any] | None = None) -> int:
    from scripts.guidelines_ai import canary
    from scripts.guidelines_ai import generate as gen
    from scripts.guidelines_ai.budget import GroqBudget, next_quota_day_start, reserved, when
    from scripts.guidelines_ai.verify import VERIFIERS, verifier_model

    build_writer = build_writer or gen.gemini_model
    build_verifier = build_verifier or verifier_model
    todo = [c["policy"]["brand"]["id"] for c in selected]
    manifest = gen._manifest(base)
    gen.recheck(base, cards, manifest, brand_names, PREVIOUS_PIPELINE, "archive_v7_pilot",
                "recheck_v7.json")
    known = set(KNOWN_FAILURE_KINDS)
    for m in manifest.values():  # every kind the earlier runs saw
        if str(m.get("pipeline", "")).startswith("codesections_"):
            known |= failure_kinds(m)

    chat, w_model, info = build_writer()
    ids = {name: verifier_id(name, VERIFIERS) for name in VERIFIER_ORDER}
    budget = GroqBudget(base / "guidelines_calls.json", per_minute=per_minute_now(base),
                        per_day=None, tokens_per_minute=gen.TOKENS_PER_MINUTE,
                        log_path=base / "guidelines_token_log.jsonl")

    def apply_budgets() -> None:
        """The GUIDELINE_* budgets onto the budget object; re-run at every wake-up."""
        budget.token_budgets = {ids[n]: gen.verifier_budget(env, n) for n in ids}
        budget.request_caps = {w_model: env.guideline_gemini_per_day,
                               **{ids[n]: env.guideline_verifier_per_day for n in ids}}
        budget.model_tokens_per_minute = {ids[n]: env.guideline_verifier_tokens_per_minute
                                          for n in ids}
        budget.per_minute = per_minute_now(base)

    apply_budgets()
    writer = gen.Writer(base, chat, w_model, budget, info=info, writer_name="gemini")
    verifiers: dict[str, tuple] = {}
    run = {"brands": 0, "seconds": 0.0}
    recent: list[str] = []
    call_failed: Counter = Counter()
    notes: list[str] = []
    stopped: set[str] = set()  # verifiers that ran out mid-brand; skipped until the next sleep
    models = {"writer gemini": w_model, **{f"verifier {n}": ids[n] for n in VERIFIER_ORDER}}

    def verifier(name: str) -> tuple:
        if name not in verifiers:
            chat_v, model_v, info_v = build_verifier(name)
            verifiers[name] = (chat_v, model_v, info_v)
            ids[name] = model_v
            apply_budgets()
        return verifiers[name]

    def capacity() -> dict[str, float]:
        usable = [n for n in VERIFIER_ORDER if canary.passed(canary.load(base, n))]
        tokens = sum(gen.verifier_budget(env, n) for n in usable)
        return {"brands_per_day": min(env.guideline_gemini_per_day / gen.CALLS_PER_BRAND,
                                      tokens / 3000) if usable else 0}

    def progress(state: str) -> None:
        verdicts = []
        for n in VERIFIER_ORDER:
            r = canary.load(base, n)
            verdicts.append(f"{n}: " + ("canary not run yet" if r is None else
                                        f"canary {r['caught']}/{r['planted']} caught, "
                                        f"{len(r['false_flags'])} false flags, "
                                        f"{'passed' if r['passed'] else 'FAILED (not used)'}"))
        write_progress(base, manifest, todo, budget, models, state, verdicts + notes, run,
                       capacity())

    while True:
        if (base / STOP_FILE).exists():
            progress(f"stopped: {STOP_FILE} found")
            return 0
        left = [b for b in todo if not gen.finished(manifest.get(b))]
        if not left or (max_brands is not None and run["brands"] >= max_brands):
            progress("finished" if not left else f"paused after {run['brands']} brands")
            return 0
        qwen_free = reserved(base, env.guideline_reserve_for_judge) is None
        # canaries for the verifiers not tried yet, once they have room
        for name in ("gpt-oss-120b", "qwen"):
            if canary.load(base, name) is not None or (name == "qwen" and not qwen_free):
                continue
            if budget.fits(ids[name], CANARY_TOKENS):
                result = canary.run_canary(base, cards, manifest, name, verifier(name), budget,
                                           (gen.PIPELINE, PREVIOUS_PIPELINE))
                notes.append(f"canary on {name}: {result['caught']}/{result['planted']} caught, "
                             f"{len(result['false_flags'])} false flags")
        marker = base / "reports" / "reverify_gpt-oss-120b_v8.json"
        if canary.passed(canary.load(base, "gpt-oss-120b")) and not marker.exists() \
                and budget.fits(ids["gpt-oss-120b"], REVERIFY_TOKENS):
            gen.reverify(base, cards, manifest, "gpt-oss-120b", 5, env)
            data = json.loads((base / "reports" / "reverify_gpt-oss-120b.json").read_text(
                encoding="utf-8"))
            marker.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            misses = sorted({x["brand_id"][:8] for x in data.get("possible_misses", [])})
            notes.append(f"120b re-verified {data['brands']} accepted brands: flags 20b didn't "
                         f"raise in {misses or 'none'}")
            manifest = gen._manifest(base)
        usable = [n for n in VERIFIER_ORDER if canary.passed(canary.load(base, n))
                  and (n != "qwen" or qwen_free)]
        brand = left[0]
        card = cards[brand]
        _est_w, est_v = gen.brand_estimate(card)
        cap = env.guideline_gemini_per_day
        name = choose_verifier(budget, [(n, ids[n]) for n in usable if n not in stopped], est_v,
                               budget.request_caps)
        if budget.requests_today(w_model) + gen.CALLS_PER_BRAND > cap or name is None:
            waits = []
            if budget.requests_today(w_model) + gen.CALLS_PER_BRAND > cap:
                waits.append((next_quota_day_start(), "the Gemini daily cap"))
            if name is None:
                # wake for an approved verifier with room, or an untested one with room for its
                # canary (gpt-oss-120b; Qwen once RESERVE_FOR_JUDGE is gone)
                pending = [n for n in ("gpt-oss-120b", "qwen") if canary.load(base, n) is None
                           and (n != "qwen" or qwen_free)]
                times = ([budget.resume_at(ids[n], est_v) for n in usable]
                         + [budget.resume_at(ids[n], CANARY_TOKENS) for n in pending])
                times = [t for t in times if t != float("inf")]
                waits.append((min(times or [now() + 3600]), "a verifier with room"))
            at, why = max(waits)
            progress(f"waiting for {why} until {when(at)}")
            reserve_was = qwen_free
            # at most an hour, so changed budgets are picked up while waiting
            if not sleep_until(min(at + 30, now() + 3600), base, sleep, now,
                               wake=lambda was=reserve_was, e=env: (
                                   reserved(base, e.guideline_reserve_for_judge) is None)
                               != was):
                progress(f"stopped: {STOP_FILE} found")
                return 0
            env = reload_env() if reload_env else env
            apply_budgets()
            stopped.clear()
            continue
        writer.set_verifier(verifier(name))
        started = now()
        try:
            result = gen.generate_one(card, writer, brand_names)
        except gen.Stop as stop:
            # another approved verifier with room takes the brand at once (its cached sentences
            # are kept); only when none has room, wait, at most an hour at a time
            stopped.add(name)
            others = [(n, ids[n]) for n in usable if n not in stopped]
            if choose_verifier(budget, others, est_v, budget.request_caps) is not None:
                progress(f"switching verifier: {stop}")
                continue
            at = stop.resume_at or now() + 600
            progress(f"waiting until {when(at)}: {stop}")
            if not sleep_until(min(at + 30, now() + 3600), base, sleep, now):
                progress(f"stopped: {STOP_FILE} found")
                return 0
            env = reload_env() if reload_env else env
            apply_budgets()
            stopped.clear()
            continue
        entry = gen.record(result, writer, base)
        if result["status"] == "call_failed":
            call_failed[brand] += 1
            if call_failed[brand] >= CALL_FAILED_LIMIT:
                entry["status"] = "rejected"
                entry["rounds"].append({"code": [{"section": "-", "reason":
                                                  "writer call failed 3 times"}]})
        manifest[brand] = entry
        gen._write_manifest(base, manifest)
        run["brands"] += 1
        run["seconds"] += now() - started
        if entry["status"] == "call_failed":
            todo.append(todo.pop(todo.index(brand)))  # try it again later
            progress("running")
            continue
        recent.append(entry["status"])
        reason = stop_reason(recent, entry, known)
        if reason:
            progress(f"STOPPED: {reason}")
            print(f"Stopped: {reason}")
            return 1
        known |= failure_kinds(entry)
        progress("running")
