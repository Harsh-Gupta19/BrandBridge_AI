"""Qwen3 0.6B: native 1024 dimensions, optional trained reduced output."""

from app.ml.embedding_models.base import DEFAULT_INSTRUCTION, ModelSpec, TextEncoder


class Qwen3Embedding06B(TextEncoder):
    spec = ModelSpec("qwen", "Qwen/Qwen3-Embedding-0.6B", 1024, 32768, supports_reduction=True)

    def query_input(self, query: str, instruction: str = DEFAULT_INSTRUCTION) -> str:
        """Attach task intent to queries only; corpus documents have no instruction."""
        if not query.strip() or not instruction.strip():
            raise ValueError("Query and instruction must be nonempty")
        if "\n" in instruction or "\r" in instruction:
            raise ValueError("Qwen instruction must be a single line")
        return f"Instruct: {instruction.strip()}\nQuery:{query.strip()}"
