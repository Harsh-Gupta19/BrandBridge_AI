import { toTaxonomyIds } from "@/features/taxonomy/categories";
import { type ContentAnalysis, ContentAnalysisStatus } from "@/services/Creators/types";
import type { CreatorContentAnalysis } from "@/types/creatorAnalysis";

import { MAX_CATEGORIES, MAX_TOPICS } from "./catalog";

/** What B04's "Use these" adds: category ids and topic words. */
export interface ContentSuggestion {
  source: "models" | "legacy";
  categories: string[];
  topics: string[];
}

/**
 * The B04 suggestion (v9): from the Output01 summary when it is ready — content areas as
 * categories (at most 4) and the top subject tags as topics — else from the older post analysis
 * (`suggested_categories` / `suggested_topics`). `null` when neither has anything to offer.
 */
export function contentSuggestion(
  models: CreatorContentAnalysis | null | undefined,
  legacy: ContentAnalysis,
  subjectTagNames: Record<string, string> = {},
): ContentSuggestion | null {
  const summary = models?.status === "ready" ? models.summary : null;
  if (summary && (summary.content_areas.length || summary.top_subject_tags.length)) {
    return {
      source: "models",
      categories: summary.content_areas.slice(0, MAX_CATEGORIES),
      topics: summary.top_subject_tags
        .slice(0, MAX_TOPICS)
        .map(({ id }) => (subjectTagNames[id] ?? id.replace(/_/g, " ")).toLowerCase()),
    };
  }
  if (legacy.status === ContentAnalysisStatus.Ready && legacy.suggested_topics.length) {
    return {
      source: "legacy",
      categories: toTaxonomyIds(legacy.suggested_categories).ids.slice(0, MAX_CATEGORIES),
      topics: legacy.suggested_topics,
    };
  }
  return null;
}
