import type { MatchingSnapshotV1, MatchingSnapshotV2, MatchingSnapshotV3 } from "./matchingTypes";

// The matching experiments' snapshots (aggregates only), loaded lazily, one chunk each.
// v1: docs/ml/matching-experiment; v2: docs/ml/matching-v2; v3: docs/ml/matching-v3.
const files = import.meta.glob<unknown>(
  [
    "../../../../../docs/ml/matching-experiment/monastery_matching_snapshot_v1.json",
    "../../../../../docs/ml/matching-v2/monastery_matching_snapshot_v2.json",
    "../../../../../docs/ml/matching-v3/monastery_matching_snapshot_v3.json",
  ],
  { import: "default" },
);

export type MatchingId = "matching-v1" | "matching-v2" | "matching-v3";

const FILE: Record<MatchingId, string> = {
  "matching-v1": "monastery_matching_snapshot_v1.json",
  "matching-v2": "monastery_matching_snapshot_v2.json",
  "matching-v3": "monastery_matching_snapshot_v3.json",
};

export async function loadMatchingSnapshot(id: MatchingId): Promise<unknown> {
  const entry = Object.entries(files).find(([path]) => path.endsWith(FILE[id]));
  if (!entry) throw new Error(`matching snapshot for ${id} not found`);
  return entry[1]();
}

export async function loadMatchingV1(): Promise<MatchingSnapshotV1> {
  return (await loadMatchingSnapshot("matching-v1")) as MatchingSnapshotV1;
}

export async function loadMatchingV2(): Promise<MatchingSnapshotV2> {
  return (await loadMatchingSnapshot("matching-v2")) as MatchingSnapshotV2;
}

export async function loadMatchingV3(): Promise<MatchingSnapshotV3> {
  return (await loadMatchingSnapshot("matching-v3")) as MatchingSnapshotV3;
}
