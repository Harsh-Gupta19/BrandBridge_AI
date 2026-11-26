# AI Module

The AI package is reserved for capabilities that should remain separate from HTTP routes and database persistence concerns.

Keep LLM calls, embedding generation, RAG retrieval, LangGraph orchestration, deterministic agent tools, and prompt templates independently testable.

- `llm/`: the one chat model and the schema-checked call (`structured.py`).
- `chains/`: LangChain chains, one job each ("Why this match?", proposal draft, brief reading), with a number check; see `docs/ai/langchain-chains.md`.
- `prompts/`: versioned prompts with their output schemas.
- `rag/`, `embeddings/`: document Q&A and search vectors.
- `tools/`: thin wrappers over services for the LangGraph flow (planned, `agents/`).
