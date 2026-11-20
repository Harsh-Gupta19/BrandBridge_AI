export interface LabelMix {
  denominator: number;
  labels: { id: string; count: number; percentage: number | null }[];
}

export interface CreatorAnalysisSnapshot {
  creator_id: string;
  status: "disabled" | "pending" | "ready" | "stale";
  computed_at: string | null;
  stale: boolean | null;
  summary: {
    outputs: Record<
      string,
      {
        total_posts: number;
        completed_posts: number;
        status_counts: Record<string, number>;
        category?: LabelMix;
        subcategory?: LabelMix;
        subject_tags?: LabelMix;
        editorial_format?: LabelMix;
        intent?: LabelMix;
        script?: LabelMix;
        iso_languages?: LabelMix;
        confidence_bands?: Record<string, number>;
        high_band_sponsored?: { count: number; denominator: number; percentage: number | null };
        language_group?: LabelMix;
        commercial_intent?: LabelMix;
      }
    >;
  } | null;
}
