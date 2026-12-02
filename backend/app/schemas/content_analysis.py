"""GET /creators/{id}/content-analysis: the creator's model summary (no ORM imports).

POST /creators/{id}/content-analysis/run: ask the worker to analyse the creator's posts.
PUT  /creators/{id}/content-analysis/edits: the creator's own added / removed categories on the
graph, applied on top of the model summary (app/ml/content/human_edits.py).
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.creator import ContentItemOut

AnalysisStatus = Literal["pending", "ready", "stale", "disabled"]
ModelStatus = Literal["candidate", "active", "retired"]
OutputType = Literal["OUTPUT01", "COMMERCIAL_INTENT", "LANGUAGE"]
StaleReason = Literal["new_posts", "waiting_for_reprocessing", "correction_not_applied"]
# How the worker finished a request: the models ran, a model failed, no model is registered for
# the staged runtimes, or the creator has no posts.
RunOutcome = Literal["completed", "failed", "no_models", "no_posts"]
# Answer to a run request: queued (now or earlier), nothing to do, or the feature is off.
RunRequestStatus = Literal["queued", "up_to_date", "no_posts", "disabled"]
# Who put a category or topic in the summary: the models, or the creator by hand.
LabelSource = Literal["model", "creator"]


class SummaryPosts(BaseModel):
    model_config = ConfigDict(extra="ignore")
    total: int
    completed: int
    gated: int
    failed: int
    pending: int


class SubjectTagShare(BaseModel):
    id: str
    share: float


class ContentSummaryOut(BaseModel):
    """creator_profiles.content_analysis["output01"]; labels are taxonomy ids."""

    model_config = ConfigDict(extra="ignore")
    posts: SummaryPosts
    category_shares: dict[str, float]
    content_areas: list[str]
    subcategory_shares: dict[str, float] = {}
    top_subject_tags: list[SubjectTagShare] = []
    # Absent (None) in a summary stored before these were summarised; {} when computed but empty.
    format_shares: dict[str, float] | None = None
    intent_shares: dict[str, float] | None = None
    intent_posts: int | None = None
    language_shares: dict[str, float]
    commercial_shares: dict[str, float]
    sponsored_share: float | None
    human_corrected: int = 0
    sufficient_support: bool
    computed_at: str
    category_sources: dict[str, LabelSource] = {}
    human_edited: bool = False


class ContentModelOut(BaseModel):
    output_type: OutputType
    model_version_id: UUID
    model_version: str
    status: ModelStatus


class ContentAnalysisRunOut(BaseModel):
    """creator_profiles.content_analysis["run_request"]: the latest request to the worker.
    completed_at is empty while the request waits for (or is being processed by) the worker."""

    model_config = ConfigDict(extra="ignore")
    requested_at: datetime
    completed_at: datetime | None = None
    outcome: RunOutcome | None = None


TaxonomyIds = Field(default_factory=list, max_length=30)


class ContentEditsIn(BaseModel):
    """The creator's whole set of graph edits (each save replaces the previous one); taxonomy
    category ids."""

    model_config = ConfigDict(extra="forbid")
    added_categories: list[str] = TaxonomyIds
    removed_categories: list[str] = TaxonomyIds


class ContentEditsOut(BaseModel):
    added_categories: list[str] = []
    removed_categories: list[str] = []


class CreatorContentAnalysisOut(BaseModel):
    creator_id: UUID
    status: AnalysisStatus
    is_stale: bool = False
    stale_reasons: list[StaleReason] = []
    usable_for_matching: bool = False
    models: list[ContentModelOut] = []
    summary: ContentSummaryOut | None = None
    run: ContentAnalysisRunOut | None = None
    edits: ContentEditsOut = ContentEditsOut()
    # The creator's three posts with the most views (likes when the platform shares no views).
    top_posts: list[ContentItemOut] = []


class ContentAnalysisRunRequestOut(BaseModel):
    creator_id: UUID
    status: RunRequestStatus
    run: ContentAnalysisRunOut | None = None
