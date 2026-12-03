import { mt } from "../strings";
import { count, f3, words } from "./format";
import type { Interval, MapNode, SnapshotV9 } from "./types";
import type { View } from "./views";

// ---- Stages: six labelled columns, left to right ----

export const STAGES = [
  { key: "input", nodes: ["caption"] },
  { key: "prepare", nodes: ["preprocess_v2"] },
  { key: "models", nodes: ["B0", "Z", "A", "B", "B+", "C1", "C2"] },
  {
    key: "dimensions",
    // Grouped by the system that predicts them (A, then C1), so connectors never cross.
    nodes: [
      "commercial_intent",
      "language",
      "category",
      "subcategory",
      "subject_tags",
      "editorial_format",
      "intent",
    ],
  },
  { key: "decide", nodes: ["rules", "calibration"] },
  { key: "use", nodes: ["creator_profile", "matching"] },
] as const;

export type StageKey = (typeof STAGES)[number]["key"];

/** Row of each node (0–6; halves sit between two rows). */
const ROW: Record<string, number> = {
  caption: 3,
  preprocess_v2: 3,
  ...Object.fromEntries(STAGES[2].nodes.map((id, i) => [id, i])),
  ...Object.fromEntries(STAGES[3].nodes.map((id, i) => [id, i])),
  rules: 0.5,
  calibration: 4,
  creator_profile: 4,
  matching: 5.5,
};

/** Bundles v1.1 (snapshot v12+): category comes from C1 (rule S2). A's two dimensions then sit
 * level with A (rows 1–2) and C1's five around C1 (rows 3–7), so the two connector buses never
 * meet and no line reads as A → category. */
const V11_DIMENSION_ROWS: Record<string, number> = {
  commercial_intent: 1,
  language: 2,
  category: 3,
  subcategory: 4,
  subject_tags: 5,
  editorial_format: 6,
  intent: 7,
};

/** True when the map's category edge comes from C1 (bundles v1.1), not A (record v1). */
export function categoryFromC1(edges: readonly { from: string; to: string }[]): boolean {
  return edges.some((e) => e.from === "C1" && e.to === "category");
}

const STAGE_OF: Record<string, number> = Object.fromEntries(
  STAGES.flatMap((s, i) => s.nodes.map((id) => [id, i])),
);

/** Presentation order: the story from caption to matching. */
export const STORY = [
  "caption",
  "preprocess_v2",
  "B0",
  "Z",
  "A",
  "B",
  "B+",
  "C1",
  "C2",
  "category",
  "subcategory",
  "subject_tags",
  "editorial_format",
  "intent",
  "commercial_intent",
  "language",
  "rules",
  "calibration",
  "creator_profile",
  "matching",
];

/** The selected systems (record v1) and the reference-only baselines. */
export const SELECTED = new Set(["A", "C1"]);
export const REFERENCE = new Set(["B0", "Z"]);

// ---- Geometry (in px of the drawing; fonts are set in px, so nothing renders below them) ----

/** Design width: wider containers scale the drawing up, narrower ones re-lay it out. */
export const DESIGN_WIDTH = 1180;
export const MIN_WIDTH = 900;
const PAD = 10;
const HEADER = 38;
const GUTTER = 48;
const INSET = 10;
export const NODE_H = 44;
const ROW_GAP = 12;

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface Geometry {
  width: number;
  height: number;
  stages: { key: StageKey; x: number; w: number }[];
  nodes: Record<string, Box>;
}

export function geometry(
  width = DESIGN_WIDTH,
  edges: readonly { from: string; to: string }[] = [],
): Geometry {
  const stageW = (width - 2 * PAD - (STAGES.length - 1) * GUTTER) / STAGES.length;
  const top = PAD + HEADER + 4;
  const stages = STAGES.map((s, i) => ({ key: s.key, x: PAD + i * (stageW + GUTTER), w: stageW }));
  const rows = categoryFromC1(edges) ? { ...ROW, ...V11_DIMENSION_ROWS } : ROW;
  const last = Math.max(6, ...Object.values(rows).map(Math.ceil));
  const nodes: Record<string, Box> = {};
  for (const [id, row] of Object.entries(rows)) {
    const st = stages[STAGE_OF[id]];
    nodes[id] = {
      x: st.x + INSET,
      y: top + row * (NODE_H + ROW_GAP),
      w: stageW - 2 * INSET,
      h: NODE_H,
    };
  }
  const height = top + (last + 1) * NODE_H + last * ROW_GAP + 8 + PAD;
  return { width, height, stages, nodes };
}

/** An orthogonal connector: right edge → the gutter → left edge, or straight down in one stage. */
export function edgePath(g: Geometry, from: string, to: string): string {
  const a = g.nodes[from];
  const b = g.nodes[to];
  if (STAGE_OF[from] === STAGE_OF[to]) {
    const x = a.x + a.w / 2;
    return `M ${x} ${a.y + a.h} V ${b.y}`;
  }
  const ay = a.y + a.h / 2;
  const by = b.y + b.h / 2;
  const st = g.stages[STAGE_OF[from]];
  const gx = st.x + st.w + GUTTER / 2;
  return ay === by
    ? `M ${a.x + a.w} ${ay} H ${b.x}`
    : `M ${a.x + a.w} ${ay} H ${gx} V ${by} H ${b.x}`;
}

export const LONG_LABEL = 17;

/** A long name is split over two lines at the space nearest its middle. */
export function wrapLabel(label: string, max = LONG_LABEL): string[] {
  if (label.length <= max || !label.includes(" ")) return [label];
  const mid = label.length / 2;
  const spaces = [...label].flatMap((c, i) => (c === " " ? [i] : []));
  const at = spaces.reduce((best, i) => (Math.abs(i - mid) < Math.abs(best - mid) ? i : best));
  return [label.slice(0, at), label.slice(at + 1)];
}

// ---- Results of one node: one table, at most one chart, one detail view ----

export interface Bar {
  label: string;
  value: number;
  ci?: Interval;
  emphasis?: boolean;
  muted?: boolean;
}

export interface NodeResults {
  /** Column header keys (under map.results) and rows of display strings. */
  columns: string[];
  rows: string[][];
  chart?: { title: string; bars: Bar[] };
  /** A note key (under map.results) with values, shown above the table. */
  note?: { key: string; values?: Record<string, string | number> };
  view: View;
}

const DIMS = [
  "category",
  "subcategory",
  "subject_tags",
  "editorial_format",
  "intent",
  "commercial_intent",
  "language",
];

/** Leaderboard row names per map node (final validation and test boards). */
const BOARD_NAME: Record<string, string> = {
  A: "A",
  B: "B",
  "B+": "B+",
  C1: "C1",
  B0: "B0 (prior)",
  Z: "Z (name_definition_cues)",
};

function systemScore(s: SnapshotV9, board: "final_validation" | "test", dim: string, name: string) {
  return s.leaderboards?.[board]?.[dim]?.systems.find((r) => r.system === name)?.pooled;
}

function chosenSystem(s: SnapshotV9, dim: string): string | undefined {
  return s.phase9?.selection.revised_D171?.[dim]?.system;
}

export function nodeResults(node: MapNode, s: SnapshotV9): NodeResults | null {
  const id = node.id;
  if (id === "caption" && s.data) {
    const splits = s.data.dataset_v1.splits;
    return {
      columns: ["split", "posts", "creators"],
      rows: Object.entries(splits).map(([sp, c]) => [sp, count(c.posts), count(c.creators)]),
      view: "data",
    };
  }
  if (id === "preprocess_v2" && s.phase2) {
    return {
      columns: ["platformSplit", "bodyTokens", "cut256"],
      rows: s.phase2.truncation.map((t) => [
        `${t.platform} · ${t.split}`,
        t.body_tokens_median_p90,
        t.truncated_256,
      ]),
      note: {
        key: "handCheck",
        values: { ok: s.phase2.hand_check.ok, posts: s.phase2.hand_check.posts },
      },
      view: "preprocessing",
    };
  }
  if (id in BOARD_NAME && s.leaderboards) {
    const name = BOARD_NAME[id];
    const rows: string[][] = [];
    const bars: Bar[] = [];
    for (const dim of DIMS) {
      const val = systemScore(s, "final_validation", dim, name);
      if (!val) continue;
      const test = systemScore(s, "test", dim, name);
      rows.push([words(dim), f3(val.value), f3(test?.value)]);
      bars.push({
        label: words(dim),
        value: val.value,
        ci: val.ci95,
        emphasis: chosenSystem(s, dim) === name,
        muted: id === "B0" || id === "Z",
      });
    }
    return {
      columns: ["dimension", "validation", "test"],
      rows,
      chart: { title: "chartValidation", bars },
      view: "leaderboards",
    };
  }
  if (id === "C2" && s.phase4?.C2) {
    const dims = s.phase4.C2.dimensions;
    return {
      columns: ["dimension", "c2Best", "a"],
      rows: Object.entries(dims).map(([d, x]) => [words(d), f3(x.c.value), f3(x.a.value)]),
      chart: {
        title: "chartC2",
        bars: Object.entries(dims).map(([d, x]) => ({
          label: words(d),
          value: x.c.value,
          ci: x.c.ci95,
        })),
      },
      view: "leaderboards",
    };
  }
  if (DIMS.includes(id) && s.leaderboards) {
    const test = s.leaderboards.test[id]?.systems ?? [];
    const val = s.leaderboards.final_validation[id]?.systems ?? [];
    return {
      columns: ["system", "validation", "test"],
      rows: test.map((r) => [
        r.system + (r.chosen ? " ✓" : ""),
        f3(val.find((v) => v.system === r.system)?.pooled.value),
        f3(r.pooled.value),
      ]),
      chart: {
        title: "chartTest",
        bars: test.map((r) => ({
          label: r.system,
          value: r.pooled.value,
          ci: r.pooled.ci95,
          emphasis: r.chosen,
          muted: r.family === "reference" || r.system.startsWith("production"),
        })),
      },
      view: "test",
    };
  }
  if (id === "rules" && s.phase5) {
    const modes = s.phase5.summary_v3.commercial_modes;
    return {
      columns: ["system", "modelOnly", "withRules"],
      rows: Object.entries(modes).map(([sys, m]) => [sys, f3(m.M1), f3(m.M4)]),
      view: "calibration",
    };
  }
  if (id === "calibration" && s.phase9) {
    return {
      columns: ["dimension", "tau", "coverage", "errorAll", "errorKept"],
      rows: Object.entries(s.phase9.test.abstain).map(([d, a]) => [
        words(d),
        f3(a.tau),
        f3(a.coverage),
        f3(a.error_all),
        f3(a.error_covered),
      ]),
      view: "calibration",
    };
  }
  if (id === "creator_profile" && s.phase7?.C) {
    const v = s.phase7.C.methods_public_majority.M1;
    const t = s.phase9?.test.creator_profiles;
    return {
      columns: ["metric", "publicMajority", "test"],
      rows: [
        [mt("map.results.top1"), f3(v.top1.value), f3(t?.top1.value)],
        [mt("map.results.top2"), f3(v.top2.value), f3(t?.top2.value)],
        [mt("map.results.jaccard"), f3(v.jaccard.value), f3(t?.jaccard.value)],
      ],
      view: "profiles",
    };
  }
  if (id === "matching") {
    return { columns: [], rows: [], view: "profiles" };
  }
  return null;
}

/** More detail views reachable from a node, after its main "Open …" link. */
const EXTRA_VIEWS: Record<string, View[]> = {
  caption: ["samples"],
  preprocess_v2: ["walkthrough", "ablations"],
  A: ["cost"],
  C1: ["extensibility", "cost"],
  C2: ["ablations"],
  calibration: ["test"],
  ...Object.fromEntries(DIMS.map((d) => [d, ["samples"] as View[]])),
  subject_tags: ["samples", "extensibility"],
  editorial_format: ["samples", "extensibility"],
  subcategory: ["samples", "extensibility"],
};

export function moreViews(nodeId: string, main: View): View[] {
  return (EXTRA_VIEWS[nodeId] ?? []).filter((v) => v !== main);
}
