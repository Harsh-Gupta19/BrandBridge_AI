"""Who may retrieve which documents (docs/rag/README.md §2). Pure data; the SQL that
enforces a scope lives in ``app/repositories/chunk_search_repo.py`` (filtered in SQL, never
after retrieval).

- ``BrandScope``: the brand's own READY documents, any visibility.
- ``CreatorScope``: READY documents with visibility SHARED_WITH_CREATORS whose product is
  the product of a campaign the creator is linked to (``campaigns.product_id =
  documents.product_id``), or whose ``campaign_id`` is such a campaign. Linked means:
    * a proposal by or to the creator (``proposals.creator_profile_id``) that is not
      WITHDRAWN / REJECTED and not a brand DRAFT the creator hasn't been sent;
    * a collaboration (``collaborations.creator_id``) that is not CANCELLED;
    * a recommendation that passed eligibility (``match_scores.creator_id``,
      ``eligibility_status = 'PASS'``).
- ``GlobalScope``: every READY document. Offline evaluation only (the global stress test);
  never built from an API request.

- ``ProjectScope``: the project report and FAQ for the public project assistant (document ids
  from settings, owner_type PROJECT, no brand).

Optional narrowing on every scope: ``product_id`` and ``document_type``. An unknown or
empty scope retrieves nothing.

``include_ai_samples`` (every scope, default False): chunks marked ``provenance = AI_SAMPLE``
(app/ai/rag/samples.py) are left out unless it is True; the API sets it from
RAG_SAMPLE_GUIDELINES_ENABLED. When True, a creator also gets the brand-wide sample guideline
of each brand they have a linked campaign of; ``sample_brand_id`` (set from the campaign asked
about) narrows those samples, and only them, to that campaign's brand.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class BrandScope:
    brand_profile_id: UUID | None
    product_id: UUID | None = None
    document_type: str | None = None
    include_ai_samples: bool = False
    sample_brand_id: UUID | None = None


@dataclass(frozen=True)
class CreatorScope:
    creator_id: UUID | None
    product_id: UUID | None = None
    document_type: str | None = None
    include_ai_samples: bool = False
    sample_brand_id: UUID | None = None
    # A published, discoverable campaign the creator is NOT linked to: its shared product sheet
    # (and nothing else of the brand's) may be searched, so a creator can ask about a product
    # before applying. Set by KnowledgeApiService, never from the request.
    open_campaign_id: UUID | None = None


@dataclass(frozen=True)
class GlobalScope:
    """All READY documents: for offline evaluation only."""

    product_id: UUID | None = None
    document_type: str | None = None
    include_ai_samples: bool = False


@dataclass(frozen=True)
class ProjectScope:
    """The public project assistant: only these READY project documents (owner_type PROJECT,
    no brand). Built only from settings.PROJECT_DOC_IDS, never from a request."""

    document_ids: tuple[UUID, ...] = ()
    product_id: UUID | None = None
    document_type: str | None = None


Scope = BrandScope | CreatorScope | GlobalScope | ProjectScope


def is_empty(scope: object) -> bool:
    """True when the scope can't match anything (so no query is run)."""
    if isinstance(scope, BrandScope):
        return scope.brand_profile_id is None
    if isinstance(scope, CreatorScope):
        return scope.creator_id is None
    if isinstance(scope, ProjectScope):
        return not scope.document_ids
    return not isinstance(scope, GlobalScope)
