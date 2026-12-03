import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import snapshot from "../../docs/ml/matching-experiment/monastery_matching_snapshot_v1.json";
import {
  agreement,
  candidateGains,
  labelSources,
  testSummary,
} from "@/features/monastery/data/matchingV1";
import type { MatchingSnapshotV1 } from "@/features/monastery/data/matchingTypes";
import { MATCHING_STEPS, parseRoute, routeHash } from "@/features/monastery/data/routes";
import { MatchingExperiment } from "@/features/monastery/views/matching/MatchingExperiment";

const s = snapshot as unknown as MatchingSnapshotV1;

describe("Matching v1 data, from the committed snapshot", () => {
  it("reads the four candidates' AI-label and human-test gains", () => {
    const g = candidateGains(s);
    expect(g.map((x) => x.name)).toEqual([
      "LambdaMART v4",
      "LambdaMART v4+v5",
      "Learned creator weights v4",
      "Learned creator weights v4+v5",
    ]);
    // the report's headline numbers (final_report.md): +0.059 on AI labels, −0.049 on the human test
    expect(g[0].validation.mean).toBeCloseTo(0.059, 3);
    expect(g[0].test.mean).toBeCloseTo(-0.049, 3);
    expect(g.every((x) => x.validation.mean > 0 && x.test.mean <= 0)).toBe(true);
  });

  it("reads the rater agreement from decision M15", () => {
    const a = agreement(s);
    expect(a.map((x) => [x.side, x.humans.value, x.judge.value])).toEqual([
      ["brand", 0.172, 0.403],
      ["creator", 0.286, 0.37],
    ]);
    expect(agreement({ ...s, decisions: [] })).toEqual([]);
  });

  it("orders the label sources and summarises the test", () => {
    const splits = labelSources(s).map((r) => r.split);
    expect(splits).toEqual(
      [...splits].sort(
        (a, b) =>
          ["train", "validation", "test"].indexOf(a) - ["train", "validation", "test"].indexOf(b),
      ),
    );
    const t = testSummary(s);
    expect(t.selected?.mean).toBeCloseTo(0.654, 3);
    expect(t.ceiling.mean).toBeCloseTo(0.555, 3);
  });
});

describe("Matching experiment pages", () => {
  it("round-trips every step through its hash", () => {
    for (const step of MATCHING_STEPS) {
      const route = { kind: "experiment", id: "matching-v1", step } as const;
      expect(parseRoute(routeHash(route))).toEqual(route);
    }
    expect(parseRoute("#/experiments/matching-v1/nowhere")).toMatchObject({ step: "question" });
  });

  it("shows one step with its indicator and previous / next", async () => {
    render(
      <MatchingExperiment
        id="matching-v1"
        step="results"
        load={() => Promise.resolve("snapshot")}
        render={(step, snap) => <p>{`${step}:${snap}`}</p>}
      />,
    );
    expect(await screen.findByText("results:snapshot")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Results/ })).toHaveAttribute("aria-current", "step");
    expect(screen.getByText("Step 3 of 5")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Design" })).toHaveAttribute(
      "href",
      "#/experiments/matching-v1/design",
    );
  });
});
