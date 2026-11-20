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
        language_group?: LabelMix;
        commercial_intent?: LabelMix;
      }
    >;
  } | null;
}
