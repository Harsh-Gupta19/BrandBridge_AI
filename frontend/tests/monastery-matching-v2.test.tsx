import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import snapshot from "../../docs/ml/matching-v2/monastery_matching_snapshot_v2.json";
import {
  budgetResult,
  dimensionF1,
  step,
  testSlices,
  tournament,
  validationLabels,
} from "@/features/monastery/data/matchingV2";
import type { MatchingSnapshotV2 } from "@/features/monastery/data/matchingTypes";
import { MatchingV2 } from "@/features/monastery/views/matching/MatchingV2";

const s = snapshot as unknown as MatchingSnapshotV2;

describe("Matching v2 data, from the committed snapshot", () => {
  it("reads RQ1's F1 per dimension and Gate 1's keep decision", () => {
    const d = dimensionF1(s);
    expect(d).toHaveLength(6);
    expect(d.filter((x) => x.kept).map((x) => x.dim)).toEqual([
      "subcategories",
      "commercial_intent",
      "language_groups",
    ]);
    // every kept dimension is at or above the threshold, every dropped one below
    const t = s.questions.RQ1.gate_1.threshold;
    expect(d.every((x) => x.kept === x.f1 >= t)).toBe(true);
  });

  it("reads the tournament: V2a gains on validation but is lower on v4 and pool", () => {
    expect(tournament(s).map((x) => x.arm)).toEqual(["V1", "C", "V2a", "V2b", "V3"]);
    expect(tournament(s).every((x) => !x.adopted)).toBe(true);
    const v2a = step(s, "V2a");
    expect(v2a?.diff_mutual.mean).toBeCloseTo(0.023, 3);
    expect(v2a?.diff_mutual.ci95[0]).toBeGreaterThan(0);
    expect(v2a?.per_source_b_minus_a.v4).toBeLessThan(0);
    expect(v2a?.per_source_b_minus_a.pool).toBeLessThan(0);
    expect(validationLabels(s)).toBe(1087);
  });

  it("reads the one-time test: V2a minus today's scorer, not replicated", () => {
    const [all, gold, nonGold, human] = testSlices(s).map((x) => x.slice);
    expect(all.V2a_minus_B0.ndcg_mutual.mean).toBeCloseTo(-0.013, 3);
    expect(all.V2a_minus_B0.ndcg_mutual.ci95[0]).toBeLessThan(0);
    expect([gold.campaigns, nonGold.campaigns, human.campaigns]).toEqual([15, 10, 25]);
  });

  it("reads the budget_fit removal from decision N22's text", () => {
    const b = budgetResult(s);
    expect(b?.all).toEqual({ mean: -0.02, ci: [-0.043, 0.003] });
    expect(b?.present).toEqual({ mean: -0.029, ci: [-0.054, -0.004] });
    expect([b?.creatorAll, b?.creatorPresent, b?.v1.mean]).toEqual([-0.028, -0.037, -0.022]);
    expect(budgetResult({ ...s, decisions: [] })).toBeNull();
  });
});

describe("Matching v2 pages", () => {
  it("renders the results step from the snapshot", async () => {
    render(<MatchingV2 step="results" />);
    expect(await screen.findByText(/RQ1: deriving campaign fields/)).toBeInTheDocument();
    expect(screen.getAllByText("not adopted")).toHaveLength(5);
    expect(screen.getByText(/−0\.020 \[−0\.043, \+0\.003\]/)).toBeInTheDocument();
  });

  it("renders the examples and lessons with snapshot values", async () => {
    const { unmount } = render(<MatchingV2 step="examples" />);
    expect(await screen.findByText(/lower by just −0\.0002/)).toBeInTheDocument();
    unmount();
    render(<MatchingV2 step="lessons" />);
    expect(await screen.findByText(/−0\.051 \[/)).toBeInTheDocument();
  });
});
