import type { ExampleTrace } from "./types";

export type DetailTab = "how" | "results" | "caption";

/** The tab to show: the remembered one, unless the caption does not reach this node. */
export function effectiveTab(tab: DetailTab, node: string, trace?: ExampleTrace): DetailTab {
  return tab === "caption" && !trace?.path.includes(node) ? "how" : tab;
}
