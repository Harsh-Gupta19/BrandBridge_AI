import { VIEWS, viewFromHash, type View } from "./views";

// Monastery's places, one level at a time (docs/monastery/MONASTERY_DESIGN.md §3):
//   #/                                   home: datasets and experiments
//   #/datasets/<id>                      a dataset
//   #/experiments/content/<section>      the content-understanding experiment (map = landing)
//   #/experiments/<matching-v1|v2|v3>    a matching experiment, five steps
//   #/experiments/final                  the Final choice; #/experiments/final/try: Try a campaign (dev only)
// Old flat links (#map, #taxonomy, #examples …) open the same section of the content experiment.

export const EXPERIMENTS = [
  "content",
  "matching-v1",
  "matching-v2",
  "matching-v3",
  "final",
] as const;
export type ExperimentId = (typeof EXPERIMENTS)[number];

export const DATASETS = ["content-v1", "matching"] as const;
export type DatasetId = (typeof DATASETS)[number];

/** The five steps of a matching experiment page, one at a time (design §3). */
export const MATCHING_STEPS = ["question", "design", "results", "examples", "lessons"] as const;
export type MatchingStep = (typeof MATCHING_STEPS)[number];

export type Route =
  | { kind: "home" }
  | { kind: "dataset"; id: DatasetId }
  | { kind: "experiment"; id: Exclude<ExperimentId, "content">; step: MatchingStep }
  | { kind: "content"; section: View }
  | { kind: "try" }; // Try a campaign (dev only), under the Final choice

export type SectionGroup = "explore" | "results" | "record";

/** The content experiment's sections, grouped for its section bar; dev-only ones are dropped. */
export function contentGroups(): { key: SectionGroup; views: View[] }[] {
  const groups: { key: SectionGroup; views: View[] }[] = [
    { key: "explore", views: ["map", "taxonomy", "samples", "walkthrough", "try"] },
    {
      key: "results",
      views: [
        "data",
        "preprocessing",
        "leaderboards",
        "test",
        "calibration",
        "ablations",
        "extensibility",
        "profiles",
        "cost",
      ],
    },
    { key: "record", views: ["decisions"] },
  ];
  return groups.map((g) => ({ ...g, views: g.views.filter((v) => VIEWS.includes(v)) }));
}

export function parseRoute(hash: string): Route {
  const h = hash.replace(/^#/, "");
  if (!h.startsWith("/")) {
    // An old flat link, or nothing: an empty hash is home, a known view is its content section.
    if (!h) return { kind: "home" };
    return { kind: "content", section: viewFromHash(`#${h}`) };
  }
  const parts = h.split("/").filter(Boolean);
  if (parts[0] === "datasets" && (DATASETS as readonly string[]).includes(parts[1])) {
    return { kind: "dataset", id: parts[1] as DatasetId };
  }
  if (parts[0] === "experiments" && parts[1] === "final" && parts[2] === "try") {
    return { kind: "try" };
  }
  if (parts[0] === "experiments" && parts[1] === "content") {
    return { kind: "content", section: viewFromHash(`#${parts[2] ?? "map"}`) };
  }
  if (parts[0] === "experiments" && (EXPERIMENTS as readonly string[]).includes(parts[1])) {
    const step = (MATCHING_STEPS as readonly string[]).includes(parts[2])
      ? (parts[2] as MatchingStep)
      : "question";
    return { kind: "experiment", id: parts[1] as Exclude<ExperimentId, "content">, step };
  }
  return { kind: "home" };
}

export function routeHash(route: Route): string {
  switch (route.kind) {
    case "home":
      return "#/";
    case "dataset":
      return `#/datasets/${route.id}`;
    case "experiment":
      return route.step === "question"
        ? `#/experiments/${route.id}`
        : `#/experiments/${route.id}/${route.step}`;
    case "content":
      return `#/experiments/content/${route.section}`;
    case "try":
      return "#/experiments/final/try";
  }
}
