import { render, screen, waitFor } from "@testing-library/react";
import type { AxiosResponse } from "axios";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CreatorModelSummary } from "@/pages/dashboard/creator-setup/profile/CreatorModelSummary";
import { creatorService } from "@/services/Creators/creatorService";
import type { CreatorAnalysisSnapshot } from "@/types/creatorAnalysis";

const snapshot: CreatorAnalysisSnapshot = {
  creator_id: "fixture",
  status: "ready",
  computed_at: null,
  stale: false,
  summary: {
    outputs: {
      "01": {
        total_posts: 20,
        completed_posts: 20,
        status_counts: { completed: 20 },
        category: {
          denominator: 20,
          labels: [{ id: "food_and_cooking", count: 20, percentage: 100 }],
        },
      },
      "03": {
        total_posts: 20,
        completed_posts: 18,
        status_counts: { completed: 18, failed: 2 },
        language_group: {
          denominator: 18,
          labels: [
            { id: "English", count: 12, percentage: 66.6667 },
            { id: "Hindi", count: 6, percentage: 33.3333 },
          ],
        },
      },
      "02": {
        total_posts: 20,
        completed_posts: 10,
        status_counts: { completed: 10, pending: 10 },
        commercial_intent: {
          denominator: 10,
          labels: [{ id: "Organic", count: 10, percentage: 100 }],
        },
      },
    },
  },
};
afterEach(() => vi.restoreAllMocks());

describe("creator content insights", () => {
  it("shows stored mixes and independent coverage, without a profile update", async () => {
    const update = vi.spyOn(creatorService, "update");
    const get = vi
      .spyOn(creatorService, "getAnalysis")
      .mockResolvedValue({ data: snapshot } as AxiosResponse<CreatorAnalysisSnapshot>);
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByText("Organic")).toBeInTheDocument();
    expect(screen.getByText("18 of 20 posts completed")).toBeInTheDocument();
    expect(screen.getByText("10 of 20 posts completed")).toBeInTheDocument();
    expect(screen.getByText("12 posts · 66.7%")).toBeInTheDocument();
    expect(get).toHaveBeenCalledWith(expect.any(AbortSignal), "fixture");
    expect(update).not.toHaveBeenCalled();
  });
  it("hides a disabled integration", async () => {
    vi.spyOn(creatorService, "getAnalysis").mockResolvedValue({
      data: { ...snapshot, status: "disabled", summary: null },
    } as AxiosResponse<CreatorAnalysisSnapshot>);
    const { container } = render(<CreatorModelSummary creatorId="fixture" />);
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
  it("labels old summaries as stale", async () => {
    vi.spyOn(creatorService, "getAnalysis").mockResolvedValue({
      data: { ...snapshot, status: "stale", stale: true },
    } as AxiosResponse<CreatorAnalysisSnapshot>);
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByRole("status")).toHaveTextContent("last summary");
  });
});
