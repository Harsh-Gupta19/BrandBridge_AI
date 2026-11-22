// GET /creators/{id}/content-analysis (backend/app/schemas/content_analysis.py).
// Labels are taxonomy ids; display names come from GET /taxonomy.

export type ContentModelStatus = "candidate" | "active" | "retired";
export type ContentOutputType = "OUTPUT01" | "COMMERCIAL_INTENT" | "LANGUAGE";
export type StaleReason = "new_posts" | "waiting_for_reprocessing" | "correction_not_applied";

export interface ContentSummary {
  posts: { total: number; completed: number; gated: number; failed: number; pending: number };
  /** Output01 category id -> share of completed posts (0..1). */
  category_shares: Record<string, number>;
  /** Categories strong enough to count as content areas (content_policy.py). */
  content_areas: string[];
  subcategory_shares: Record<string, number>;
  top_subject_tags: { id: string; share: number }[];
  /** Language group id -> share of all posts. */
  language_shares: Record<string, number>;
  /** Commercial-intent id -> share of posts with an Output02 result. */
  commercial_shares: Record<string, number>;
  /** Share of posts that are high-confidence sponsored candidates; null without Output02. */
  sponsored_share: number | null;
  human_corrected: number;
  /** Enough completed posts for matching to rely on the summary. */
  sufficient_support: boolean;
  computed_at: string;
}

export interface ContentModel {
  output_type: ContentOutputType;
  model_version_id: string;
  model_version: string;
  status: ContentModelStatus;
}

/** The latest request to the worker; `completed_at` is null while it waits or runs. */
export interface ContentAnalysisRun {
  requested_at: string;
  completed_at: string | null;
  outcome: "completed" | "failed" | "no_models" | "no_posts" | null;
}

export interface CreatorContentAnalysis {
  creator_id: string;
  status: "pending" | "ready" | "stale" | "disabled";
  is_stale: boolean;
  stale_reasons: StaleReason[];
  usable_for_matching: boolean;
  models: ContentModel[];
  summary: ContentSummary | null;
  run: ContentAnalysisRun | null;
}

// POST /creators/{id}/content-analysis/run
export interface ContentAnalysisRunRequest {
  creator_id: string;
  status: "queued" | "up_to_date" | "no_posts" | "disabled";
  run: ContentAnalysisRun | null;
}
