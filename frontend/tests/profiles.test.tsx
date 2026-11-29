import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { AxiosResponse } from "axios";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { paths } from "@/app/paths";
import { useAuthStore } from "@/features/auth/authStore";
import { discoverableSaveStep } from "@/features/creators/setup/setupFlow";
import { contentSuggestion } from "@/features/creators/setup/suggestions";
import { UserProfilePage } from "@/pages/dashboard/profile/UserProfilePage";
import { brandService } from "@/services/Brands/brandService";
import {
  type BrandProfile,
  BrandProfileStatus,
  BrandProductStatus,
  DocumentIngestStatus,
} from "@/services/Brands/types";
import { campaignService } from "@/services/Campaigns/campaignService";
import { creatorService } from "@/services/Creators/creatorService";
import {
  ContentAnalysisStatus,
  type CreatorProfile,
  CreatorProfileStatus,
  CreatorSetupStep,
} from "@/services/Creators/types";
import type { CreatorContentAnalysis } from "@/types/creatorAnalysis";

import { brandFixture } from "./fixtures/brandProfile";
import { accountFixture, profileFixture } from "./fixtures/creatorProfile";

const ALL_STEPS = [
  CreatorSetupStep.ConnectAccounts,
  CreatorSetupStep.FirstSync,
  CreatorSetupStep.Basics,
  CreatorSetupStep.Content,
  CreatorSetupStep.RatesAvailability,
  CreatorSetupStep.Values,
  CreatorSetupStep.Review,
];

function publishedCreator(overrides: Partial<CreatorProfile> = {}) {
  return profileFixture({
    status: CreatorProfileStatus.Published,
    setup_step: CreatorSetupStep.Review,
    completed_steps: ALL_STEPS,
    completeness: { score: 1, publish_threshold: 0.6, sections: [] },
    social_accounts: [accountFixture()],
    is_discoverable: true,
    published_at: "2026-11-20T09:00:00Z",
    ...overrides,
  });
}

function ok<T>(data: T) {
  return { data, status: 200 } as AxiosResponse<T>;
}

function signInAs(role: "CREATOR" | "BRAND") {
  useAuthStore.getState().signIn({
    user: { id: "u", email: "priya@example.com", roles: ["CREATOR", "BRAND"], is_active: true },
    tokens: { access_token: "t", token_type: "bearer", expires_in: 1800 },
  });
  useAuthStore.getState().setActiveRole(role);
}

function renderProfile() {
  return render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <UserProfilePage />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.stubEnv("VITE_CONTENT_ANALYSIS_ENABLED", "false");
  vi.stubEnv("VITE_RAG_ENABLED", "true");
  vi.spyOn(campaignService, "listMine").mockResolvedValue(ok([]));
});
afterEach(() => {
  vi.unstubAllEnvs();
  useAuthStore.getState().clearSession();
});

// ---- Pure helpers ----------------------------------------------------------------------------

describe("discoverableSaveStep (B13)", () => {
  it("picks a step already done whose next step is not past the current one", () => {
    expect(discoverableSaveStep(publishedCreator())).toBe(CreatorSetupStep.ConnectAccounts);
    const midway = profileFixture({
      setup_step: CreatorSetupStep.Basics,
      completed_steps: [CreatorSetupStep.ConnectAccounts, CreatorSetupStep.FirstSync],
      social_accounts: [accountFixture()],
    });
    expect(discoverableSaveStep(midway)).toBe(CreatorSetupStep.ConnectAccounts);
  });

  it("is null when no such step exists (the switch is read-only)", () => {
    expect(discoverableSaveStep(profileFixture({ completed_steps: [] }))).toBeNull();
    // Saving Connect accounts would move a creator still on it to First sync.
    expect(
      discoverableSaveStep(
        profileFixture({
          setup_step: CreatorSetupStep.ConnectAccounts,
          completed_steps: [CreatorSetupStep.ConnectAccounts],
          social_accounts: [accountFixture()],
        }),
      ),
    ).toBeNull();
  });
});

describe("contentSuggestion (B04)", () => {
  const legacy = profileFixture().content_analysis;
  const models = (overrides: Partial<CreatorContentAnalysis> = {}): CreatorContentAnalysis => ({
    creator_id: "c",
    status: "ready",
    is_stale: false,
    stale_reasons: [],
    usable_for_matching: true,
    models: [],
    run: null,
    summary: {
      posts: { total: 30, completed: 28, gated: 2, failed: 0, pending: 0 },
      category_shares: {},
      content_areas: ["food_and_cooking", "fitness", "health_and_wellness", "travel", "beauty"],
      subcategory_shares: {},
      top_subject_tags: [{ id: "millets", share: 0.3 }, { id: "healthy_snacks", share: 0.2 }],
      language_shares: {},
      commercial_shares: {},
      sponsored_share: null,
      human_corrected: 0,
      sufficient_support: true,
      computed_at: "2026-11-21T10:00:00Z",
    },
    ...overrides,
  });

  it("uses the Output01 summary when ready: areas as categories (max 4), top tags as topics", () => {
    expect(contentSuggestion(models(), legacy, { millets: "Millets" })).toEqual({
      source: "models",
      categories: ["food_and_cooking", "fitness", "health_and_wellness", "travel"],
      topics: ["millets", "healthy snacks"],
    });
  });

  it("falls back to the older analysis, and offers nothing when neither has anything", () => {
    const ready = {
      ...legacy,
      status: ContentAnalysisStatus.Ready,
      suggested_categories: ["food_and_cooking"],
      suggested_topics: ["millets"],
    };
    expect(contentSuggestion(models({ status: "stale" }), ready)?.source).toBe("legacy");
    expect(contentSuggestion(null, ready)).toMatchObject({ source: "legacy", topics: ["millets"] });
    expect(contentSuggestion(null, legacy)).toBeNull();
  });
});

// ---- /dashboard/profile by role -----------------------------------------------------------------

describe("B13 My profile (creator)", () => {
  it("is what a creator sees at /dashboard/profile", async () => {
    signInAs("CREATOR");
    vi.spyOn(creatorService, "getMine").mockResolvedValue(ok(publishedCreator()));
    const brand = vi.spyOn(brandService, "getMine");
    renderProfile();
    expect(await screen.findByRole("heading", { name: "My profile", level: 1 })).toBeInTheDocument();
    expect(screen.getByText("Published")).toBeInTheDocument();
    expect(brand).not.toHaveBeenCalled();
    // Section tabs lead to their setup steps; Content insights arrives in Phase 4.
    const tabs = within(screen.getByRole("navigation", { name: "Profile sections" }));
    expect(tabs.getByRole("link", { name: "Accounts" })).toHaveAttribute("href", paths.dashboard.creatorSetup.accounts);
    expect(tabs.getByRole("link", { name: "Values" })).toHaveAttribute("href", paths.dashboard.creatorSetup.values);
    expect(tabs.queryByRole("link", { name: "Content insights" })).not.toBeInTheDocument();
    // Cards with Edit links to their steps.
    expect(screen.getByRole("link", { name: "Edit · About you" })).toHaveAttribute("href", paths.dashboard.creatorSetup.basics);
    expect(screen.getByRole("link", { name: "Edit · What you create" })).toHaveAttribute("href", paths.dashboard.creatorSetup.content);
    expect(screen.getByRole("link", { name: "Reconnect" })).toBeInTheDocument();
    expect(screen.queryByText("Finish your profile")).not.toBeInTheDocument();
  });

  it("switches Discoverable with a step already done, so setup progress doesn't move", async () => {
    signInAs("CREATOR");
    const profile = publishedCreator();
    vi.spyOn(creatorService, "getMine").mockResolvedValue(ok(profile));
    const update = vi
      .spyOn(creatorService, "update")
      .mockResolvedValue(ok({ ...profile, is_discoverable: false }));
    renderProfile();
    const toggle = await screen.findByRole("switch");
    expect(toggle).toBeChecked();
    expect(toggle).toBeEnabled();
    await userEvent.click(toggle);
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith(expect.any(AbortSignal), profile.id, {
        setup_step: CreatorSetupStep.ConnectAccounts,
        profile: { is_discoverable: false },
      }),
    );
  });

  it("hides Discoverable until published, and shows the finish banner under 60 %", async () => {
    signInAs("CREATOR");
    vi.spyOn(creatorService, "getMine").mockResolvedValue(ok(profileFixture()));
    renderProfile();
    expect(await screen.findByText("Finish your profile")).toBeInTheDocument();
    expect(screen.getByText("Publishing needs 60%. You're at 20%.")).toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.getByText("No accounts connected yet.")).toBeInTheDocument();
  });

  it("hides the content insights card with content analysis off", async () => {
    signInAs("CREATOR");
    vi.spyOn(creatorService, "getMine").mockResolvedValue(ok(publishedCreator()));
    const analysis = vi.spyOn(creatorService, "getAnalysis");
    renderProfile();
    await screen.findByRole("heading", { name: "My profile", level: 1 });
    expect(screen.queryByRole("heading", { name: "Content insights" })).not.toBeInTheDocument();
    expect(analysis).not.toHaveBeenCalled();
  });
});

describe("D11 Brand profile (owner view)", () => {
  function publishedBrand(overrides: Partial<BrandProfile> = {}) {
    return brandFixture({
      id: "b-1",
      brand_name: "Aurum Foods",
      status: BrandProfileStatus.Published,
      completeness: { score: 0.92, publish_threshold: 0.6, sections: brandFixture().completeness.sections },
      is_discoverable: true,
      products: [
        { id: "p1", name: "Millet Munchies", category: null, description: null, price_inr: 120,
          status: BrandProductStatus.Active, retired_at: null },
        { id: "p2", name: "Old chips", category: null, description: null, price_inr: 50,
          status: BrandProductStatus.Retired, retired_at: "2026-10-01T00:00:00Z" },
      ],
      documents: [
        { id: "d1", filename: "a.pdf", document_type: "GUIDELINE", page_count: 4,
          ingest_status: DocumentIngestStatus.Ready, sections: 3, error: null, created_at: "2026-11-01T00:00:00Z" },
        { id: "d2", filename: "b.pdf", document_type: "PRODUCT_SHEET", page_count: 2,
          ingest_status: DocumentIngestStatus.Processing, sections: null, error: null, created_at: "2026-11-02T00:00:00Z" },
      ],
      ...overrides,
    });
  }

  it("is what a brand sees at /dashboard/profile, with Edit links and the creator preview", async () => {
    signInAs("BRAND");
    vi.spyOn(brandService, "getMine").mockResolvedValue(ok(publishedBrand()));
    const creator = vi.spyOn(creatorService, "getMine");
    renderProfile();
    expect(await screen.findByRole("heading", { name: "Aurum Foods", level: 1 })).toBeInTheDocument();
    expect(creator).not.toHaveBeenCalled();
    expect(screen.getByRole("link", { name: "Preview as a creator" })).toHaveAttribute(
      "href",
      paths.dashboard.brandPublic("b-1"),
    );
    expect(screen.getByRole("link", { name: "Edit company" })).toHaveAttribute("href", paths.dashboard.brandSetup.company);
    expect(screen.getByRole("link", { name: "Edit products" })).toHaveAttribute("href", paths.dashboard.brandSetup.products);
    expect(screen.getByRole("link", { name: "Edit accounts" })).toHaveAttribute("href", paths.dashboard.brandSetup.accounts);
    // Retired products are not listed.
    expect(screen.getByText("Millet Munchies")).toBeInTheDocument();
    expect(screen.queryByText("Old chips")).not.toBeInTheDocument();
    expect(screen.getByText("1 ready · 1 being read · 0 failed")).toBeInTheDocument();
  });

  it("shows Discoverable read-only (the brand update doesn't accept it)", async () => {
    signInAs("BRAND");
    vi.spyOn(brandService, "getMine").mockResolvedValue(ok(publishedBrand()));
    const update = vi.spyOn(brandService, "update");
    renderProfile();
    const toggle = await screen.findByRole("switch", { name: "Discoverable" });
    expect(toggle).toBeChecked();
    expect(toggle).toBeDisabled();
    expect(screen.getByText(/can't be changed here yet/)).toBeInTheDocument();
    expect(update).not.toHaveBeenCalled();
  });

  it("unpublished: no preview link, no switch, a finish banner below 60 %", async () => {
    signInAs("BRAND");
    vi.spyOn(brandService, "getMine").mockResolvedValue(ok(brandFixture({ brand_name: "Draft Co" })));
    renderProfile();
    expect(await screen.findByRole("heading", { name: "Draft Co", level: 1 })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Preview as a creator" })).not.toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.getByText(/Creators can't see you yet/)).toBeInTheDocument();
    expect(screen.getByText("Finish your brand profile")).toBeInTheDocument();
  });

  it("hides the documents card with RAG off", async () => {
    vi.stubEnv("VITE_RAG_ENABLED", "false");
    signInAs("BRAND");
    vi.spyOn(brandService, "getMine").mockResolvedValue(ok(publishedBrand()));
    renderProfile();
    await screen.findByRole("heading", { name: "Aurum Foods", level: 1 });
    expect(screen.queryByText("Guidelines and documents")).not.toBeInTheDocument();
  });
});
