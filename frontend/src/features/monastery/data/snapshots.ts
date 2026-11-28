import type { Snapshot } from "./types";

// Every committed snapshot, loaded lazily (one chunk per version). Versions may have gaps (v2 was
// never written), so the list comes from the files that exist.
const files = import.meta.glob<Snapshot>(
  "../../../../../docs/ml/content-understanding/monastery_snapshot_v*.json",
  { import: "default" },
);

export function versionOf(path: string): number | null {
  const match = /monastery_snapshot_v(\d+)\.json$/.exec(path);
  return match ? Number(match[1]) : null;
}

/** Version numbers found, ascending, and the gaps between 1 and the newest. */
export function listVersions(paths: string[]): { versions: number[]; missing: number[] } {
  const versions = paths
    .map(versionOf)
    .filter((v): v is number => v !== null)
    .sort((a, b) => a - b);
  const newest = versions[versions.length - 1] ?? 0;
  const missing = Array.from({ length: newest }, (_, i) => i + 1).filter(
    (v) => !versions.includes(v),
  );
  return { versions, missing };
}

export const available = listVersions(Object.keys(files));

export async function loadSnapshot(version: number): Promise<Snapshot> {
  const entry = Object.entries(files).find(([path]) => versionOf(path) === version);
  if (!entry) throw new Error(`snapshot v${version} not found`);
  return entry[1]();
}
