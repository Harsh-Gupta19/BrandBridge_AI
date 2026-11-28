import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { barGeometry, interval, signed } from "@/features/monastery/data/format";
import { rowsFor } from "@/features/monastery/data/leaderboard";
import { sliceRows } from "@/features/monastery/data/slices";
import { phaseOrder, plainText } from "@/features/monastery/data/text";
import { listVersions } from "@/features/monastery/data/snapshots";
import type { Leaderboard } from "@/features/monastery/data/types";
import { Leaderboards } from "@/features/monastery/views/Leaderboards";

const board: Leaderboard = {
  metric: "macro_f1",
  systems: [
    {
      system: "A",
      family: "A",
      pooled: { value: 0.8, ci95: [0.7, 0.9] },
      instagram: { value: 0.9 },
      youtube: { value: 0.6 },
    },
    {
      system: "C1",
      family: "C",
      pooled: { value: 0.85, ci95: [0.8, 0.9] },
      instagram: { value: 0.7 },
      youtube: { value: 0.75 },
    },
    { system: "Z (name)", family: "reference", pooled: { value: 0.3 } },
  ],
};

describe("Monastery data helpers", () => {
  it("lists snapshot versions in order and reports gaps", () => {
    const paths = [
      "x/monastery_snapshot_v3.json",
      "x/monastery_snapshot_v1.json",
      "x/monastery_snapshot_v7.json",
    ];
    expect(listVersions(paths)).toEqual({ versions: [1, 3, 7], missing: [2, 4, 5, 6] });
  });

  it("sorts a leaderboard per platform and drops rows without that platform", () => {
    expect(rowsFor(board, "pooled").map((r) => r.row.system)).toEqual(["C1", "A", "Z (name)"]);
    expect(rowsFor(board, "instagram").map((r) => r.row.system)).toEqual(["A", "C1"]);
  });

  it("formats signed intervals and bar geometry", () => {
    expect(signed(-0.026)).toBe("−0.026");
    expect(interval([-0.048, -0.001], true)).toBe("[−0.048, −0.001]");
    expect(barGeometry(0.5, [0.4, 0.6])).toEqual({ width: 50, whiskerLeft: 40, whiskerWidth: 20 });
  });

  it("strips Markdown markers and orders phases numerically", () => {
    expect(plainText("**D01 [setup] Research only.** No `model_versions` rows")).toBe(
      "D01 [setup] Research only. No model_versions rows",
    );
    const phases = ["9", "0–2", "10", "8 (addendum)", "8"];
    expect(phases.sort((a, b) => phaseOrder(a) - phaseOrder(b))).toEqual([
      "0–2",
      "8",
      "8 (addendum)",
      "9",
      "10",
    ]);
  });

  it("flattens a slice table with labelled rows", () => {
    const rows = sliceRows({
      all: { posts: 10, A: 0.8, C1: 0.82 },
      sl_label_batch: { ai_26nov: { posts: 4, A: 0.7, C1: 0.8 } },
    });
    expect(rows.map((r) => r.label)).toEqual(["all", "test label batch: ai_26nov"]);
  });
});

describe("Leaderboards view", () => {
  it("switches between combined and Instagram values", async () => {
    const boards = { phase3_validation: {}, final_validation: { category: board }, test: {} };
    render(<Leaderboards boards={boards} chosen={{ category: "A" }} />);
    expect(screen.getByText("0.850")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "Instagram" }));
    expect(screen.getByText("0.900")).toBeInTheDocument();
    expect(screen.queryByText("0.850")).not.toBeInTheDocument();
  });
});
