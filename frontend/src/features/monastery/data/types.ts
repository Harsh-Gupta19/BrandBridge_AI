// Shapes of monastery_snapshot_v7.json used by the viewer (aggregates only; see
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

/** Any snapshot version: older ones carry fewer sections. */
export type Snapshot = Partial<SnapshotV7> & { name: string; phase: number; generated_at: string };
