import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AxiosHeaders, type AxiosResponse } from "axios";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "@/features/auth/authStore";
import { campaignAction } from "@/features/campaigns/campaignDisplay";
import { CampaignDetailPage } from "@/pages/dashboard/campaigns/CampaignDetailPage";
import { CampaignsPage } from "@/pages/dashboard/campaigns/CampaignsPage";
import { campaignService } from "@/services/Campaigns/campaignService";
import { type Campaign, CampaignStatus, CampaignStep, type CampaignSummary } from "@/services/Campaigns/types";

function response<T>(data: T): AxiosResponse<T> {
  return { data, status: 200, statusText: "OK", headers: {}, config: { headers: new AxiosHeaders() } };
}

const campaign = (overrides: Partial<Campaign> = {}): Campaign =>
  ({
    id: "c1",
    brand_profile_id: "b1",
    status: CampaignStatus.Published,
    step: CampaignStep.Shortlist,
    title: "Millet Munchies — Diwali",
    product_id: "p1",
    raw_brief: "Three Reels about our millet snacks.\nNo health claims.",
    objective: "LAUNCH",
    budget_min: 100000,
    budget_max: 300000,
    currency: "INR",
    starts_on: "2026-10-12",
    ends_on: "2026-10-26",
    preferred_platforms: ["INSTAGRAM"],
    content_formats: ["INSTAGRAM_REEL"],
    requirements: {
      category: "food_and_cooking",
      target_age_min: 18,
      target_age_max: 35,
      geographies: ["Mumbai"],
      languages: ["en", "hi"],
      platforms: ["INSTAGRAM"],
      content_types: ["INSTAGRAM_REEL"],
      min_followers: 10000,
      max_rate_inr: 18000,
      preferred_categories: [],
      mandatory_constraints: ["Use #ad on every post"],
      exclusivity_days: 30,
      exclusivity_scope: "snack brands",
      physical_attendance: false,
      attendance_city: null,
      collaboration_model: "PAID",
      deliverables: [{ content_type: "INSTAGRAM_REEL", count: 1 }, { content_type: "INSTAGRAM_STORY", count: 2 }],
      confirmed_at: "2026-10-01T10:00:00Z",
    },
    extraction: [],
    parser_version: "brief-rules-0.3",
    parsed_at: "2026-10-01T09:00:00Z",
    confirmed_at: "2026-10-01T10:00:00Z",
    is_discoverable: true,
    discovery_policy: { mode: "ADJACENT", enable_fairness_rerank: true, novelty_weight: 0.2, diversity_lambda: 0.1 },
    competitor_policies: [],
    discovery_running: false,
    published_at: "2026-10-02T10:00:00Z",
    updated_at: "2026-10-02T10:00:00Z",
    ...overrides,
  }) as Campaign;

const summary = (overrides: Partial<CampaignSummary> = {}): CampaignSummary => ({
  id: "c1",
  title: "Millet Munchies — Diwali",
  product_name: "Millet Munchies",
  product_id: "p1",
  status: CampaignStatus.Published,
  step: CampaignStep.Shortlist,
  starts_on: "2026-10-12",
  ends_on: "2026-10-26",
  budget_max: 300000,
  matched: 200,
  invited: 6,
  signed: 2,
  committed_spend_inr: 51500,
  discovery_running: false,
  updated_at: "2026-10-02T10:00:00Z",
  ...overrides,
});

function Where() {
  return <span data-testid="where">{useLocation().pathname}</span>;
}

function at(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        <Route path="/dashboard/campaigns" element={<CampaignsPage />} />
        <Route path="/dashboard/campaigns/:id" element={<CampaignDetailPage />} />
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.stubEnv("VITE_MATCHING_V2_ENABLED", "true");
  useAuthStore.setState({
    user: { id: "u1", email: "aarav@aurumfoods.in", roles: ["BRAND"], is_active: true },
    activeRole: "BRAND",
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  useAuthStore.setState({ user: null, activeRole: null });
});

describe("Campaign page (brand)", () => {
  it("shows a live campaign's terms, numbers and the way to change it", async () => {
    vi.spyOn(campaignService, "get").mockResolvedValue(response(campaign()));
    vi.spyOn(campaignService, "listMine").mockResolvedValue(response([summary()]));
    at("/dashboard/campaigns/c1");
    expect(await screen.findByRole("heading", { name: /Millet Munchies — Diwali/ })).toBeInTheDocument();
    expect(screen.getByText("Live")).toBeInTheDocument();
    expect(screen.getByText(/Millet Munchies · 12–26 Oct · Product launch/)).toBeInTheDocument();
    // The D06 numbers.
    expect(await screen.findByText("200")).toBeInTheDocument();
    expect(screen.getByText("Signed")).toBeInTheDocument();
    // What it asks, as confirmed on D08.
    expect(screen.getByText("1 × Instagram Reel, 2 × Instagram Story")).toBeInTheDocument();
    expect(screen.getByText("Use #ad on every post")).toBeInTheDocument();
    expect(screen.getByText("30 days · snack brands")).toBeInTheDocument();
    // The per-creator cap, in rupees.
    expect(screen.getByText("Max per creator").nextElementSibling).toHaveTextContent("₹18,000");
    expect(screen.getByText(/No health claims\./)).toBeInTheDocument();
    // Live: locked, no "Edit brief", one way to change it.
    expect(screen.getByText("Terms are locked")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Edit brief/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Duplicate to change/ })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /Ranked creators/ })[0]).toHaveAttribute(
      "href",
      "/dashboard/campaigns/c1/recommendations",
    );
    expect(screen.getByRole("link", { name: "Proposals for this campaign" })).toHaveAttribute(
      "href",
      "/dashboard/proposals?campaign=c1",
    );
  });

  it("duplicates into a draft and opens it on D08", async () => {
    vi.spyOn(campaignService, "get").mockResolvedValue(response(campaign()));
    vi.spyOn(campaignService, "listMine").mockResolvedValue(response([summary()]));
    const duplicate = vi.spyOn(campaignService, "duplicate").mockResolvedValue(
      response(campaign({ id: "c2", title: "Millet Munchies — Diwali (copy)", status: CampaignStatus.Parsed, step: CampaignStep.CheckBrief })),
    );
    at("/dashboard/campaigns/c1");
    await userEvent.click(await screen.findByRole("button", { name: /Duplicate to change/ }));
    expect(duplicate).toHaveBeenCalledWith(expect.anything(), "c1");
    expect(await screen.findByTestId("where")).toHaveTextContent("/dashboard/campaigns/c2/review");
  });

  it("closes a live campaign only after confirming", async () => {
    vi.spyOn(campaignService, "get").mockResolvedValue(response(campaign()));
    vi.spyOn(campaignService, "listMine").mockResolvedValue(response([summary()]));
    const close = vi.spyOn(campaignService, "close").mockResolvedValue(response(campaign({ status: CampaignStatus.Closed })));
    at("/dashboard/campaigns/c1");
    await userEvent.click(await screen.findByRole("button", { name: "Actions for Millet Munchies — Diwali" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Close campaign" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/Proposals and collaborations already under way carry on/)).toBeInTheDocument();
    expect(close).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Close campaign" }));
    expect(close).toHaveBeenCalledWith(expect.anything(), "c1");
  });

  it("lets a draft be edited and shows no numbers yet", async () => {
    vi.spyOn(campaignService, "get").mockResolvedValue(
      response(campaign({ status: CampaignStatus.Parsed, step: CampaignStep.CheckBrief, confirmed_at: null, published_at: null })),
    );
    vi.spyOn(campaignService, "listMine").mockResolvedValue(response([summary({ status: CampaignStatus.Parsed })]));
    at("/dashboard/campaigns/c1");
    expect(await screen.findByText("Not live yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Edit brief/ })).toHaveAttribute("href", "/dashboard/campaigns/c1/describe");
    expect(screen.queryByText("Matched")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Duplicate to change/ })).not.toBeInTheDocument();
  });
});

describe("Campaign page: cap, spend, ended campaigns, errors", () => {
  it("says there is no cap instead of leaving the row out", async () => {
    const base = campaign();
    vi.spyOn(campaignService, "get").mockResolvedValue(
      response(campaign({ currency: "USD", requirements: { ...base.requirements, max_rate_inr: null } })),
    );
    vi.spyOn(campaignService, "listMine").mockResolvedValue(response([summary()]));
    at("/dashboard/campaigns/c1");
    const label = await screen.findByText("Max per creator");
    expect(label.nextElementSibling).toHaveTextContent("No cap");
  });

  it("formats the cap in rupees whatever the campaign's currency", async () => {
    vi.spyOn(campaignService, "get").mockResolvedValue(response(campaign({ currency: "USD" })));
    vi.spyOn(campaignService, "listMine").mockResolvedValue(response([summary()]));
    at("/dashboard/campaigns/c1");
    expect((await screen.findByText("Max per creator")).nextElementSibling).toHaveTextContent("₹18,000");
  });

  it("shows a dash when nothing is spent yet, like D06", async () => {
    vi.spyOn(campaignService, "get").mockResolvedValue(response(campaign()));
    vi.spyOn(campaignService, "listMine").mockResolvedValue(response([summary({ committed_spend_inr: 0 })]));
    at("/dashboard/campaigns/c1");
    const usedOf = await screen.findByText(/used of/);
    expect(usedOf.previousElementSibling).toHaveTextContent(/^—$/);
  });

  it("offers a closed campaign as a new campaign and its results", async () => {
    vi.spyOn(campaignService, "get").mockResolvedValue(response(campaign({ status: CampaignStatus.Closed })));
    vi.spyOn(campaignService, "listMine").mockResolvedValue(
      response([summary({ status: CampaignStatus.Closed })]),
    );
    at("/dashboard/campaigns/c1");
    expect(await screen.findByRole("button", { name: /Duplicate as a new campaign/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Duplicate to change/ })).not.toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Results" })[0]).toHaveAttribute("href", "/dashboard/campaigns/c1/results");
  });

  it("archives an ended campaign only after confirming, in the archive's own words", async () => {
    vi.spyOn(campaignService, "get").mockResolvedValue(response(campaign({ status: CampaignStatus.Closed })));
    vi.spyOn(campaignService, "listMine").mockResolvedValue(response([summary({ status: CampaignStatus.Closed })]));
    const archive = vi
      .spyOn(campaignService, "archive")
      .mockResolvedValue(response(campaign({ status: CampaignStatus.Archived })));
    at("/dashboard/campaigns/c1");
    await userEvent.click(await screen.findByRole("button", { name: "Actions for Millet Munchies — Diwali" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Archive" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText("Archive “Millet Munchies — Diwali”?")).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Close campaign" })).not.toBeInTheDocument();
    expect(archive).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Archive" }));
    expect(archive).toHaveBeenCalledWith(expect.anything(), "c1");
  });

  it("shows the shared error screen when the campaign can't be loaded", async () => {
    vi.spyOn(campaignService, "get").mockRejectedValue(new Error("Campaign not found."));
    vi.spyOn(campaignService, "listMine").mockResolvedValue(response([]));
    at("/dashboard/campaigns/c1");
    expect(await screen.findByText("We couldn't open this campaign")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Try again/ })).toBeInTheDocument();
  });
});

describe("D06 campaigns list", () => {
  it("opens a live campaign on its page and results for a closed one", () => {
    expect(campaignAction({ id: "c1", status: CampaignStatus.Published, step: CampaignStep.Shortlist }).path).toBe(
      "/dashboard/campaigns/c1",
    );
    expect(campaignAction({ id: "c1", status: CampaignStatus.Closed, step: CampaignStep.Shortlist }).path).toBe(
      "/dashboard/campaigns/c1/results",
    );
  });

  it("keeps archived campaigns off All and links names to the campaign page", async () => {
    vi.spyOn(campaignService, "listMine").mockResolvedValue(
      response([
        summary(),
        summary({ id: "c9", title: "Jowar relaunch", status: CampaignStatus.Archived }),
      ]),
    );
    at("/dashboard/campaigns");
    expect(await screen.findByRole("link", { name: "Millet Munchies — Diwali" })).toHaveAttribute(
      "href",
      "/dashboard/campaigns/c1",
    );
    expect(screen.queryByText("Jowar relaunch")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: /Closed/ }));
    expect(await screen.findByText("Jowar relaunch")).toBeInTheDocument();
  });
});
