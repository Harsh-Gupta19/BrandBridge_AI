# Mock LLM (HPC Topic 2 · P5)

An OpenAI-compatible `/v1/chat/completions` server with realistic timing, used to measure
BrandBridge's LLM paths without Gemini or any real data. It answers with **schema-valid JSON**
that passes the app's own checks (citations, "no invented numbers", clause count), so the app
takes its normal path and not its fallbacks.

## Run it (127.0.0.1 only)

From the repository root, with the backend virtualenv:

```bash
backend/.venv/bin/python hpc/t2/mock_llm/server.py --port 8001
# refuses any host that is not a loopback address
```

Point the backend at it in your shell only (never in `.env` committed files):

```bash
export LLM_PROVIDER=openai_compatible
export LLM_BASE_URL=http://127.0.0.1:8001/v1
export LLM_MODEL=mock-llm
export LLM_API_KEY=mock-key            # any non-empty value; the mock ignores it
```

Quick check:

```bash
curl -s http://127.0.0.1:8001/health
curl -sN http://127.0.0.1:8001/v1/chat/completions -H 'content-type: application/json' \
  -d '{"model":"mock-llm","stream":true,"messages":[{"role":"user","content":"hello"}]}'
```

## Timing model

```
TTFT   = queue + MOCK_LLM_TTFT_MS + prompt_tokens × MOCK_LLM_PREFILL_MS_PER_1K / 1000
decode = output_tokens × MOCK_LLM_TOKEN_MS
```

Output length comes from a per-schema profile (`AnswerOutput` 120 tokens, `ExplanationOutput` 60,
`ProposalDraftOutput` 220, `AgreementDraftOutput` 300, `BriefDraftOutput` 150, otherwise 100)
unless `MOCK_LLM_OUTPUT_TOKENS` is set. `max_tokens` cuts the reply (`finish_reason: length`),
like a real model. Tokens are estimated as characters ÷ 4.

## Settings

| Env | Header (per request) | Default | Meaning |
|---|---|---|---|
| `MOCK_LLM_TTFT_MS` | `X-Mock-Ttft-Ms` | 300 | time to first token |
| `MOCK_LLM_TOKEN_MS` | `X-Mock-Token-Ms` | 25 | time per output token (TPOT) |
| `MOCK_LLM_PREFILL_MS_PER_1K` | `X-Mock-Prefill-Ms-Per-1k` | 0 | extra TTFT per 1,000 prompt tokens |
| `MOCK_LLM_OUTPUT_TOKENS` | `X-Mock-Output-Tokens` | profile | answer length |
| `MOCK_LLM_ERROR` | `X-Mock-Error` | — | `timeout`, `429`, `400`, `422`, `500`, `503`, `invalid_json`, `reject_json_schema` |
| `MOCK_LLM_ERROR_RATE` | `X-Mock-Error-Rate` | 1.0 | share of requests that get the error |
| `MOCK_LLM_ERROR_EVERY` | `X-Mock-Error-Every` | 0 | n > 0: exactly every n-th eligible request fails (a fixed count; a random rate on few requests can give zero failures) |
| `MOCK_LLM_ERROR_MODELS` | `X-Mock-Error-Models` | — | comma list: only requests for these models get the error (fail the primary, not the fallback) |
| `MOCK_LLM_REJECT_STATUS` | `X-Mock-Reject-Status` | 400 | status code `reject_json_schema` answers with (400 or 422) |
| `MOCK_LLM_MAX_CONCURRENCY` | — | 0 | >0: requests queue like a busy GPU (`usage.queue_time`) |
| `MOCK_LLM_TIMEOUT_SLEEP_S` | — | 30 | how long `timeout` hangs |
| `MOCK_LLM_SEED` | — | 0 | makes the error rate reproducible |

`usage` has the OpenAI fields plus Groq-style `queue_time`, `prompt_time` and `completion_time`
(seconds). Both streaming (`stream: true`, with `stream_options.include_usage`) and
non-streaming replies are supported, for `response_format: json_schema` and for `tools`.

## Tests

```bash
DATABASE_URL=postgresql+psycopg://x:x@127.0.0.1:1/x backend/.venv/bin/python -m pytest hpc/t2/tests
```

The tests start the mock on a free 127.0.0.1 port and call it through the app's real
`get_chat_model` → `extract_with_stats` for every chain schema.
