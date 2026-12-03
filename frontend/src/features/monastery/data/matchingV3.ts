import type {
  Estimate,
  HyNpEstimates,
  MatchingSnapshotV3,
  V3Condition,
  V3Judge,
  V3Question,
} from "./matchingTypes";

// Matching v3: what its pages show, read from monastery_matching_snapshot_v3.json only.

export const QUESTIONS: V3Question[] = ["content_fit", "brand_overall", "creator_accept"];
export const JUDGES: V3Judge[] = ["A", "B"];

/** The arms that faced the selection rule, in the report's order. */
export const MAIN_ARMS = ["CF1", "CF2", "HY"] as const;

/** The terms of CF2's brand side in the report's drop-one table order (final_report.md §12). */
export const DROP_ONE = [
  "sub",
  "best_post",
  "format",
  "intent",
  "commercial",
  "tags",
  "category_fit",
  "RQ",
] as const;

/** Judge A vs Judge B agreement per question on the check set, validation and test (RQ8). */
export function kappas(s: MatchingSnapshotV3) {
  const k = s.questions.RQ8_kappa;
  return QUESTIONS.map((q) => ({
    question: q,
    sets: (["check_set", "validation", "test"] as const).flatMap((set) =>
      k[set]?.[q] ? [{ set, value: k[set][q].quadratic_kappa, ci: k[set][q].ci95 }] : [],
    ),
  }));
}

/** NDCG@10 gain vs B0 of one arm on validation (all campaigns). */
export function validationGain(
  s: MatchingSnapshotV3,
  arm: string,
  judge: V3Judge,
  q: V3Question,
  condition: V3Condition = "warm",
): Estimate | undefined {
  return s.validation.main[judge]?.[arm]?.[condition]?.[q]?.ndcg10?.gain;
}

/** NDCG@10 gain of one arm on the one-time test, for a campaign group ("all", "objective:SALES" …). */
export function testGain(
  s: MatchingSnapshotV3,
  arm: string,
  judge: V3Judge,
  q: V3Question,
  part = "all",
  condition: V3Condition = "warm",
): Estimate | undefined {
  return s.phase7_test.results[arm]?.[judge]?.[condition]?.[part]?.[q]?.ndcg10?.gain;
}

/** CF2's gain vs B0, validation → test, per question and judge (normal condition). */
export function cf2Replication(s: MatchingSnapshotV3, condition: V3Condition = "warm") {
  const side = s.phase7_test.cf2_validation_vs_test_ndcg10_gain;
  return QUESTIONS.flatMap((q) =>
    JUDGES.flatMap((j) => {
      const x = side[j]?.[condition]?.[q];
      return x ? [{ question: q, judge: j, validation: x.validation, test: x.test }] : [];
    }),
  );
}

/** Drop-one terms of CF2 on validation: NDCG@10 change vs CF2 per judge for one question. */
export function dropOne(s: MatchingSnapshotV3, q: V3Question) {
  const d = s.questions.dimensions_validation.drop_one;
  return DROP_ONE.flatMap((term) => {
    const x = d[`-${term}`]?.ndcg10_vs_cf2;
    return x ? [{ term, A: x.A[q], B: x.B[q] }] : [];
  });
}

/** HY + no-posts on validation (R11, descriptive): estimates for one judge, condition and group. */
export function hyNp(
  s: MatchingSnapshotV3,
  judge: V3Judge,
  q: V3Question,
  group = "all",
  condition: V3Condition = "warm",
): HyNpEstimates | undefined {
  return s.hy_np_validation?.ndcg10[judge]?.[condition]?.[group]?.[q];
}
