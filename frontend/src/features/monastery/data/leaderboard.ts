import type { Leaderboard, LeaderboardRow, Platform } from "./types";

const REFERENCE = /^(REF|B0|Z|production)/;

export function isReference(row: LeaderboardRow) {
  return row.family === "reference" || REFERENCE.test(row.system);
}

/** The rows of one leaderboard for a platform, best first (rows without that platform dropped). */
export function rowsFor(board: Leaderboard, platform: Platform) {
  return board.systems
    .map((r) => ({ row: r, metric: r[platform] }))
    .filter(
      (x): x is { row: LeaderboardRow; metric: NonNullable<LeaderboardRow[Platform]> } =>
        !!x.metric,
    )
    .sort((a, b) => b.metric.value - a.metric.value);
}
