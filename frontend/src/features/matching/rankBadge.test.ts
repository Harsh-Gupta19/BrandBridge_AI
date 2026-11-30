import { describe, expect, it } from "vitest";

import { rankBadge } from "./format";

describe("rankBadge", () => {
  it("shows the position and keeps the full-run rank for the tooltip when it differs", () => {
    expect(rankBadge({ position: 2, rank: 6 })).toEqual({ shown: 2, fullRank: 6 });
  });
  it("has no tooltip when position and rank agree", () => {
    expect(rankBadge({ position: 3, rank: 3 })).toEqual({ shown: 3, fullRank: null });
  });
  it("falls back to the rank without a position, and to nothing without either", () => {
    expect(rankBadge({ rank: 4 })).toEqual({ shown: 4, fullRank: null });
    expect(rankBadge({})).toEqual({ shown: null, fullRank: null });
  });
});
