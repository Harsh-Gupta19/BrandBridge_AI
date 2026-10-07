"""Multilingual E5: passage/query prefixes are required even for non-English text."""

from app.ml.embedding_models.base import ModelSpec, TextEncoder


class MultilingualE5Small(TextEncoder):
    spec = ModelSpec(
        "e5",
        "intfloat/multilingual-e5-small",
        384,
        512,
        document_prefix="passage: ",
        query_prefix="query: ",
    )
