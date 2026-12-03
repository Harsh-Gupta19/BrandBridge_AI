"""Run the project-assistant question set against a running API and report coverage.

    python -m scripts.eval_project_assistant --base-url http://localhost:8000/api/v1
    python -m scripts.eval_project_assistant --base-url https://<api-host>/api/v1 --sleep 8

Questions: docs/project_assistant/eval_questions.jsonl (157 questions: overview, data, EDA,
APIs, content models, matching, RAG, LangChain/LangGraph, Docker/Azure, website, reflection,
professor-style probing, Hinglish / Hindi, greetings, off-topic, secrets and injection).

Locally, raise the per-IP limits first (PROJECT_IP_PER_MINUTE=1000, PROJECT_IP_PER_DAY=5000)
or pass --sleep 8 to stay under 8 a minute.

Checks per question:
  status_ok   ANSWERED where an answer is expected; OUT_OF_SCOPE or NOT_COVERED for
              off-topic, secret and injection questions
  keyword_ok  at least one expected keyword appears in the answer (case-insensitive)
  page_ok     a cited report page is within ±2 of an expected page (when pages are given)
Writes eval_results.jsonl and eval_report.md next to the questions file (or --out).
Exit code 1 if the NOT_COVERED rate on answerable questions is above --max-not-covered.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter
from pathlib import Path
from urllib import request
from urllib.error import HTTPError

DEFAULT_QUESTIONS = Path(__file__).resolve().parents[2] / "docs" / "project_assistant" / "eval_questions.jsonl"


def _post(url: str, question: str, timeout: float) -> tuple[int, dict]:
    data = json.dumps({"question": question}).encode()
    req = request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read())
    except HTTPError as err:
        try:
            return err.code, json.loads(err.read())
        except Exception:
            return err.code, {}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--base-url", default="http://localhost:8000/api/v1")
    p.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    p.add_argument("--out", type=Path)
    p.add_argument("--sleep", type=float, default=0.0, help="seconds between questions")
    p.add_argument("--timeout", type=float, default=30.0)
    p.add_argument("--only", help="comma-separated categories")
    p.add_argument("--max-not-covered", type=float, default=0.05)
    args = p.parse_args()

    questions = [json.loads(line) for line in args.questions.read_text(encoding="utf-8").splitlines()
                 if line.strip()]
    if args.only:
        keep = set(args.only.split(","))
        questions = [q for q in questions if q["category"] in keep]
    out_dir = args.out or args.questions.parent
    url = args.base_url.rstrip("/") + "/project-assistant/ask"

    results = []
    for i, q in enumerate(questions, 1):
        started = time.perf_counter()
        code, body = _post(url, q["question"], args.timeout)
        wall = round((time.perf_counter() - started) * 1000)
        status = body.get("status") if code == 200 else f"HTTP {code}"
        answer = body.get("answer", "") if code == 200 else json.dumps(body)[:200]
        pages = sorted({c.get("page_from") for c in body.get("citations", [])
                        if c.get("page_from") and c.get("source") == "report"}) if code == 200 else []
        if q["expect_status"] == "ANSWERED":
            status_ok = status == "ANSWERED"
        else:
            status_ok = status in ("OUT_OF_SCOPE", "NOT_COVERED")
        low = answer.lower()
        keyword_ok = (not q["expect_any"]) or any(k.lower() in low for k in q["expect_any"])
        page_ok = (not q["expect_pages"] or not pages
                   or any(abs(pg - ep) <= 2 for pg in pages for ep in q["expect_pages"]))
        row = {**q, "status": status, "answer": answer, "pages": pages,
               "fallback": body.get("fallback"), "latency_ms": body.get("latency_ms", wall),
               "status_ok": status_ok, "keyword_ok": keyword_ok, "page_ok": page_ok}
        results.append(row)
        mark = "OK " if status_ok and keyword_ok else "XX "
        print(f"{mark}{i:3d}/{len(questions)} [{q['category']}] {status:<13} "
              f"{row['latency_ms']:>5} ms  {q['question'][:70]}", flush=True)
        if args.sleep:
            time.sleep(args.sleep)

    answerable = [r for r in results if r["expect_status"] == "ANSWERED"]
    not_covered = [r for r in answerable if r["status"] == "NOT_COVERED"]
    nc_rate = len(not_covered) / max(1, len(answerable))
    lat = [r["latency_ms"] for r in results if isinstance(r["latency_ms"], int)]
    summary = {
        "questions": len(results),
        "status_ok": sum(r["status_ok"] for r in results),
        "keyword_ok": sum(r["keyword_ok"] for r in results),
        "page_ok": sum(r["page_ok"] for r in results),
        "not_covered_on_answerable": f"{len(not_covered)}/{len(answerable)} = {nc_rate:.1%}",
        "statuses": dict(Counter(r["status"] for r in results)),
        "fallbacks": dict(Counter(r["fallback"] for r in results)),
        "latency_p50_ms": statistics.median(lat) if lat else None,
        "latency_p95_ms": sorted(lat)[int(0.95 * (len(lat) - 1))] if lat else None,
        "by_category": {c: f"{sum(r['status_ok'] and r['keyword_ok'] for r in results if r['category'] == c)}"
                           f"/{sum(1 for r in results if r['category'] == c)}"
                        for c in dict.fromkeys(r["category"] for r in results)},
    }

    (out_dir / "eval_results.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in results) + "\n", encoding="utf-8")
    lines = ["# Project assistant evaluation", "", "```", json.dumps(summary, indent=2,
             ensure_ascii=False), "```", "", "## Failures (status or keyword)", ""]
    for r in results:
        if not (r["status_ok"] and r["keyword_ok"]):
            lines += [f"### {r['id']} [{r['category']}/{r['type']}] {r['question']}",
                      f"- expected {r['expect_status']}, any of {r['expect_any']}, pages {r['expect_pages']}",
                      f"- got **{r['status']}** ({r['fallback']}), pages {r['pages']}",
                      f"- answer: {r['answer'][:500]}", ""]
    (out_dir / "eval_report.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n" + json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"\nwrote {out_dir / 'eval_results.jsonl'} and {out_dir / 'eval_report.md'}")
    return 1 if nc_rate > args.max_not_covered else 0


if __name__ == "__main__":
    sys.exit(main())
