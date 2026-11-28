// Shapes of monastery_snapshot_v7.json (and v9's additions) used by the viewer (aggregates only; see
// backend/app/ml/training/content_understanding/experiments/phase10/snapshot.py).

export type Interval = [number, number];

export interface ValueCi {
  value: number;
  ci95?: Interval;
}

export interface PairedDiff {
  diff: number;
  ci95: Interval;
  significant: boolean;
}

export type Platform = "pooled" | "instagram" | "youtube";

export interface LeaderboardRow {
  system: string;
  family?: string;
  chosen?: boolean;
  trials?: number;
  ece?: number | null;
  pooled: ValueCi;
  instagram?: ValueCi;
  youtube?: ValueCi;
  real_instagram?: ValueCi & { posts?: number; creators?: number };
}

export interface Leaderboard {
  metric?: string;
  primary?: string;
  posts?: number;
  systems: LeaderboardRow[];
}

export interface SplitCounts {
  posts: number;
  creators: number;
  by_platform_provenance: Record<string, number>;
  label_source: Record<string, number>;
}

export interface SliceRow {
  posts: number;
  creators?: number;
  A?: number;
  C1?: number;
  C1_minus_A?: number;
  C1_minus_A_ci95?: Interval;
  significant?: boolean;
  skipped?: string;
}

export type SliceTable = { all: SliceRow } & Record<string, SliceRow | Record<string, SliceRow>>;

export interface ProfileMethod {
  creators: number;
  top1: ValueCi;
  top2: ValueCi;
  jaccard: ValueCi;
  share_mae: ValueCi;
  category_fit: { kappa: number; agreement: number };
  sponsored_heavy: { kappa: number; agreement: number };
}

export interface Example {
  ref: string;
  platform: string;
  provenance: string;
  text: string;
  gold: Record<string, string>;
  predicted: Record<string, { system: string; label: string }>;
}

export interface Decision {
  id: string;
  date: string;
  phase: string;
  decision: string;
  why: string;
}

export interface Deviation {
  date: string;
  change: string;
  reason: string;
  effect: string;
}

export interface SnapshotV7 {
  name: string;
  schema?: string;
  phase: number;
  generated_at: string;
  split?: string;
  notes: string[];
  history?: { versions: number[]; missing: number[]; note: string };
  meta?: { record_sha256: string };
  data?: {
    database: {
      posts: number;
      profile_creators: number;
      profile_creators_by_split: Record<string, number>;
      by_platform_provenance:
        { platform: string; provenance: string; posts: number; creators: number }[] | null;
    };
    dataset_v1: {
      posts: number;
      creators: number;
      splits: Record<string, SplitCounts>;
      test_label_batch_26nov: {
        posts: number;
        by_platform: Record<string, number>;
        label_source: Record<string, number>;
      };
      mask_reasons: Record<string, Record<string, number>>;
      label_counts: Record<string, Record<string, Record<string, number>>>;
      prose: Record<string, number>;
    };
  };
  leaderboards?: {
    phase3_validation: Record<string, Leaderboard>;
    final_validation: Record<string, Leaderboard>;
    test: Record<string, Leaderboard>;
  };
  phase7?: Record<
    string,
    {
      methods: Record<string, ProfileMethod>;
      methods_public_majority: Record<string, ProfileMethod>;
      stability: Record<string, Record<string, { top1: number }>>;
    }
  >;
  phase9?: {
    record_sha256: string;
    selection: Record<string, Record<string, { family: string; system: string; primary: number }>>;
    test: {
      coverage: { test_posts: number; test_creators: number; real_instagram_posts: number };
      dimensions: Record<
        string,
        {
          chosen: string;
          posts: number;
          c1_seeds?: { per_seed: Record<string, number>; mean: number; sd: number };
        }
      >;
      abstain: Record<
        string,
        { tau: number; coverage: number; error_all: number; error_covered: number }
      >;
      gate_unclear: {
        gold_unclear: number;
        fired: number;
        true_positives: number;
        precision: number;
        recall: number;
      };
      creator_profiles: ProfileMethod;
      chosen_minus_production: Record<string, Record<Platform, PairedDiff>>;
    };
    diagnostics: Record<string, Record<string, SliceTable>>;
    category_unclear_abstain: { posts: number; abstain: number; abstain_rate: number } | null;
  };
  decisions?: Decision[];
  deviations?: Deviation[];
  examples?: Example[];
}

// ---- v9 (Phase B data, D185) ----

export interface SplitSupport {
  posts: number;
  creators: number;
}

export interface TaxonomyLabel {
  id: string;
  name: string;
  dimension: string;
  parent: string | null;
  parent_name: string | null;
  definition: string;
  cues: string[];
  cue_source: string;
  definition_status: string;
  head_class: boolean;
  train: SplitSupport | null;
  validation: SplitSupport | null;
  test: SplitSupport | null;
  trainable: boolean;
  measurable: boolean;
  low_support: boolean;
  f1_validation: number | null;
  f1_test: number | null;
  note?: string;
}

export interface TaxonomySection {
  pin: { file: string; sha256: string };
  notes: string[];
  dimensions: Record<
    string,
    {
      labels: TaxonomyLabel[];
      chosen_system: string | null;
      primary_metric: string;
      validation_primary: number | null;
    }
  >;
}

export type MapGroup = "input" | "reference" | "model" | "dimension" | "decision" | "output";

/** "How it works" for one map node (from the detailed report; numbers as in final_report.md). */
export interface Explain {
  summary: string[];
  steps: string[];
  more: string[];
}

export interface MapNode {
  id: string;
  label: string;
  group: MapGroup;
  text: string;
  links: string[];
  chosen?: string;
  explain?: Explain;
}

export interface MapSection {
  nodes: MapNode[];
  edges: { from: string; to: string }[];
  notes: string[];
}

export interface SnapshotV9 extends SnapshotV7 {
  phase2?: {
    hand_check: { posts: number; ok: number };
    truncation: {
      platform: string;
      split: string;
      posts: number;
      body_tokens_median_p90: string;
      truncated_256: string;
    }[];
  };
  phase4?: Record<
    string,
    { trials: number; dimensions: Record<string, { c: ValueCi; a: ValueCi }> }
  >;
  phase5?: { summary_v3: { commercial_modes: Record<string, Record<string, number>> } };
  taxonomy?: TaxonomySection;
  map?: MapSection;
}

// ---- v10: "Follow one caption" (D192) ----

export type Top3 = [string, number][];

export interface VsThreshold {
  label: string;
  score: number;
  threshold: number;
  kept: boolean;
}

export interface FinalLabel {
  label?: string;
  labels?: string[];
  confidence?: number;
  abstain?: boolean;
  decided_by: string;
  component: string;
  scores?: Record<string, number>;
  note?: string;
}

export interface SingleDecision {
  rule_fired?: string | null;
  rule_label?: string | null;
  temperature: number;
  raw_confidence: number;
  after_rules_confidence: number;
  calibrated_confidence: number;
  tau: number;
  abstain: boolean;
}

/** One step of the walk: the node it belongs to and that node's output for this caption. */
export type TraceStep = { node: string } & Record<string, unknown>;

export interface ExampleTrace {
  platform: string;
  notes: string[];
  path: string[];
  steps: TraceStep[];
  final: Record<string, FinalLabel>;
}

export interface SnapshotV10 extends SnapshotV9 {
  example_trace?: ExampleTrace;
}

/** Any snapshot version: older ones carry fewer sections. */
export type Snapshot = Partial<SnapshotV10> & { name: string; phase: number; generated_at: string };
