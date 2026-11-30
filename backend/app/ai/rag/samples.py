"""AI sample guidelines (R8): how they are marked and how an answer that cites one is labelled.

The samples are written offline by scripts/guidelines_ai and loaded by
``scripts.guidelines_ai.load``: GUIDELINE documents, SHARED_WITH_CREATORS, brand-wide (no
product, no campaign), filename ``ai-sample-guideline-<brand id>.md``, and every chunk's
metadata ``provenance = AI_SAMPLE``. Behind RAG_SAMPLE_GUIDELINES_ENABLED (default off): off,
retrieval never returns those chunks (app/repositories/chunk_search_repo.py); on, an answer that
cites one carries ``disclaimer`` and the citation ``source_kind = AI_SAMPLE_GUIDELINE``.
"""

from __future__ import annotations

from collections.abc import Iterable

PROVENANCE = "AI_SAMPLE"
FILENAME_PREFIX = "ai-sample-guideline-"
SOURCE_DOCUMENT = "DOCUMENT"
SOURCE_SAMPLE = "AI_SAMPLE_GUIDELINE"
LABEL = "Based on a sample guideline written by BrandBridge AI. Not issued by {brand}."


def disclaimer(brands: Iterable[str]) -> str | None:
    """The answer's label for the brands whose sample guideline it cites; None for none."""
    names = list(dict.fromkeys(b.strip() for b in brands if b and b.strip()))
    if not names:
        return None
    joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]
    return LABEL.format(brand=joined)
