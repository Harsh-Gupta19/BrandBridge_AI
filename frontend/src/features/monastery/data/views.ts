// The viewer's views, in tab order. The map is the home; the others are detail views.
const ALL_VIEWS = [
  "map",
  "taxonomy",
  "try",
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

export type View = (typeof ALL_VIEWS)[number];

/** "Try a caption" needs the local server, so it exists only under the dev server (D197). */
export const VIEWS: readonly View[] = import.meta.env.DEV
  ? ALL_VIEWS
  : ALL_VIEWS.filter((v) => v !== "try");

/** Old links keep working: #examples became the Sample data view. */
const RENAMED: Record<string, View> = { examples: "samples" };

export function viewFromHash(hash: string): View {
  const h = hash.replace("#", "");
  if (h in RENAMED) return RENAMED[h];
  return (VIEWS as readonly string[]).includes(h) ? (h as View) : "map";
}
