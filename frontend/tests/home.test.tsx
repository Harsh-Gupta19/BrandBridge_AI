import { render, screen } from "@testing-library/react";
import type { AxiosResponse } from "axios";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "@/features/auth/authStore";
import { HomePage } from "@/pages/dashboard/home/HomePage";
import { brandService } from "@/services/Brands/brandService";
import type { BrandProfile } from "@/services/Brands/types";
import { campaignService } from "@/services/Campaigns/campaignService";
import { CampaignStatus, CampaignStep, type CampaignSummary } from "@/services/Campaigns/types";
import { creatorService } from "@/services/Creators/creatorService";
import {
  type CreatorProfile,
  CreatorProfileStatus,
  CreatorSetupSection,
  CreatorSetupStep,
  SectionStatus,
} from "@/services/Creators/types";

import { brandFixture } from "./fixtures/brandProfile";
import { accountFixture, profileFixture } from "./fixtures/creatorProfile";

function signInAs(roles: ("CREATOR" | "BRAND")[]) {
  useAuthStore.getState().signIn({
    user: { id: "1", email: "priya.nair@example.com", roles, is_active: true },
    tokens: { access_token: "t", token_type: "bearer", expires_in: 1800 },
  });
}

function mockProfile(profile: CreatorProfile | null) {
  return vi.spyOn(creatorService, "getMine").mockResolvedValue({
    data: profile,
    status: profile ? 200 : 404,
  } as AxiosResponse<CreatorProfile | null>);
}

function mockBrand(profile: BrandProfile | null) {
  return vi.spyOn(brandService, "getMine").mockResolvedValue({
    data: profile,
    status: profile ? 200 : 404,
  } as AxiosResponse<BrandProfile | null>);
}

function renderHome() {
  return render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <HomePage />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  useAuthStore.getState().clearSession();
});

describe("HomePage (setup hub)", () => {
  it("shows both profiles to someone with both roles, creator not started", async () => {
    signInAs(["CREATOR", "BRAND"]);
    const getMine = mockProfile(null);
    const getBrand = mockBrand(null);
    renderHome();

    expect(
      screen.getByRole("heading", { name: "Two profiles, set up in any order" }),
    ).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /Start creator setup/ })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /Start brand setup/ })).toBeInTheDocument();
    expect(getMine).toHaveBeenCalledTimes(1);
    expect(getBrand).toHaveBeenCalledTimes(1);
  });

  it("marks the next section of an unfinished creator profile", async () => {
    signInAs(["CREATOR"]);
    mockProfile(
      profileFixture({
        social_accounts: [accountFixture()],
        setup_step: CreatorSetupStep.RatesAvailability,
        completeness: {
          score: 0.5,
          publish_threshold: 0.6,
          sections: [
            { section: CreatorSetupSection.Connect, status: SectionStatus.Done, weight: 0.2 },
            { section: CreatorSetupSection.Profile, status: SectionStatus.Done, weight: 0.3 },
            { section: CreatorSetupSection.Rates, status: SectionStatus.NotStarted, weight: 0.3 },
            { section: CreatorSetupSection.Values, status: SectionStatus.NotStarted, weight: 0.2 },
          ],
        },
      }),
    );
    renderHome();

    expect(
      await screen.findByRole("button", { name: /Continue creator setup/ }),
    ).toBeInTheDocument();
    expect(screen.getByText("50%")).toBeInTheDocument();
    const next = screen.getByText("Next").closest("a");
    expect(next).toHaveAttribute("href", "/dashboard/setup/creator/rates");
    expect(screen.queryByRole("button", { name: /Start brand setup/ })).not.toBeInTheDocument();
  });

  it("offers a review once the creator profile is published", async () => {
    signInAs(["CREATOR"]);
    mockProfile(profileFixture({ status: CreatorProfileStatus.Published }));
    renderHome();

    expect(await screen.findByRole("button", { name: /Review your profile/ })).toBeInTheDocument();
    expect(screen.getByText("Published")).toBeInTheDocument();
  });

  it("resumes an unfinished brand profile at its next step", async () => {
    signInAs(["BRAND"]);
    mockBrand(brandFixture());
    renderHome();

    expect(await screen.findByRole("button", { name: /Continue brand setup/ })).toBeInTheDocument();
    expect(screen.getByText("Aurum Foods — brand profile")).toBeInTheDocument();
    expect(screen.getByText("15%")).toBeInTheDocument();
    const next = screen.getByText("Next").closest("a");
    expect(next).toHaveAttribute("href", "/dashboard/setup/brand/company");
  });
});

const daysAgo = (days: number) => new Date(Date.now() - days * 24 * 60 * 60 * 1000).toISOString();

function campaignFixture(overrides: Partial<CampaignSummary>): CampaignSummary {
  return {
    id: "c-1",
    title: "Millet Munchies — Diwali",
    product_name: "Aurum Gifting Box",
    product_id: null,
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
    updated_at: daysAgo(1),
    ...overrides,
  };
}

function mockCampaigns(rows: CampaignSummary[]) {
  return vi.spyOn(campaignService, "listMine").mockResolvedValue({
    data: rows,
    status: 200,
  } as AxiosResponse<CampaignSummary[]>);
}

const completeBrand = () =>
  brandFixture({ completeness: { ...brandFixture().completeness, score: 0.85 } });

describe("HomePage (D05 brand home)", () => {
  it("shows the dashboard to a brand at least 60 % complete", async () => {
    signInAs(["BRAND"]);
    mockBrand(completeBrand());
    mockCampaigns([
      campaignFixture({}),
      campaignFixture({
        id: "c-2",
        title: "Jowar relaunch",
        product_name: "Jowar Puffs",
        status: CampaignStatus.Parsed,
        step: CampaignStep.CheckBrief,
        starts_on: null,
        ends_on: null,
        matched: 0,
        invited: 0,
        signed: 0,
        committed_spend_inr: 0,
        updated_at: daysAgo(6),
      }),
    ]);
    renderHome();

    expect(await screen.findByRole("heading", { name: "Aurum Foods" })).toBeInTheDocument();
    expect(screen.getByText("Live campaigns")).toBeInTheDocument();
    expect(await screen.findByText(/has been in draft for 6 days/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Check and confirm" })).toHaveAttribute(
      "href",
      "/dashboard/campaigns/c-2/review",
    );
    expect(screen.getByRole("link", { name: "Jowar relaunch" })).toBeInTheDocument();
    expect(screen.getByText("₹2,48,500")).toBeInTheDocument();
    expect(screen.getByText("33%")).toBeInTheDocument();
    expect(screen.getByText("You're all caught up.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Continue brand setup/ })).not.toBeInTheDocument();
  });

  it("offers a first campaign when there are none", async () => {
    signInAs(["BRAND"]);
    mockBrand(completeBrand());
    mockCampaigns([]);
    renderHome();

    expect(await screen.findByText("No campaigns yet")).toBeInTheDocument();
    expect(screen.queryByText("Needs attention")).not.toBeInTheDocument();
  });

  it("keeps the checklist for a brand below 60 %", async () => {
    signInAs(["BRAND"]);
    mockBrand(brandFixture());
    const list = mockCampaigns([]);
    renderHome();

    expect(await screen.findByRole("button", { name: /Continue brand setup/ })).toBeInTheDocument();
    expect(list).not.toHaveBeenCalled();
  });
});
