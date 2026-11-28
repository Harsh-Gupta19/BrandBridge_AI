// The viewer's views, in tab order. The map is the home; the others are detail views.
export const VIEWS = [
  "map",
  "taxonomy",
  "samples",
  "walkthrough",
  "data",
  "preprocessing",
  "leaderboards",
  "calibration",
  "ablations",
  "extensibility",
  "profiles",
  "test",
  "cost",
  "decisions",
] as const;

export type View = (typeof VIEWS)[number];

/** Old links keep working: #examples became the Sample data view. */
const RENAMED: Record<string, View> = { examples: "samples" };

export function viewFromHash(hash: string): View {
  const h = hash.replace("#", "");
  if (h in RENAMED) return RENAMED[h];
  return (VIEWS as readonly string[]).includes(h) ? (h as View) : "map";
}
