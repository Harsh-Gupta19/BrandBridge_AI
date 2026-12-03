import type { Interval } from "./types";

// The parts of the matching snapshots Monastery reads (aggregates only).

export interface Estimate {
  mean: number;
  ci95: Interval;
  n: number;
}

export interface SideEstimates {
  ndcg_mutual: Estimate;
  ndcg_brand?: Estimate;
  ndcg_creator?: Estimate;
}

export interface LabelSource {
  split: "train" | "validation" | "test";
  label_source: string;
  pairs: number;
  campaigns: number;
  mutual_positive_pairs: number;
}

export interface ProductionFinding {
  id: string;
  kind: "defect" | "gap";
  m: string[];
  text: string;
}

export interface MatchingSnapshotV1 {
  name: string;
  generated_at: string;
  data: { per_source: LabelSource[] };
  baselines: {
    test: Record<string, SideEstimates>;
    test_random: SideEstimates;
    single_rater: Record<string, SideEstimates>;
    noise_ceiling: SideEstimates;
  };
  questions: {
    MQ5: { variants: Record<string, { vs_hand: { combined: SideEstimates } }> };
    MQ7: { vs_lr_v4: Record<string, { combined: SideEstimates }> };
  };
  phase8_test: {
    entries: Record<string, { minus_e5b_brand?: { all: { averaged: SideEstimates } } }>;
  };
  production_findings: ProductionFinding[];
  decisions: { id: string; date: string; decision: string }[];
}

// ---- Matching v2 (docs/ml/matching-v2/monastery_matching_snapshot_v2.json) ----

export interface Kappa {
  quadratic_kappa: number;
  kappa_ci95: Interval;
}

export interface TournamentStep {
  step: string;
  diff_mutual: Estimate;
  diff_brand: Estimate;
  diff_creator: Estimate;
  per_source_b_minus_a: Record<"v4" | "v5" | "pool", number>;
  adopted: boolean;
}

export interface TestSlice {
  campaigns: number;
  B0_mutual: Estimate;
  V2a_mutual: Estimate;
  V2a_minus_B0: SideEstimates;
}

export interface MatchingSnapshotV2 {
  name: string;
  generated_at: string;
  selection: {
    selected: { arm: string };
    strongest_rejected: { arm: string; dropped_signals: Record<string, string> };
  };
  questions: {
    RQ1: {
      campaigns: number;
      f1: Record<string, { f1: number; ci95: Interval }>;
      gate_1: { threshold: number; passed: string[]; dropped: string[] };
    };
    RQ2: {
      control_content_effect: Record<"brand" | "creator", { mean_difference_b_minus_a: number }>;
    };
    RQ3_RQ4_tournament: {
      steps: TournamentStep[];
      final: string;
      separation_s8_s9: Record<string, Record<string, { auc: number }>>;
    };
    ablations_on_V2a: Record<string, { diff_mutual: Estimate }>;
    V3_on_V2a: { vs_V2a: { diff_mutual: Estimate; diff_creator: Estimate } };
  };
  gates: {
    gate_1: { threshold: number };
    gate_2: {
      decision: { sides: Record<"brand" | "creator", { kappa: number; threshold: number }> };
      claude_vs_second: Record<"brand" | "creator", Kappa>;
    };
  };
  judge_labels: { summary: Record<string, { labels: number }> };
  phase8_test: {
    model: string;
    pairs: number;
    all_campaigns: { all: TestSlice };
    gold: { all: TestSlice };
    non_gold: { all: TestSlice };
    v1_human_guard: { all: TestSlice };
  };
  decisions: { id: string; date: string; decision: string }[];
}

// ---- Matching v3 (docs/ml/matching-v3/monastery_matching_snapshot_v3.json) ----

export type V3Question = "content_fit" | "brand_overall" | "creator_accept";
export type V3Judge = "A" | "B";
export type V3Condition = "warm" | "cold";

/** One metric of one arm: its value and its gain vs B0 (or vs CF2 for CF2-NP_vs_CF2). */
export interface V3Metric {
  value: Estimate;
  gain?: Estimate;
}
/** Per question, per metric (ndcg10, p5, top3, best_rank). */
export type V3Table = Record<V3Question, Record<string, V3Metric>>;
type ByJudge<T> = Record<V3Judge, T>;
type ByCondition<T> = Record<V3Condition, T>;

export interface V3KappaCell {
  quadratic_kappa: number;
  ci95: Interval;
  exact?: number;
  within_1?: number;
}

export interface V3Rules {
  passed: boolean;
  judges: ByJudge<{
    rule1: boolean;
    rule2: boolean;
    rule3: boolean;
    rule5: boolean;
    significant_source_drops?: string[];
    drops?: string[];
  }>;
}

export interface HyNpEstimates {
  b0: Estimate;
  hy: Estimate;
  hynp: Estimate;
  hynp_vs_b0: Estimate;
  hynp_vs_hy: Estimate;
  hy_vs_b0: Estimate;
}

export interface MatchingSnapshotV3 {
  name: string;
  generated_at: string;
  selection: {
    selected: { arm: string; judge_a_content_fit_gain: Record<string, number> };
    replicated_on_test: boolean;
    judge_b_rules_1_2_on_test: boolean;
    rule3_on_test: Record<string, ByJudge<boolean>>;
    deployment_candidate: { arm: string; objectives_first: string[] };
  };
  questions: {
    RQ1_CF1_vs_B0: { validation: ByJudge<ByCondition<V3Table>> };
    RQ2_CF1_minus_CF1FI: ByJudge<ByCondition<Record<V3Question, Estimate>>>;
    RQ3_CF2_minus_CF1: ByJudge<ByCondition<Partial<Record<V3Question, Estimate>>>>;
    RQ4_cold_vs_normal: ByJudge<
      Record<
        V3Question,
        { normal_gain: Estimate; cold_gain: Estimate; cold_minus_normal: Estimate }
      >
    >;
    RQ8_kappa: Record<"check_set" | "validation" | "test", Record<V3Question, V3KappaCell>>;
    commercial_CF1_minus_CF1NC: ByJudge<ByCondition<Record<V3Question, Estimate>>>;
    gold_check: {
      campaigns: number;
      top10_overlap: { full_list_shared: number };
      ndcg10_gold_minus_derived: ByJudge<Record<V3Question, Estimate>>;
    };
    dimensions_validation: {
      drop_one: Record<string, { ndcg10_vs_cf2: ByJudge<Record<V3Question, Estimate>> }>;
      variance_share_cf2: Record<string, number>;
    };
  };
  gates: {
    gate_1: { sampled_pass: number; all_529_fail: number };
    gate_2: { sub: number; best_post: number; passed: boolean };
    gate_3: { kappa: number; passed: boolean };
    budget_blindness: { mean_abs_change: number; threshold: number; passed: boolean };
  };
  judge_labels: {
    pairs: Record<"check_set" | "validation" | "test", number>;
    campaigns: Record<"validation" | "test", number>;
    sources: Record<"validation" | "test", Record<"gold" | "non_gold", number>>;
    objectives: Record<"validation" | "test", Record<string, number>>;
  };
  coverage_p2: { ca: { median: number } };
  validation: {
    main: ByJudge<Record<string, ByCondition<V3Table>>>;
    rules: Record<string, V3Rules>;
  };
  phase7_test: {
    model_b: string;
    pairs: number;
    results: Record<string, ByJudge<ByCondition<Record<string, V3Table>>>>;
    rules: Record<string, V3Rules>;
    cf2_np: Record<string, number>;
    cf2_validation_vs_test_ndcg10_gain: ByJudge<
      ByCondition<Record<V3Question, { validation: Estimate; test: Estimate }>>
    >;
  };
  hy_np_validation?: {
    campaigns: number;
    no_posts: { pairs_replaced: number; campaigns_with_replacements: number };
    top10_no_post_slots: Record<string, number>;
    ndcg10: ByJudge<ByCondition<Record<string, Record<V3Question, HyNpEstimates>>>>;
    rules_descriptive: V3Rules & { rule4: boolean; rule5: boolean };
  };
  arm_weights?: {
    ca_components: Record<string, number>;
    cf1_brand: Record<string, number>;
    cf2_brand: Record<string, number>;
    cf_creator: Record<string, number>;
    hy: { b0_brand_share: number; ca_share: number };
    creator_gate: number;
    neutral_ca: number;
  };
  decisions: { id: string; date: string; decision: string }[];
}
