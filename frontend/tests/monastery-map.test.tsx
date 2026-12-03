import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { effectiveTab } from "@/features/monastery/data/details";
import {
  edgePath,
  geometry,
  NODE_H,
  nodeResults,
  STAGES,
  STORY,
  wrapLabel,
} from "@/features/monastery/data/map";
import { categoryTree, supportOf } from "@/features/monastery/data/taxonomy";
import type {
  ExampleTrace,
  MapSection,
  SnapshotV10,
  TaxonomyLabel,
  TaxonomySection,
} from "@/features/monastery/data/types";
import { viewFromHash } from "@/features/monastery/data/views";
import { MapView } from "@/features/monastery/views/MapView";
import { TaxonomyView } from "@/features/monastery/views/TaxonomyView";

// ---- Synthetic fixtures (no snapshot data) ----

const DIMS: readonly string[] = STAGES[3].nodes;

const map: MapSection = {
  nodes: STORY.map((id) => ({
    id,
    label: id.replace(/_/g, " "),
    group: DIMS.includes(id) ? "dimension" : id === "B0" || id === "Z" ? "reference" : "model",
    text: `About ${id}.`,
    links: [],
    ...(DIMS.includes(id) ? { chosen: "A" } : {}),
    explain: {
      summary: [`How ${id} works, line one.`, "Line two.", "Line three."],
      steps: ["First step", "Second step"],
      more: [`Deeper note on ${id}.`],
    },
  })),
  edges: [
    { from: "caption", to: "preprocess_v2" },
    { from: "preprocess_v2", to: "A" },
    { from: "A", to: "category" },
    { from: "category", to: "calibration" },
    { from: "rules", to: "calibration" },
  ],
  notes: ["Synthetic map."],
};

const row = (system: string, value: number, chosen = false) => ({
  system,
  family: system === "production today" ? "reference" : system,
  chosen,
  pooled: { value, ci95: [value - 0.02, value + 0.02] as [number, number] },
});

const trace: ExampleTrace = {
  platform: "youtube",
  notes: ["Synthetic trace."],
  path: ["caption", "preprocess_v2", "A", "category"],
  steps: [
    { node: "caption", platform: "youtube", text: "Synthetic street food caption #ad" },
    {
      node: "preprocess_v2",
      removed_lines: [{ rule: "subscribe_ask", text: "Subscribe!" }],
      links: [{ type: "affiliate", domain: "amzn.to", affiliate: true }],
      hashtags: { content_segmented: ["street food"], generic: ["viral"], disclosure: ["ad"] },
      handles_masked: 1,
      tags_section: ["ad", "street food"],
      links_section: ["affiliate link"],
      tokens: 40,
      max_tokens: 256,
      cut: null,
      model_input: "query: Synthetic street food caption | Tags: ad, street food",
      language_input: "Synthetic street food caption",
    },
    {
      node: "A",
      dimensions: {
        category: {
          top3_raw: [
            ["food_and_cooking", 0.9],
            ["travel", 0.05],
            ["other", 0.05],
          ],
        },
      },
    },
    {
      node: "category",
      component: "A",
      final: {
        label: "food_and_cooking",
        confidence: 0.91,
        abstain: false,
        decided_by: "MODEL",
        component: "A",
      },
      top3_raw: [
        ["food_and_cooking", 0.9],
        ["travel", 0.05],
        ["other", 0.05],
      ],
      decide: {
        rule_fired: null,
        temperature: 1,
        raw_confidence: 0.9,
        after_rules_confidence: 0.9,
        calibrated_confidence: 0.91,
        tau: 0.7,
        abstain: false,
      },
    },
  ],
  final: {},
};

const snapshot = {
  name: "monastery_snapshot_v10",
  phase: 10,
  generated_at: "2026-11-28",
  notes: [],
  leaderboards: {
    phase3_validation: {},
    final_validation: { category: { systems: [row("A", 0.9), row("C1", 0.88)] } },
    test: {
      category: {
        systems: [row("A", 0.8, true), row("C1", 0.82), row("production today", 0.84)],
      },
    },
  },
  phase9: {
    record_sha256: "x",
    selection: { revised_D171: { category: { family: "A", system: "A", primary: 0.9 } } },
  },
  example_trace: trace,
} as unknown as SnapshotV10;

const open = (name: string) => userEvent.click(screen.getByRole("button", { name }));
const tab = (name: string) => userEvent.click(screen.getByRole("tab", { name }));

function label(over: Partial<TaxonomyLabel>): TaxonomyLabel {
  return {
    id: "x",
    name: "X",
    dimension: "category",
    parent: null,
    parent_name: null,
    definition: "",
    cues: [],
    cue_source: "none",
    definition_status: "final",
    head_class: true,
    train: { posts: 100, creators: 20 },
    validation: { posts: 30, creators: 6 },
    test: { posts: 25, creators: 5 },
    trainable: true,
    measurable: true,
    low_support: false,
    f1_validation: 0.8,
    f1_test: null,
    ...over,
  };
}

const taxonomy: TaxonomySection = {
  pin: { file: "t.json", sha256: "abc" },
  notes: [],
  dimensions: {
    category: {
      chosen_system: "A",
      primary_metric: "macro_f1",
      validation_primary: 0.9,
      labels: [
        label({ id: "food", name: "Food & cooking", definition: "Recipes and food." }),
        label({ id: "travel", name: "Travel", definition: "Trips." }),
        label({ id: "unclear", name: "Unclear", head_class: false, train: null }),
      ],
    },
    subcategory: {
      chosen_system: "C1",
      primary_metric: "macro_f1",
      validation_primary: 0.6,
      labels: [
        label({
          id: "food__street",
          name: "Street food",
          dimension: "subcategory",
          parent: "food",
          parent_name: "Food & cooking",
          definition: "Chaat and stalls.",
          cues: ["chaat", "stall"],
          measurable: false,
          low_support: true,
          f1_validation: 0.4,
        }),
        label({
          id: "travel__trips",
          name: "Itineraries",
          dimension: "subcategory",
          parent: "travel",
        }),
      ],
    },
    subject_tags: {
      chosen_system: "C1",
      primary_metric: "macro_f1",
      validation_primary: 0.7,
      labels: [label({ id: "baking", name: "baking & desserts", dimension: "subject_tags" })],
    },
  },
};

// ---- Helpers ----

describe("Monastery map helpers", () => {
  it("places every node in its stage, stages left to right, 44 px boxes", () => {
    const g = geometry();
    expect(STAGES.flatMap((s) => [...s.nodes]).every((id) => g.nodes[id]?.h === NODE_H)).toBe(true);
    expect(NODE_H).toBe(44);
    const xs = g.stages.map((s) => s.x);
    expect([...xs].sort((a, b) => a - b)).toEqual(xs);
    expect(g.height).toBeLessThan(460);
  });

  it("draws orthogonal connectors: through the gutter, or straight down within a stage", () => {
    const g = geometry();
    expect(edgePath(g, "A", "commercial_intent")).toMatch(
      /^M [\d.]+ [\d.]+ H [\d.]+ V [\d.]+ H [\d.]+$/,
    );
    expect(edgePath(g, "rules", "calibration")).toMatch(/^M [\d.]+ [\d.]+ V [\d.]+$/);
    expect(edgePath(g, "A", "category")).toMatch(/^M [\d.]+ [\d.]+ H [\d.]+$/);
    expect(edgePath(g, "caption", "preprocess_v2")).toMatch(/^M [\d.]+ [\d.]+ H [\d.]+$/);
  });

  it("builds one table and one chart for a dimension, nothing extra for matching", () => {
    const dim = map.nodes.find((n) => n.id === "category")!;
    const r = nodeResults(dim, snapshot)!;
    expect(r.rows.map((x) => x[0])).toEqual(["A ✓", "C1", "production today"]);
    expect(r.chart?.bars.find((b) => b.emphasis)?.label).toBe("A");
    expect(r.view).toBe("test");
    const m = nodeResults(
      map.nodes.find((n) => n.id === "matching")!,
      snapshot,
    )!;
    expect(m.rows).toEqual([]);
  });

  it("wraps a long label and keeps the caption tab only where the caption passes", () => {
    expect(wrapLabel("Calibration + abstain", 15)).toEqual(["Calibration", "+ abstain"]);
    expect(effectiveTab("caption", "category", trace)).toBe("caption");
    expect(effectiveTab("caption", "B", trace)).toBe("how");
    expect(effectiveTab("results", "B", trace)).toBe("results");
  });

  it("defaults to the map view", () => {
    expect(viewFromHash("")).toBe("map");
    expect(viewFromHash("#taxonomy")).toBe("taxonomy");
    expect(viewFromHash("#nope")).toBe("map");
  });

  it("keeps a category whose subcategory matches the search", () => {
    const tree = categoryTree(taxonomy, "chaat");
    expect(tree.map((b) => b.category.id)).toEqual(["food"]);
    expect(supportOf(taxonomy.dimensions.category.labels[2])).toBe("gate");
    expect(supportOf(taxonomy.dimensions.subcategory.labels[0])).toBe("lowSupport");
  });
});

describe("Map view", () => {
  it("opens a node's details below the map, remembers the tab and closes with Esc", async () => {
    const onOpenView = vi.fn();
    render(<MapView map={map} snapshot={snapshot} onOpenView={onOpenView} />);
    await open("category");
    const details = screen.getByRole("region", { name: "category" });
    expect(within(details).getByText("How category works, line one.")).toBeInTheDocument();
    await userEvent.click(within(details).getByRole("button", { name: "More" }));
    expect(within(details).getByText("Deeper note on category.")).toBeInTheDocument();
    await tab("Results");
    await userEvent.click(screen.getByRole("button", { name: /Open Test results/ }));
    expect(onOpenView).toHaveBeenCalledWith("test");
    await open("subcategory");
    expect(screen.getByRole("tab", { name: "Results" })).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByRole("tab", { name: "This caption" })).not.toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("region", { name: "subcategory" })).not.toBeInTheDocument();
  });

  it("follows the caption step by step below the map", async () => {
    render(<MapView map={map} snapshot={snapshot} onOpenView={() => undefined} />);
    await open("Follow one caption");
    expect(screen.getByText("Step 1 of 4: caption")).toBeInTheDocument();
    expect(screen.getByText("Synthetic street food caption #ad")).toBeInTheDocument();
    await open("Next");
    expect(screen.getByText("Step 2 of 4: preprocess v2")).toBeInTheDocument();
    expect(screen.getByText("amzn.to → affiliate · affiliate flag on")).toBeInTheDocument();
    await open("Next");
    await open("Next");
    expect(screen.getByText("Step 4 of 4: category")).toBeInTheDocument();
    expect(screen.getAllByText("food and cooking").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "category" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await open("Stop following");
    expect(screen.queryByText(/Step \d of 4/)).not.toBeInTheDocument();
  });

  it("presents How it works by default and has a caption track", async () => {
    render(<MapView map={map} snapshot={snapshot} onOpenView={() => undefined} />);
    await open("Presentation mode");
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(`1 / ${STORY.length}`)).toBeInTheDocument();
    expect(within(dialog).getByText("How caption works, line one.")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "ArrowRight" });
    expect(within(dialog).getByText("How preprocess_v2 works, line one.")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("radio", { name: "One caption" }));
    expect(within(dialog).getByText("1 / 4")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "End" });
    expect(within(dialog).getByText("4 / 4")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("Taxonomy view", () => {
  it("searches the tree and shows a label's definition, cues, support and F1", async () => {
    render(<TaxonomyView taxonomy={taxonomy} />);
    expect(screen.queryByRole("button", { name: "Street food" })).not.toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox"), "chaat");
    expect(screen.queryByRole("button", { name: "Travel" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Street food" }));
    expect(screen.getByText("Chaat and stalls.")).toBeInTheDocument();
    expect(screen.getByText("stall")).toBeInTheDocument();
    expect(screen.getByText("Low support")).toBeInTheDocument();
    expect(screen.getByText("Parent: Food & cooking")).toBeInTheDocument();
    expect(screen.getByLabelText("Validation F1 (C1)")).toBeInTheDocument();
  });

  it("expands a category and filters to one list", async () => {
    render(<TaxonomyView taxonomy={taxonomy} />);
    await userEvent.click(screen.getByRole("button", { name: "Show the subcategories of Travel" }));
    expect(screen.getByRole("button", { name: "Itineraries" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "subject tags" }));
    expect(screen.queryByRole("button", { name: "Travel" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "baking & desserts" })).toBeInTheDocument();
  });
});
