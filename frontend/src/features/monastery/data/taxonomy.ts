import type { TaxonomyLabel, TaxonomySection } from "./types";

/** Dimensions shown as flat lists (category and subcategory form the tree). */
export const LIST_DIMENSIONS = [
  "subject_tags",
  "editorial_format",
  "intent",
  "commercial_intent",
  "language",
] as const;

/** Filter choices: everything, the tree, or one list. */
export const FILTERS = ["all", "tree", ...LIST_DIMENSIONS] as const;
export type TaxonomyFilter = (typeof FILTERS)[number];

export function matches(label: TaxonomyLabel, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  return [label.id, label.name, label.definition, ...label.cues].some((x) =>
    x.toLowerCase().includes(q),
  );
}

export interface TreeBranch {
  category: TaxonomyLabel;
  children: TaxonomyLabel[];
  total: number;
}

/** Categories with their subcategories; a search keeps a category that matches or has a match
 * (a matching category keeps all its subcategories). */
export function categoryTree(t: TaxonomySection, query: string): TreeBranch[] {
  const subs = t.dimensions.subcategory?.labels ?? [];
  return (t.dimensions.category?.labels ?? [])
    .map((category) => {
      const all = subs.filter((s) => s.parent === category.id);
      const children = matches(category, query) ? all : all.filter((s) => matches(s, query));
      return { category, children, total: all.length };
    })
    .filter((b) => matches(b.category, query) || b.children.length > 0);
}

export type Support = "gate" | "measurable" | "lowSupport" | "notTrainable";

export function supportOf(label: TaxonomyLabel): Support {
  if (!label.head_class) return "gate";
  if (!label.trainable) return "notTrainable";
  return label.measurable ? "measurable" : "lowSupport";
}

export function findLabel(t: TaxonomySection, key: string): TaxonomyLabel | undefined {
  const [dim, id] = key.split(":");
  return t.dimensions[dim]?.labels.find((l) => l.id === id);
}

export const labelKey = (l: TaxonomyLabel) => `${l.dimension}:${l.id}`;
