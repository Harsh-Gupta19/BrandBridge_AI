import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { AxiosResponse } from "axios";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { paths } from "@/app/paths";
import { useAuthStore } from "@/features/auth/authStore";
import { ContentInsightsPage } from "@/pages/dashboard/profile/content/ContentInsightsPage";
import { CreatorProfilePage } from "@/pages/dashboard/profile/creator/CreatorProfilePage";
import { creatorService } from "@/services/Creators/creatorService";
import { CreatorProfileStatus, CreatorSetupStep } from "@/services/Creators/types";
import { taxonomyService } from "@/services/Taxonomy/taxonomyService";
import type { ContentInsights, InsightPost, InsightPostsPage } from "@/types/contentInsights";
import type { CreatorContentAnalysis } from "@/types/creatorAnalysis";
import type { Taxonomy, TaxonomyKind } from "@/types/taxonomy";

import { accountFixture, profileFixture } from "./fixtures/creatorProfile";

const term = (kind: TaxonomyKind, term_id: string, name: string, parent_id: string | null = null) => ({
  kind, term_id, name, parent_id, definition: null, iso_codes: [], selectable: true, sort_order: 0,
});
const taxonomy: Taxonomy = {
  taxonomy_version: "1.1-draft",
  terms: [
    term("category", "food_and_cooking", "Food & cooking"),
    term("category", "health_and_wellness", "Health & wellness"),
    term("category", "unclear", "Unclear"),
    term("subcategory", "food_and_cooking__recipes", "Recipes", "food_and_cooking"),
    term("language", "english", "English"),
    term("intent", "teach", "Teach"),
    term("editorial_format", "tutorial_and_how_to", "Tutorial & how-to"),
    term("editorial_format", "tips_and_hacks", "Tips & hacks"),
    term("commercial_intent", "organic", "Organic"),
    term("commercial_intent", "brand_sponsored", "Brand-sponsored"),
  ],
};

const insights = (overrides: Partial<ContentInsights> = {}): ContentInsights => ({
  creator_id: "c-1",
  status: "ready",
  stale_reasons: [],
  models: [{ output_type: "OUTPUT01", model_version_id: "m1", model_version: "x", status: "candidate" }],
  usable_for_matching: false,
  posts_read: 38,
  posts_total: 42,
  posts_gated: 4,
  areas_count: 1,
  paid_share: 0.19,
  paid_shares: { brand_sponsored: 0.12, self_promotion: 0.07 },
  fixes: 1,
  areas: [{ category: "food_and_cooking", share: 0.42, posts: 16,
            top_subcategories: ["food_and_cooking__recipes"], example_item_ids: ["p1"] }],
  ...overrides,
});

const post = (overrides: Partial<InsightPost> = {}): InsightPost => ({
  item_id: "p1",
  platform: "INSTAGRAM",
  caption_excerpt: "3-ingredient ragi laddoo, no sugar",
  published_at: "2026-11-01T10:00:00Z",
  url: "https://instagram.com/p/x",
  topic: { category: "food_and_cooking", subcategory: "food_and_cooking__recipes", score: 0.91, source: "MODEL" },
  language: "english",
  paid: { value: "organic", rule_decided: false },
  fixed: false,
  intent: "teach",
  formats: ["tutorial_and_how_to", "tips_and_hacks"],
  ...overrides,
});

const page = (items: InsightPost[]): InsightPostsPage => ({
  items, total: items.length, counts: { all: 42, cant_tell: 4, paid: 8, fixed: 1 },
  hidden_failed: 2, hidden_pending: 0,
});

function ok<T>(data: T) {
  return { data, status: 200 } as AxiosResponse<T>;
}

function renderInsights() {
  return render(
    <MemoryRouter initialEntries={[paths.dashboard.profileContent]}
      future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        <Route path={paths.dashboard.profileContent} element={<ContentInsightsPage />} />
        <Route path={paths.dashboard.profile} element={<p>my profile page</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.stubEnv("VITE_CONTENT_ANALYSIS_ENABLED", "true");
  vi.spyOn(taxonomyService, "get").mockResolvedValue(ok(taxonomy));
});
afterEach(() => {
  vi.unstubAllEnvs();
  useAuthStore.getState().clearSession();
});

describe("B17 Content insights", () => {
  it("is hidden with content analysis off (back to My profile, nothing loaded)", () => {
    vi.stubEnv("VITE_CONTENT_ANALYSIS_ENABLED", "false");
    const get = vi.spyOn(creatorService, "getInsights");
    renderInsights();
    expect(screen.getByText("my profile page")).toBeInTheDocument();
    expect(get).not.toHaveBeenCalled();
  });

  it("shows the stat tiles, the area cards and the posts table", async () => {
    vi.spyOn(creatorService, "getInsights").mockResolvedValue(ok(insights()));
    vi.spyOn(creatorService, "getInsightPosts").mockResolvedValue(ok(page([
      post(),
      post({ item_id: "p2", caption_excerpt: "Morning ☀️", topic: { category: null, subcategory: null, score: null, source: "GATED" } }),
      post({ item_id: "p3", caption_excerpt: "My go-to protein bars #ad",
             paid: { value: "brand_sponsored", rule_decided: true } }),
      post({ item_id: "p4", caption_excerpt: "Jowar dosa", fixed: true,
             topic: { category: "food_and_cooking", subcategory: null, score: null, source: "CREATOR" } }),
    ])));
    renderInsights();
    expect(await screen.findByRole("heading", { name: "Content insights", level: 1 })).toBeInTheDocument();
    expect(screen.getByText("38 / 42")).toBeInTheDocument();
    expect(screen.getByText("4 too short to tell")).toBeInTheDocument();
    expect(screen.getByText("19%")).toBeInTheDocument();
    // The Paid tile splits the share as in v9.
    expect(screen.getByText("12% sponsored · 7% self-promotion")).toBeInTheDocument();
    expect(screen.getByText("Preview · models under review")).toBeInTheDocument();
    expect(screen.getByText("16 posts · Recipes")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Example post 1" })).toHaveAttribute("href", "#post-p1");
    const table = await screen.findByRole("table");
    expect(within(table).getByText("Can't tell")).toBeInTheDocument();
    // Intent and editorial formats, per post (several formats are joined; no result shows a dash).
    expect(within(table).getByRole("columnheader", { name: "Intent" })).toBeInTheDocument();
    expect(within(table).getByRole("columnheader", { name: "Format" })).toBeInTheDocument();
    expect(within(table).getAllByText("Teach").length).toBeGreaterThan(0);
    expect(within(table).getAllByText("Tutorial & how-to, Tips & hacks").length).toBeGreaterThan(0);
    expect(within(table).getByText("rule")).toBeInTheDocument();
    expect(within(table).getByText("your fix")).toBeInTheDocument();
    expect(within(table).getAllByText("Food & cooking").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "All 42" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("2 posts couldn't be read and aren't shown.")).toBeInTheDocument();
  });

  it("filters the table: Can't tell · Paid · Fixed", async () => {
    vi.spyOn(creatorService, "getInsights").mockResolvedValue(ok(insights()));
    const list = vi.spyOn(creatorService, "getInsightPosts").mockResolvedValue(ok(page([post()])));
    renderInsights();
    for (const [label, filter] of [["Can't tell 4", "cant_tell"], ["Paid 8", "paid"], ["Fixed 1", "fixed"]]) {
      await userEvent.click(await screen.findByRole("button", { name: label }));
      await waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.any(AbortSignal), filter, 0, 20));
    }
  });

  it("stale: says why and Sync now asks for a run", async () => {
    vi.spyOn(creatorService, "getInsights").mockResolvedValue(
      ok(insights({ status: "stale", stale_reasons: ["correction_not_applied"] })),
    );
    vi.spyOn(creatorService, "getInsightPosts").mockResolvedValue(ok(page([])));
    const run = vi.spyOn(creatorService, "requestAnalysis").mockResolvedValue(
      ok({ creator_id: "c-1", status: "queued" as const, run: null }),
    );
    renderInsights();
    expect(await screen.findByText(/latest corrections are applied/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Sync now" }));
    expect(run).toHaveBeenCalledWith(expect.any(AbortSignal), "c-1");
  });

  it("Fix topic saves the post's category and refreshes the table and stats", async () => {
    const overview = vi.spyOn(creatorService, "getInsights").mockResolvedValue(ok(insights()));
    const list = vi.spyOn(creatorService, "getInsightPosts").mockResolvedValue(ok(page([post()])));
    const fix = vi.spyOn(creatorService, "fixTopic").mockResolvedValue(
      ok(post({ fixed: true, topic: { category: "food_and_cooking", subcategory: null, score: null, source: "CREATOR" } })),
    );
    renderInsights();
    await userEvent.click(await screen.findByRole("button", { name: "Fix topic" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Used next time we refresh your profile.")).toBeInTheDocument();
    // The post's current topic is pre-selected; saving it as is records the creator's choice.
    await userEvent.click(within(dialog).getByRole("button", { name: "Save fix" }));
    await waitFor(() =>
      expect(fix).toHaveBeenCalledWith(expect.any(AbortSignal), "p1", {
        category: "food_and_cooking",
        subcategory: "food_and_cooking__recipes",
      }),
    );
    await waitFor(() => expect(overview).toHaveBeenCalledTimes(2));
    expect(list.mock.calls.length).toBeGreaterThanOrEqual(2);
  });

  it("a gated post has no category pre-selected, so Save is disabled until one is picked", async () => {
    vi.spyOn(creatorService, "getInsights").mockResolvedValue(ok(insights()));
    vi.spyOn(creatorService, "getInsightPosts").mockResolvedValue(ok(page([
      post({ topic: { category: null, subcategory: null, score: null, source: "GATED" } }),
    ])));
    renderInsights();
    await userEvent.click(await screen.findByRole("button", { name: "Fix topic" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("button", { name: "Save fix" })).toBeDisabled();
  });
});

describe("links to B17", () => {
  it("B13 shows the Content insights tab and the card's Open content insights link", async () => {
    useAuthStore.getState().signIn({
      user: { id: "u", email: "c@example.com", roles: ["CREATOR"], is_active: true },
      tokens: { access_token: "t", token_type: "bearer", expires_in: 1800 },
    });
    vi.spyOn(creatorService, "getMine").mockResolvedValue(ok(profileFixture({
      status: CreatorProfileStatus.Published,
      setup_step: CreatorSetupStep.Review,
      social_accounts: [accountFixture()],
    })));
    vi.spyOn(creatorService, "getAnalysis").mockResolvedValue(ok({
      creator_id: "c", status: "pending", is_stale: false, stale_reasons: [], usable_for_matching: false,
      models: [], summary: null, run: null,
    } as CreatorContentAnalysis));
    vi.spyOn(creatorService, "requestAnalysis").mockResolvedValue(
      ok({ creator_id: "c", status: "queued" as const, run: null }),
    );
    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <CreatorProfilePage />
      </MemoryRouter>,
    );
    const tabs = within(await screen.findByRole("navigation", { name: "Profile sections" }));
    expect(tabs.getByRole("link", { name: "Content insights" })).toHaveAttribute("href", paths.dashboard.profileContent);
    expect(await screen.findByRole("link", { name: "Open content insights" })).toHaveAttribute(
      "href",
      paths.dashboard.profileContent,
    );
  });
});
