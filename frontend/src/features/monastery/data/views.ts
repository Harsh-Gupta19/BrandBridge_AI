// The viewer's views, in tab order. The map is the home; the others are detail views.
export const VIEWS = [
  "map",
  "taxonomy",
  "data",
  "leaderboards",
  "test",
  "profiles",
  "decisions",
  "examples",
] as const;

export type View = (typeof VIEWS)[number];

export function viewFromHash(hash: string): View {
  const h = hash.replace("#", "");
  return (VIEWS as readonly string[]).includes(h) ? (h as View) : "map";
}
