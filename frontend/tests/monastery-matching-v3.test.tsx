import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import snapshot from "../../docs/ml/matching-v3/monastery_matching_snapshot_v3.json";
import type { MatchingSnapshotV3 } from "@/features/monastery/data/matchingTypes";
import {
  cf2Replication,
  dropOne,
  hyNp,
  kappas,
  testGain,
  validationGain,
} from "@/features/monastery/data/matchingV3";
import { MatchingV3 } from "@/features/monastery/views/matching/MatchingV3";

const s = snapshot as unknown as MatchingSnapshotV3;

describe("Matching v3 data, from the committed snapshot", () => {
  it("reads judge agreement per question as fields, for check set, validation and test", () => {
    const k = kappas(s);
    expect(k.map((x) => x.question)).toEqual(["content_fit", "brand_overall", "creator_accept"]);
    expect(k.every((x) => x.sets.length === 3)).toBe(true);
    expect(k[0].sets.map((x) => x.value)).toEqual([0.861, 0.862, 0.849]);
  });

  it("reads the validation gains and CF2's replication", () => {
    expect(validationGain(s, "CF2", "A", "content_fit")?.mean).toBeCloseTo(0.214, 3);
    expect(validationGain(s, "HY", "B", "creator_accept")?.mean).toBeCloseTo(0.0905, 4);
    const r = cf2Replication(s);
    expect(r).toHaveLength(6);
    const cf = r.find((x) => x.question === "content_fit" && x.judge === "A");
    expect(cf?.test.mean).toBeCloseTo(0.177, 3);
    expect(cf?.test.ci95[0]).toBeGreaterThan(0);
    expect(s.selection.replicated_on_test).toBe(true);
  });

  it("reads drop-one terms in the report's order", () => {
    const d = dropOne(s, "content_fit");
    expect(d.map((x) => x.term)).toEqual([
      "sub",
      "best_post",
      "format",
      "intent",
      "commercial",
      "tags",
      "category_fit",
      "RQ",
    ]);
    expect(d[0].A.mean).toBeCloseTo(-0.085, 3);
  });

  it("reads HY + no-posts (R11) and the test by objective", () => {
    expect(s.hy_np_validation?.rules_descriptive.passed).toBe(true);
    for (const q of ["content_fit", "brand_overall", "creator_accept"] as const) {
      expect(hyNp(s, "A", q)?.hynp_vs_b0.ci95[0]).toBeGreaterThan(0);
    }
    expect(s.hy_np_validation?.top10_no_post_slots["HY-NP_warm"]).toBe(0);
    expect(testGain(s, "CF2", "A", "content_fit", "objective:SALES")?.ci95[0]).toBeLessThan(0);
    expect(s.arm_weights?.hy).toEqual({ b0_brand_share: 0.65, ca_share: 0.35 });
  });
});

describe("Matching v3 pages", () => {
  it("renders the results step with the verdict and answers", async () => {
    render(<MatchingV3 step="results" />);
    expect(await screen.findByText(/CF2 replicated on test/)).toBeInTheDocument();
    expect(
      screen.getByText(/RQ4 — No\. CF1's content_fit gain is \+0\.241 cold/),
    ).toBeInTheDocument();
  });

  it("renders the lessons with a link to the Final choice", async () => {
    render(<MatchingV3 step="lessons" />);
    expect(await screen.findByRole("link", { name: /Final choice/ })).toHaveAttribute(
      "href",
      "#/experiments/final",
    );
  });
});

describe("Matching v3 examples", () => {
  it("labels the viewer examples as examples, not a measurement", async () => {
    render(<MatchingV3 step="examples" />);
    expect(await screen.findByText(/examples not a measurement/)).toBeInTheDocument();
    expect(screen.getByText(/Comedy, SALES: ranking can't fix supply/)).toBeInTheDocument();
  });
});
