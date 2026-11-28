import { interpolate, type TransValues } from "@/i18n/translate";

// Monastery's own strings. The isolation rule (D179) keeps the viewer out of the app's shared
// files, so its copy lives here instead of src/i18n/en.ts; same `$name` interpolation as `trans`.
const strings = {
  app: {
    title: "Monastery",
    subtitle: "Content-understanding experiment — read-only results",
    snapshot: "Snapshot",
    snapshotOption: "v$version",
    generated: "Generated $date · phase $phase",
    missing: "Not written: $versions",
    loading: "Loading snapshot…",
    loadFailed: "This snapshot could not be loaded.",
    needsV7: "This view reads snapshot v7. The selected snapshot (v$version) does not contain it.",
    privacy: "Aggregates only. Examples are synthetic; handles appear as @user.",
  },
  views: {
    data: "Data",
    leaderboards: "Leaderboards",
    test: "Test results",
    profiles: "Creator profiles",
    decisions: "Decisions",
    examples: "Examples",
  },
  platform: {
    pooled: "Combined",
    instagram: "Instagram",
    youtube: "YouTube",
  },
  common: {
    posts: "Posts",
    creators: "Creators",
    dimension: "Dimension",
    system: "System",
    value: "Value",
    chosen: "chosen",
    reference: "reference",
    significant: "† 95% interval excludes 0",
    noCi: "No interval for single platforms at this stage.",
  },
  data: {
    database: "Database",
    databasePosts: "$posts posts; $creators creator profiles split by creator",
    databasePending: "Totals by platform and provenance are pending until the database is up.",
    dataset: "dataset_v1 (frozen)",
    datasetSummary: "$posts annotated posts from $creators creators",
    split: "Split",
    youtube: "YouTube",
    igPublic: "Instagram public",
    igSynthetic: "Instagram synthetic",
    aiLabels: "AI-finalised labels",
    importedLabels: "Imported labels",
    batch: "Test label batch of 26 Nov",
    batchSummary: "$posts posts — YouTube $youtube, Instagram $instagram — all AI-finalised",
    masks: "Posts not used per dimension",
    masksHint:
      "A masked field is left out for that dimension only. Tags and formats are trained positives-only.",
    reasons: "Reasons",
    labels: "Label counts",
    label: "Label",
    prose: "Prose groups",
    proseSummary:
      "$groups groups ($repeated repeated); $val validation and $test test posts share prose with train",
  },
  leaderboards: {
    stage: "Stage",
    phase3: "Phase 3 baselines (validation)",
    final: "Final validation (refit)",
    test: "Test (one-time run)",
    metric: "Metric: $metric",
  },
  test: {
    headline: "Chosen systems on test vs production today",
    headlineHint: "Production today may have seen some test posts in training (possible overlap).",
    validation: "Validation",
    test: "Test [95% CI]",
    realInstagram: "Real Instagram",
    production: "Production today",
    delta: "Chosen − production",
    diagnostics: "A vs C1 by slice (diagnostics only, no re-selection)",
    slice: "Slice",
    abstain: "Abstain (τ from validation, target coverage 0.90)",
    coverage: "Coverage",
    errorAll: "Error, all",
    errorKept: "Error, kept",
    unclear:
      "Category unclear: A abstains on $abstain of $posts test posts ($rate); the rule gate caught $caught.",
    seeds: "C1 seeds (seed 13 deployed)",
    seedMean: "Mean ± SD",
  },
  profiles: {
    scope: "Creators",
    publicMajority: "Public-majority (headline)",
    all: "All validation creators",
    top1: "Top-1 [95% CI]",
    top2: "Top-2",
    jaccard: "Jaccard",
    shareMae: "Share MAE",
    categoryFit: "Category-fit κ",
    sponsored: "Sponsored-heavy κ",
    stability: "Stability: top-1 agreement with the full profile (C, M1)",
    postsUsed: "$n posts",
    random: "Random posts",
    recent: "Most recent posts",
    testCreators:
      "Test creators: top-1 $top1, top-2 $top2, category-fit κ $kappa ($creators creators)",
  },
  decisions: {
    search: "Search decisions",
    id: "Id / date",
    phaseColumn: "Phase",
    date: "Date",
    allPhases: "All phases",
    phase: "Phase $phase",
    count: "$shown of $total decisions",
    why: "Why",
    deviations: "Deviations from the protocol",
    change: "Change",
    reason: "Reason",
  },
  examples: {
    gold: "Label",
    predicted: "Predicted",
    match: "matches",
    mismatch: "differs",
    hint: "Synthetic validation posts only (D105).",
  },
} as const;

type Leaves<T, P extends string = ""> = {
  [K in keyof T & string]: T[K] extends string ? `${P}${K}` : Leaves<T[K], `${P}${K}.`>;
}[keyof T & string];

export type MonasteryKey = Leaves<typeof strings>;

export function mt(key: MonasteryKey, values?: TransValues): string {
  let node: unknown = strings;
  for (const part of key.split(".")) node = (node as Record<string, unknown>)[part];
  return interpolate(node as string, values);
}
