"""O5 (HPC Topic 2): tokens per prompt section, and output lengths → a max_tokens cap per prompt.

    backend/.venv/bin/python hpc/t2/prompt_tokens.py

Input side: the synthetic prompt sets (``prompts/*.jsonl``, built from the app's real prompt
builders by ``make_prompts.py``) counted with Qwen2.5's own tokenizer (the model we served on
Kaggle, same revision). Sections: the system message (static rules: the same for every request,
so a prefix cache can reuse it), the user message (this request's facts), the chat-template
tokens around them, and the JSON schema sent as ``response_format`` (not part of the prompt on
vLLM; providers may add it). The totals are checked against vLLM's own ``prompt_tokens``.

Output side: the reply lengths vLLM reported in the Kaggle runs (run 3: RAG prompts, run 4:
chain prompts and A7), per prompt. Replies cut at ``max_tokens`` (a runaway) are failures, not
lengths, and are left out.

Cap = max(p99 × 1.2, what the prompt itself allows), rounded up to a multiple of 32. The
measured model (Qwen2.5-3B) may write shorter answers than the production one, so the cap never
goes below the prompt's own limit (RAG: 120 words; explain: one sentence of 45 words plus a
"One flag:" sentence). Words → tokens: × 1.4, plus 40 tokens of JSON and citations. No fixed cap
for the agreement draft: it rewrites every input clause, so its length grows with the input.

Writes ``hpc/t2/plots/o5_tokens.json`` and prints the tables. Downloads the public tokenizer
(no data is sent anywhere).
"""

from __future__ import annotations

import json
import math
import statistics
import zipfile
from pathlib import Path

T2 = Path(__file__).resolve().parent
PROMPTS = T2 / "prompts"
RUNS = T2 / "kaggle_runs"
OUT = T2 / "plots" / "o5_tokens.json"
MODEL, REVISION = "Qwen/Qwen2.5-3B-Instruct", "aa8e72537993ba99e69dfaafa59ed015b17504d1"
PROMPT_NAMES = {"rag": "knowledge_answer_v1", "explain": "explain_match_v1",
                "brief_parser": "campaign_parser_v1", "agreement": "agreement_draft_v1"}
CAP_MARGIN, CAP_STEP = 1.2, 32
# words the prompt allows the answer (knowledge_answer_v1.MAX_ANSWER_WORDS; explain_match_v1.md
# rule 6: 45 words + a short "One flag:" sentence); None = the output grows with the input
PROMPT_ALLOWANCE_WORDS: dict[str, int | None] = {"rag": 120, "explain": 65,
                                                 "brief_parser": 0, "agreement": None}


def pct(values: list[float], q: float) -> float:
    ordered = sorted(values)
    k = (len(ordered) - 1) * q / 100
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def cap(p99: float, allowance_words: int | None) -> int | None:
    """max(p99 × 1.2, the prompt's own allowance), rounded up to a multiple of CAP_STEP;
    ``None`` when the output grows with the input (no fixed cap)."""
    if allowance_words is None:
        return None
    floor = allowance_words * 1.4 + 40 if allowance_words else 0
    return int(math.ceil(max(p99 * CAP_MARGIN, floor) / CAP_STEP) * CAP_STEP)


def input_side(tok) -> dict[str, dict]:
    rows = [json.loads(line) for f in ("rag_prompts.jsonl", "chain_prompts.jsonl")
            for line in (PROMPTS / f).read_text().splitlines() if line]
    per: dict[str, list[dict]] = {}
    for row in rows:
        msgs = row["messages"]
        system = next(m["content"] for m in msgs if m["role"] == "system")
        user = next(m["content"] for m in msgs if m["role"] == "user")
        full = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=True)
        n_sys, n_user = len(tok(system)["input_ids"]), len(tok(user)["input_ids"])
        schema = row["response_format"]["json_schema"]["schema"]
        # the static prefix: the chat template up to and including the system message
        prefix = tok.apply_chat_template([{"role": "system", "content": system}],
                                         tokenize=True)
        per.setdefault(row["item"], []).append({
            "system": n_sys, "user": n_user, "template": len(full) - n_sys - n_user,
            "total": len(full), "static_prefix": len(prefix),
            "schema": len(tok(json.dumps(schema))["input_ids"]),
            "system_text_same": None, "system_hash": hash(system)})
    out = {}
    for item, prompts in per.items():
        out[item] = {k: statistics.mean(p[k] for p in prompts)
                     for k in ("system", "user", "template", "total", "static_prefix", "schema")}
        out[item]["n_prompts"] = len(prompts)
        out[item]["static_share"] = out[item]["static_prefix"] / out[item]["total"]
        out[item]["one_system_text"] = len({p["system_hash"] for p in prompts}) == 1
        out[item]["totals"] = [p["total"] for p in prompts]
    return out


def vllm_counts() -> dict[str, dict]:
    """vLLM's prompt_tokens and completion_tokens per bench sample, matched to the prompt."""
    files = {"t2_run_20261130_1318.zip": ("A2-3b-fp16-2", "rag_prompts.jsonl"),
             "t2_run_20261201_0423.zip": ("A2-3b-fp16-chain-guidance", "chain_prompts.jsonl")}
    out: dict[str, dict] = {}
    for zip_name, (prefix, prompt_file) in files.items():
        path = RUNS / zip_name
        if not path.is_file():
            continue
        items = [json.loads(line)["item"] for line in
                 (PROMPTS / prompt_file).read_text().splitlines() if line]
        maxes = [json.loads(line)["max_tokens"] for line in
                 (PROMPTS / prompt_file).read_text().splitlines() if line]
        z = zipfile.ZipFile(path)
        name = next(n for n in z.namelist() if n.startswith(f"bench_runs/{prefix}"))
        for line in z.read(name).decode().splitlines():
            s = json.loads(line)
            if not s["ok"]:
                continue
            i = s["index"] % len(items)
            entry = out.setdefault(items[i], {"in": {}, "out": [], "runaway": 0})
            entry["in"].setdefault(i, s["tokens_in"])
            if s["tokens_out"] >= maxes[i]:
                entry["runaway"] += 1
            else:
                entry["out"].append(s["tokens_out"])
    # A7 (run 4): every prompt once guided and once free
    a7 = RUNS / "t2_run_20261201_0423.zip"
    if a7.is_file():
        for line in zipfile.ZipFile(a7).read("a7_guided_json.jsonl").decode().splitlines():
            r = json.loads(line)
            entry = out.setdefault(r["item"], {"in": {}, "out": [], "runaway": 0})
            if r["finish_reason"] == "length":
                entry["runaway"] += 1
            elif r["tokens_out"]:
                entry["out"].append(r["tokens_out"])
    return out


def main() -> dict:
    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(MODEL, revision=REVISION)
    inp = input_side(tok)
    measured = vllm_counts()
    result = {"model": MODEL, "revision": REVISION,
              "cap_rule": "max(p99 x 1.2, prompt allowance words x 1.4 + 40), step 32",
              "items": {}}
    print(f"{'prompt':<14} {'system':>7} {'user':>6} {'tmpl':>5} {'total':>6} {'vLLM':>6} "
          f"{'static':>7} {'schema':>7} | {'n out':>5} {'p50':>5} {'p95':>5} {'p99':>5} "
          f"{'max':>5} {'runaway':>7} {'cap':>5}")
    for item, i in inp.items():
        m = measured.get(item, {"in": {}, "out": [], "runaway": 0})
        vllm_in = statistics.mean(m["in"].values()) if m["in"] else None
        outs = m["out"]
        row = {**{k: v for k, v in i.items() if k != "totals"}, "prompt": PROMPT_NAMES[item],
               "vllm_prompt_tokens": vllm_in, "n_out": len(outs), "runaway": m["runaway"]}
        if outs:
            row.update(out_p50=pct(outs, 50), out_p95=pct(outs, 95), out_p99=pct(outs, 99),
                       out_max=max(outs),
                       cap=cap(pct(outs, 99), PROMPT_ALLOWANCE_WORDS[item]))
        result["items"][item] = row
        print(f"{item:<14} {i['system']:>7.0f} {i['user']:>6.0f} {i['template']:>5.0f} "
              f"{i['total']:>6.0f} {vllm_in or 0:>6.0f} {i['static_share']:>6.0%} "
              f"{i['schema']:>7.0f} | {len(outs):>5} {row.get('out_p50', 0):>5.0f} "
              f"{row.get('out_p95', 0):>5.0f} {row.get('out_p99', 0):>5.0f} "
              f"{row.get('out_max', 0):>5} {m['runaway']:>7} {str(row.get('cap') or 'none'):>5}")
    OUT.write_text(json.dumps(result, indent=1) + "\n")
    print(f"→ {OUT.relative_to(T2.parent.parent)}")
    return result


if __name__ == "__main__":
    main()
