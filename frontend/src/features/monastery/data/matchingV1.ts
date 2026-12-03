import type { Estimate, LabelSource, MatchingSnapshotV1 } from "./matchingTypes";
import type { Interval } from "./types";

// Matching v1: what its pages show, read from monastery_matching_snapshot_v1.json only.

/** The selected configuration (today's scorer, scoring-v2) as the snapshot names it. */
export const SELECTED = "E5b-brand";

export interface CandidateGain {
  name: string; // as the snapshot names it
  validation: Estimate; // combined AI-labelled validation, mutual NDCG@5, vs the selected scorer
  test: Estimate; // the one-time human test, averaged ratings, paired vs the selected scorer
}

/** The four candidates that looked better on AI labels, with their human-test result (M61). */
export function candidateGains(s: MatchingSnapshotV1): CandidateGain[] {
  const lambda = s.questions.MQ7.vs_lr_v4;
  const creator = s.questions.MQ5.variants;
  const validation: Record<string, Estimate | undefined> = {
    "LambdaMART v4": lambda["LambdaMART v4"]?.combined.ndcg_mutual,
    "LambdaMART v4+v5": lambda["LambdaMART v4+v5"]?.combined.ndcg_mutual,
    "Learned creator weights v4": creator.v4?.vs_hand.combined.ndcg_mutual,
    "Learned creator weights v4+v5": creator["v4+v5"]?.vs_hand.combined.ndcg_mutual,
  };
  return Object.entries(validation).flatMap(([name, v]) => {
    const t = s.phase8_test.entries[name]?.minus_e5b_brand?.all.averaged.ndcg_mutual;
    return v && t ? [{ name, validation: v, test: t }] : [];
  });
}

export interface Agreement {
  side: "brand" | "creator";
  humans: { value: number; ci: Interval }; // human vs human, quadratic-weighted kappa
  judge: { value: number; ci: Interval }; // the AI judge vs each human rater, mean kappa
}

const NUM = String.raw`(\d+\.\d+)`;
const BRAND = new RegExp(
  String.raw`Brand: judge mean QWK ${NUM} \[${NUM}, ${NUM}\] vs human-vs-human ${NUM} \[${NUM}, ${NUM}\]`,
);
const CREATOR = new RegExp(
  String.raw`Creator: ${NUM} \[${NUM}, ${NUM}\] vs ${NUM} \[${NUM}, ${NUM}\]`,
);

/** Human-rater agreement from decision M15 (snapshot v1 has it only as that decision's text, not
 * as a field). Empty when the text does not match. */
export function agreement(s: MatchingSnapshotV1): Agreement[] {
  const text = s.decisions.find((d) => d.id === "M15")?.decision ?? "";
  const out: Agreement[] = [];
  for (const [side, re] of [
    ["brand", BRAND],
    ["creator", CREATOR],
  ] as const) {
    const m = re.exec(text);
    if (!m) continue;
    const [j, jl, jh, h, hl, hh] = m.slice(1).map(Number);
    out.push({ side, judge: { value: j, ci: [jl, jh] }, humans: { value: h, ci: [hl, hh] } });
  }
  return out;
}

/** The label sources the report's set-up table and results use (final_report.md §1). */
export const REPORT_SOURCES = new Set([
  "pairs-v4-ai-train",
  "pairs-v5-ai-train",
  "pairs-v4-ai-val",
  "pairs-v5-ai-val",
  "pairs-v1-human",
  "pairs-v2-human-adj",
]);

/** The label sources the results use, in reading order: train, validation, test. */
export function labelSources(s: MatchingSnapshotV1): LabelSource[] {
  const order = { train: 0, validation: 1, test: 2 };
  return s.data.per_source
    .filter((r) => REPORT_SOURCES.has(r.label_source))
    .sort(
      (a, b) => order[a.split] - order[b.split] || a.label_source.localeCompare(b.label_source),
    );
}

/** Sources the snapshot lists that the results do not use (named in a note, not in the table). */
export function otherSources(s: MatchingSnapshotV1): LabelSource[] {
  return s.data.per_source.filter((r) => !REPORT_SOURCES.has(r.label_source));
}

/** The selected scorer on the human test next to random order and the human noise ceiling. */
export function testSummary(s: MatchingSnapshotV1) {
  return {
    selected: s.baselines.test[SELECTED]?.ndcg_mutual,
    random: s.baselines.test_random.ndcg_mutual,
    selectedSingle: s.baselines.single_rater[SELECTED]?.ndcg_mutual,
    ceiling: s.baselines.noise_ceiling.ndcg_mutual,
  };
}
