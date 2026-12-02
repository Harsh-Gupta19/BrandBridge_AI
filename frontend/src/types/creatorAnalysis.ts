// GET /creators/{id}/content-analysis (backend/app/schemas/content_analysis.py).
// Labels are taxonomy ids; display names come from GET /taxonomy.
import type { ContentItem } from "@/services/Creators/types";

/** Who put a category or topic in the summary: the models, or the creator by hand. */
export type LabelSource = "model" | "creator";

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
  /** Model topics with their share of posts (they fill "Topics you actually cover"). */
  top_subject_tags: { id: string; share: number }[];
  /** Language group id -> share of all posts. */
  language_shares: Record<string, number>;
  /** Commercial-intent id -> share of posts with an Output02 result. */
  commercial_shares: Record<string, number>;
  /**
   * Editorial format id -> share of analysed posts that carry it (a post can have several, so the
   * shares need not add up to 1). Absent (null) in a summary stored before this was summarised.
   */
  format_shares?: Record<string, number> | null;
  /** Intent id -> share of the posts with a usable intent ("unclear" left out). Null: not summarised. */
  intent_shares?: Record<string, number> | null;
  intent_posts?: number | null;
  /** Share of posts that are high-confidence sponsored candidates; null without Output02. */
  sponsored_share: number | null;
  human_corrected: number;
  /** Enough completed posts for matching to rely on the summary. */
  sufficient_support: boolean;
  computed_at: string;
  /** Category id -> who put it in the graph (a creator-added one counts 5 %). */
  category_sources?: Record<string, LabelSource>;
  /** The creator's own edits are applied on top of the models' summary. */
  human_edited?: boolean;
}

/**
 * PUT /creators/{id}/content-analysis/edits: the creator's categories added / removed on the
 * graph (taxonomy ids). An added one also goes into "What you create about".
 */
export interface ContentEdits {
  added_categories: string[];
  removed_categories: string[];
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
  edits?: ContentEdits;
  /** The creator's 3 posts with the most views (likes when views aren't shared). */
  top_posts?: ContentItem[];
}

// POST /creators/{id}/content-analysis/run
export interface ContentAnalysisRunRequest {
  creator_id: string;
  status: "queued" | "up_to_date" | "no_posts" | "disabled";
  run: ContentAnalysisRun | null;
}
