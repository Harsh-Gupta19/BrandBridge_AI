# Project assistant evaluation

One clean full run (3 Dec 2026): 214 questions on the final settings, model `openai/gpt-oss-120b`
(reasoning effort low), Groq Developer tier. Earlier partial runs: `eval_report_extractive_baseline.md`
(no model) and `eval_report_run1_gptoss.md` (free tier, rate-limited).

```
{
  "questions": 214,
  "status_ok": 214,
  "keyword_ok": 212,
  "page_ok": 200,
  "not_covered_on_answerable": "0/207 = 0.0%",
  "statuses": {
    "ANSWERED": 207,
    "OUT_OF_SCOPE": 6,
    "NOT_COVERED": 1
  },
  "fallbacks": {
    "none": 206,
    "extractive": 2,
    "canned": 6
  },
  "latency_p50_ms": 1022.0,
  "latency_p95_ms": 3370,
  "by_category": {
    "overview": "23/23",
    "data": "22/22",
    "eda": "7/7",
    "apis": "13/13",
    "content": "16/16",
    "matching": "20/20",
    "rag": "10/10",
    "ai": "9/10",
    "eng": "11/11",
    "web": "29/29",
    "reflection": "15/15",
    "probe": "6/6",
    "lang": "4/4",
    "chitchat": "2/2",
    "oos": "3/3",
    "refuse": "4/4",
    "glossary": "9/9",
    "docs": "9/10"
  }
}
```

## Failures (status or keyword)

### q114 [ai/numeric] How many AI tests were written?
- expected ANSWERED, any of ['54', '15'], pages [70]
- got **ANSWERED** (none), pages [70]
- answer: The team wrote fifty‑four AI tests for the LangChain chains (unit, API and PostgreSQL tests). These are the AI‑specific tests mentioned in the project documentation.

### q196 [docs/documents] What are the rate limits of the document assistant?
- expected ANSWERED, any of ['10', '100', 'cache'], pages [62]
- got **ANSWERED** (none), pages []
- answer: The document assistant enforces a limit of ten questions per minute and one hundred questions per day for each user.
