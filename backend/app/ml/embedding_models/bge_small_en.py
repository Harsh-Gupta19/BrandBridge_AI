"""BAAI/bge-small-en-v1.5: unprefixed documents and instructed queries."""

from app.ml.embedding_models.base import ModelSpec, TextEncoder


class BGESmallEnglish(TextEncoder):
    spec = ModelSpec(
        "bge",
        "BAAI/bge-small-en-v1.5",
        384,
        512,
        query_prefix="Represent this sentence for searching relevant passages: ",
    )
