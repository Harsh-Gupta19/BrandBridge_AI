# B5: streaming answers - findings (not built)

Decision (1 Dec 2026): **B5 is not built.** The handover said it can slip; a spike showed it would
not deliver much and would need an answer-prompt change. Re-run the spike if Groq's behaviour
changes: `backend/scripts/rag_streaming_spike.py` (one real Groq call per argument, synthetic text).

## What was measured (1 Dec 2026, Groq, a 2-excerpt synthetic question)

| Mode | `qwen/qwen3.8-27b` | `openai/gpt-oss-120b` |
|---|---|---|
| json_schema (what `ask` uses): content chunks | **1** (the whole JSON) | **1** |
| json_schema: total | 0.66 s | 1.23 s |
| plain text: chunks / first chunk / total | 87 / 0.38 s / 0.51 s | 14 / 1.55 s / 1.59 s |

- With a json_schema response Groq sends the whole JSON in one chunk, so the answer text cannot
  be streamed out of the structured reply that `KnowledgeAnswerService` checks (status, citations,
  verbatim `evidence_quotes`, then numbers).
- Qwen returned the keys in alphabetical order (`answer` first); gpt-oss kept the schema order.
- The model call is already short: about 0.7 s (Qwen) and 1.2 s (gpt-oss). Streaming would save
  well under a second of model time.

## What real streaming would take
A new prompt (v3): the answer as plain text first, then a structured trailer (citations, quotes,
status). Verify at the end with `_judge`, and send a `replace` event when the checks change the
text. That changes answer behaviour, so it needs a `scripts.rag_judge` evaluation (Groq, small
batches) before it can ship. About 1-2 days, plus `POST /knowledge/ask/stream` (SSE: meta, token,
citations, replace, done, error), `RAG_STREAMING_ENABLED` / `VITE_RAG_STREAMING_ENABLED`, and a
fallback to `/knowledge/ask`.

A cheaper option if progress feedback is wanted: the same SSE endpoint with phase events
(searching, writing) and one final answer. No prompt change, answers identical to `ask`
(about 3-4 hours).

## Ask models today
`ask` uses only the first Groq model (`LLM_FALLBACK_*`, Qwen). The gpt-oss-120b fallback
(`LLM_FALLBACK2_*`) is used by the chains, not by Ask. Wiring it into Ask (Qwen, then gpt-oss-120b,
then quoted passages, never Gemini) is separate from streaming and could be done on its own.
