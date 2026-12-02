import { render, screen } from "@testing-library/react";
import { AxiosHeaders, type AxiosResponse } from "axios";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "@/features/auth/authStore";
import { CampaignResultsPage } from "@/pages/dashboard/campaigns/results/CampaignResultsPage";
import { CollaborationsPage } from "@/pages/dashboard/collaborations/CollaborationsPage";
import { campaignService } from "@/services/Campaigns/campaignService";
import { proposalService } from "@/services/Proposals/proposalService";
import type { CampaignResults, CollaborationBoard, CollaborationSummary } from "@/services/Proposals/types";

// Flow 08 (screens v8): E07 Collaborations board and E08 Campaign results render the API's
// numbers and say plainly when there are none yet.

function response<T>(data: T): AxiosResponse<T> {
  return { data, status: 200, statusText: "OK", headers: {}, config: { headers: new AxiosHeaders() } };
}

function open(path: string, route: string, element: JSX.Element) {
  return render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        <Route path={route} element={element} />
      </Routes>
    </MemoryRouter>,
  );
}

const card: CollaborationSummary = {
  id: "col1",
  campaign: { id: "c1", title: "Diwali gifting", status: "PUBLISHED" },
  brand: { id: "b1", name: "Aurum Foods" },
  creator: { id: "k1", name: "Kabita Singh" },
  status: "IN_REVIEW",
  my_side: "BRAND",
  agreed_amount: 40000,
  currency: "INR",
  starts_on: "2026-11-01",
  ends_on: "2026-11-30",
  paid_at: null,
  created_at: "2026-11-26T10:00:00Z",
  agreement_status: "APPROVED",
  agreement_version: 1,
  deliverables: [{ content_type: "INSTAGRAM_REEL", quantity: 1 }],
};

const board: CollaborationBoard = {
  columns: { ACTIVE: [], IN_PRODUCTION: [], IN_REVIEW: [card], COMPLETED: [], CANCELLED: [] },
  total: 1,
};

const results: CampaignResults = {
  campaign_id: "c1",
  title: "Diwali gifting",
  status: "PUBLISHED",
  // Still running whenever the test runs: after its end date the title becomes "Campaign closed".
  ends_on: new Date(Date.now() + 30 * 86_400_000).toISOString().slice(0, 10),
  budget_max: 2250000,
  committed: 40000,
  paid_total: 40000,
  completed: 1,
  total: 1,
  views: null,
  cost_per_1k: null,
  rows: [
    {
      collaboration_id: "col1", creator_id: "k1", creator_name: "Kabita Singh", status: "COMPLETED",
      rank: 109, match: 0.66, amount: 40000, paid: true, posts: 0, views: null, views_per_post: null,
      median_views: 148000, cost_per_1k: null, my_rating: 5,
    },
  ],
};

afterEach(() => {
  vi.restoreAllMocks();
  useAuthStore.setState({ activeRole: null });
});

describe("Flow 08 delivery and results", () => {
  it("E07: the brand's board puts the card in its stage with the amount committed", async () => {
    useAuthStore.setState({ activeRole: "BRAND" });
    vi.spyOn(proposalService, "board").mockResolvedValue(response(board));
    vi.spyOn(campaignService, "listMine").mockResolvedValue(response([]) as never);
    open("/collaborations", "/collaborations", <CollaborationsPage />);
    const name = await screen.findByText("Kabita Singh");
    expect(screen.getAllByText("₹40,000").length).toBeGreaterThan(0);
    expect(name.closest("article, li, div")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Approve/ })).toBeInTheDocument();
  });

  it("E08: creator by creator, and no invented views when the platforms shared none", async () => {
    useAuthStore.setState({ activeRole: "BRAND" });
    vi.spyOn(proposalService, "campaignResults").mockResolvedValue(response(results));
    open("/campaigns/c1/results", "/campaigns/:id/results", <CampaignResultsPage />);
    expect(await screen.findByRole("heading", { name: /^Campaign results/ })).toBeInTheDocument();
    expect(screen.getByText("Kabita Singh")).toBeInTheDocument();
    expect(screen.getByText("109")).toBeInTheDocument();
    expect(screen.getAllByText("₹40,000").length).toBeGreaterThan(0);
    expect(screen.getByText(/no completed collaboration has posts with views/)).toBeInTheDocument();
  });
});
