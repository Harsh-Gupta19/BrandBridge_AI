import type { MatchingSnapshotV2, TestSlice, TournamentStep } from "./matchingTypes";
import type { Interval } from "./types";

// Matching v2: what its pages show, read from monastery_matching_snapshot_v2.json only.

/** The six campaign dimensions in the report's order (RQ1). */
export const DIMENSIONS = [
  "subcategories",
  "subject_tags",
  "editorial_formats",
  "intent",
  "commercial_intent",
  "language_groups",
] as const;
export type Dimension = (typeof DIMENSIONS)[number];

export interface DimensionF1 {
  dim: Dimension;
  f1: number;
  ci: Interval;
  kept: boolean;
}

/** RQ1: derived-vs-gold F1 per dimension, and whether Gate 1 kept it. */
export function dimensionF1(s: MatchingSnapshotV2): DimensionF1[] {
  const { f1, gate_1 } = s.questions.RQ1;
  return DIMENSIONS.flatMap((dim) =>
    f1[dim] ? [{ dim, f1: f1[dim].f1, ci: f1[dim].ci95, kept: gate_1.passed.includes(dim) }] : [],
  );
}

/** The tournament's steps in order ("V2a vs B0" → arm "V2a"). */
export function tournament(s: MatchingSnapshotV2): (TournamentStep & { arm: string })[] {
  return s.questions.RQ3_RQ4_tournament.steps.map((t) => ({ ...t, arm: t.step.split(" ")[0] }));
}

export function step(s: MatchingSnapshotV2, arm: string) {
  return tournament(s).find((t) => t.arm === arm);
}

/** The one-time test: V2a minus today's scorer per slice. */
export function testSlices(s: MatchingSnapshotV2): { key: string; slice: TestSlice }[] {
  const p = s.phase8_test;
  return [
    { key: "all", slice: p.all_campaigns.all },
    { key: "gold", slice: p.gold.all },
    { key: "nonGold", slice: p.non_gold.all },
    { key: "human", slice: p.v1_human_guard.all },
  ];
}

/** Labels on combined validation (all sources). */
export function validationLabels(s: MatchingSnapshotV2): number | undefined {
  return s.judge_labels.summary.validation?.labels;
}

export interface BudgetResult {
  all: { mean: number; ci: Interval };
  creatorAll: number;
  present: { mean: number; ci: Interval };
  creatorPresent: number;
  v1: { mean: number; ci: Interval };
}

const N = String.raw`([+-]?\d+\.\d+)`;
const CI = String.raw`\[${N}, ${N}\]`;
const BUDGET = new RegExp(
  String.raw`All [\d,]+ validation labels:\*\* mutual NDCG@5 [\d.]+ -> [\d.]+, Delta ${N} ${CI}; brand [^;]+; creator ${N} ${CI}.*?` +
    String.raw`Pairs where budget_fit is present \(\d+\):\*\* [\d.]+ -> [\d.]+, Delta ${N} ${CI}; brand [^;]+; creator ${N} ${CI}.*?` +
    String.raw`budget_fit ablation ${N} ${CI}`,
);

/** "B0 minus budget_fit" (decision N22). Snapshot v2 has it only as that decision's text, not as
 * a field; null when the text does not match. */
export function budgetResult(s: MatchingSnapshotV2): BudgetResult | null {
  const text = s.decisions.find((d) => d.id === "N22")?.decision ?? "";
  const m = BUDGET.exec(text);
  if (!m) return null;
  const v = m.slice(1).map(Number);
  return {
    all: { mean: v[0], ci: [v[1], v[2]] },
    creatorAll: v[3],
    present: { mean: v[6], ci: [v[7], v[8]] },
    creatorPresent: v[9],
    v1: { mean: v[12], ci: [v[13], v[14]] },
  };
}
