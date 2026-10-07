"""Explicit supported encoders; add a new adapter here without changing the worker."""

from app.ml.embedding_models.bge_small_en import BGESmallEnglish
from app.ml.embedding_models.multilingual_e5_small import MultilingualE5Small
from app.ml.embedding_models.qwen3_embedding_0_6b import Qwen3Embedding06B

MODELS = {"bge": BGESmallEnglish, "e5": MultilingualE5Small, "qwen": Qwen3Embedding06B}


def load_model(key, **options):
    """Load one local encoder; model weights are never loaded during API startup."""
    return MODELS[key](**options)
