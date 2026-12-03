import type { MonasteryKey } from "../strings";
import type { DatasetId, ExperimentId, Route } from "./routes";

export type Tone = "success" | "muted" | "warning";

export interface ExperimentCard {
  id: ExperimentId;
  title: MonasteryKey;
  question: MonasteryKey;
  verdict: MonasteryKey;
  status: MonasteryKey;
  tone: Tone;
  route: Route;
  /** Which phase builds the page; null when it is already there. */
  comingIn: 2 | 3 | null;
}

/** The experiments in story order (MONASTERY_DESIGN.md §3). */
export const EXPERIMENT_CARDS: readonly ExperimentCard[] = [
  {
    id: "content",
    title: "experiments.contentTitle",
    question: "experiments.contentQuestion",
    verdict: "experiments.contentVerdict",
    status: "status.selected",
    tone: "success",
    route: { kind: "content", section: "map" },
    comingIn: null,
  },
  {
    id: "matching-v1",
    title: "experiments.v1Title",
    question: "experiments.v1Question",
    verdict: "experiments.v1Verdict",
    status: "status.baselineKept",
    tone: "muted",
    route: { kind: "experiment", id: "matching-v1", step: "question" },
    comingIn: null,
  },
  {
    id: "matching-v2",
    title: "experiments.v2Title",
    question: "experiments.v2Question",
    verdict: "experiments.v2Verdict",
    status: "status.baselineKept",
    tone: "muted",
    route: { kind: "experiment", id: "matching-v2", step: "question" },
    comingIn: null,
  },
  {
    id: "matching-v3",
    title: "experiments.v3Title",
    question: "experiments.v3Question",
    verdict: "experiments.v3Verdict",
    status: "status.replicated",
    tone: "success",
    route: { kind: "experiment", id: "matching-v3", step: "question" },
    comingIn: null,
  },
  {
    id: "final",
    title: "experiments.finalTitle",
    question: "experiments.finalQuestion",
    verdict: "experiments.finalVerdict",
    status: "status.inReview",
    tone: "warning",
    route: { kind: "experiment", id: "final", step: "question" },
    comingIn: null,
  },
];

export function experimentCard(id: ExperimentId): ExperimentCard {
  const card = EXPERIMENT_CARDS.find((c) => c.id === id);
  if (!card) throw new Error(`unknown experiment ${id}`);
  return card;
}

/** The matching story line: v1 → v2 → v3 → Final choice. */
export const STORY_LINE: readonly ExperimentId[] = [
  "matching-v1",
  "matching-v2",
  "matching-v3",
  "final",
];

export interface DatasetCard {
  id: DatasetId;
  title: MonasteryKey;
  line: MonasteryKey;
  facts: MonasteryKey;
  privacy: MonasteryKey;
}

export const DATASET_CARDS: readonly DatasetCard[] = [
  {
    id: "content-v1",
    title: "datasets.contentTitle",
    line: "datasets.contentLine",
    facts: "datasets.contentFacts",
    privacy: "datasets.contentPrivacy",
  },
  {
    id: "matching",
    title: "datasets.matchingTitle",
    line: "datasets.matchingLine",
    facts: "datasets.matchingFacts",
    privacy: "datasets.matchingPrivacy",
  },
];
