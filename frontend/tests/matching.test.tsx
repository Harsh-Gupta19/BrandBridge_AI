import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AxiosError, AxiosHeaders, type AxiosResponse } from "axios";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { matchingRoutes } from "@/app/matchingRoutes";
import { useAuthStore } from "@/features/auth/authStore";
import { isMatchingV2Enabled } from "@/features/matching/flags";
import { priceLabel } from "@/features/matching/format";
import { BrandPublicPage } from "@/pages/dashboard/matching/BrandPublicPage";
import { CampaignExclusionsPage } from "@/pages/dashboard/matching/CampaignExclusionsPage";
import { CampaignRecommendationsPage } from "@/pages/dashboard/matching/CampaignRecommendationsPage";
import { MatchPage } from "@/pages/dashboard/matching/MatchPage";
import { OpportunitiesPage } from "@/pages/dashboard/search/OpportunitiesPage";
import { matchingService } from "@/services/Matching/matchingService";
import type {
  ExclusionPage,
  MatchDetail,
  OpportunitiesV2,
  RecommendationPage,
  ShortlistCheck,
} from "@/services/Matching/types";
import { searchService } from "@/services/Search/searchService";

function response<T>(data: T): AxiosResponse<T> {
  return { data, status: 200, statusText: "OK", headers: {}, config: { headers: new AxiosHeaders() } };
}

function failure(status = 500) {
  const error = new AxiosError("failed", "ERR_BAD_RESPONSE");
  error.response = {
    data: { detail: "Something went wrong" },
    status,
    statusText: "Error",
    headers: {},
    config: { headers: new AxiosHeaders() },
  };
  return error;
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

const row = (overrides: Partial<RecommendationPage["items"][number]> = {}) => ({
  campaign_id: "c1",
  creator_id: "k1",
  creator_name: "Priya Cooks",
  rank: 1,
  status: "eligible" as const,
  brand_side_score: 0.82,
  creator_side_score: 0.77,
  reciprocal_score: 0.79,
  gate: { state: "PASS" as const, badge: null },
  price: { band: "WITHIN_BUDGET" as const, ask: 8000, overrun_inr: 0, overrun_pct: 0 },
  coverage: { brand: 0.9, creator: 0.65 },
  reason: "Strongest: content fit (0.84)",
  review_reasons: [],
  info: [],
  verified: false,
  ...overrides,
});

const page = (overrides: Partial<RecommendationPage> = {}): RecommendationPage => ({
  campaign_id: "c1",
  status: "all",
  price_band: null,
  platform: null,
  total: 2,
  totals: { eligible: 1, review: 1, excluded: 3 },
  limit: 20,
  offset: 0,
  items: [
    row(),
    row({
      creator_id: "k2",
      creator_name: "Arjun Eats",
      rank: 2,
      status: "review",
      gate: { state: "BELOW", badge: "Unlikely to accept" },
      price: { band: "ABOVE_BUDGET", ask: 25000, overrun_inr: 5000, overrun_pct: 25 },
      reason: "Check budget: ask ₹25,000",
      review_reasons: [{ rule: "BUDGET", detail: "ask ₹25,000; budget ₹20,000" }],
      info: [{ rule: "GEOGRAPHY", type: "info", text: "Creator based outside the target area" }],
      verified: true,
    }),
  ],
  staleness: { stale: false, reasons: [], computed_at: "2026-11-25T10:00:00Z" },
  run_id: "run-1",
  ...overrides,
});

const feature = (name: string, value: number, weight: number, confidence = 1) => ({
  name,
  raw: value,
  value,
  weight,
  contribution: value * weight,
  confidence,
  evidence_ids: [],
  note: null,
});

const detail = (overrides: Partial<MatchDetail> = {}): MatchDetail => ({
  view: "brand",
  campaign_id: "c1",
  creator_id: "k1",
  rank: 2,
  status: "review",
  brand_side_score: 0.6,
  creator_side_score: 0.7,
  reciprocal_score: 0.646,
  components: {
    versions: {},
    brand: [feature("content_fit", 0.8, 0.5), feature("budget_fit", 0.4, 0.5)],
    creator: [feature("pay_fit", 1, 0.5), feature("values_fit", 0.5, 0.5, 0)],
    coverage: { brand: 1, creator: 0.5 },
    gate: { threshold: 0.5, state: "PASS", discover: null },
    price: { band: "ABOVE_BUDGET", ask: 25000, budget: 20000, limit: 41000, overrun_inr: 5000, overrun_pct: 25 },
    rules: { PASS: ["PLATFORM"], REVIEW: ["BUDGET"], FAIL: [], SKIPPED: ["COMPETITOR"] },
    content: { used: false, reason: "models not active" },
    info: [{ rule: "GEOGRAPHY", type: "info", text: "Creator based outside the target area" }],
  },
  evidence: [
    { id: "e1", kind: "ACCOUNT", label: "Instagram account", value_text: "verified", value_numeric: null, source: "oauth", source_table: "social_accounts" },
    { id: "e2", kind: "PRICE", label: "Ask against the budget", value_text: null, value_numeric: 25000, source: null, source_table: null },
  ],
  review_reasons: [{ rule: "BUDGET", detail: "ask ₹25,000; budget ₹20,000" }],
  content: "not_used_yet",
  neighbours: [{ rank: 1, campaign_id: "c1", creator_id: "k0", reciprocal_score: 0.7, deltas: { "brand.content_fit": -0.1 } }],
  verified: true,
  computed_at: null,
  creator_name: "Priya Cooks",
  terms: {
    campaign_title: "Millet launch",
    brand_id: "b1",
    brand_name: "Aurum",
    collaboration_model: "PAID",
    deliverables: [{ content_type: "INSTAGRAM_REEL", count: 2 }],
    content_types: ["INSTAGRAM_REEL"],
    starts_on: "2027-04-01",
    ends_on: "2027-04-15",
    payment_terms_days: 15,
    brand_page_published: true,
  },
  ...overrides,
});

beforeEach(() => vi.stubEnv("VITE_MATCHING_V2_ENABLED", "true"));
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  window.localStorage.clear(); // the shortlist is kept in the browser
});

describe("the flag", () => {
  it("off hides every new route; on adds them", () => {
    vi.stubEnv("VITE_MATCHING_V2_ENABLED", "false");
    expect(isMatchingV2Enabled()).toBe(false);
    expect(matchingRoutes()).toEqual([]);
    vi.stubEnv("VITE_MATCHING_V2_ENABLED", "true");
    const paths = JSON.stringify(matchingRoutes());
    for (const path of ["campaigns/:id/recommendations", "campaigns/:id/exclusions",
      "matches/:campaignId/:creatorId", "brands/:id"]) {
      expect(paths).toContain(path);
    }
  });

  it("off keeps today's Opportunities page", async () => {
    vi.stubEnv("VITE_MATCHING_V2_ENABLED", "false");
    const today = vi.spyOn(searchService, "opportunities").mockResolvedValue(
      response({ creator_name: "P", total: 0, as_of: "2026-11-25", eligible_count: 0, items: [],
        excluded: [], creator_gate_excluded: [] }),
    );
    const v2 = vi.spyOn(matchingService, "opportunities");
    open("/o", "/o", <OpportunitiesPage />);
    await waitFor(() => expect(today).toHaveBeenCalled());
    expect(v2).not.toHaveBeenCalled();
    expect(await screen.findByText("No campaign suggestions right now. Review your profile, rates and preferences, or check again later.")).toBeInTheDocument();
  });
});

describe("E01 recommended creators", () => {
  it("shows loading, then rows exactly as the API sent them", async () => {
    let resolve: (value: AxiosResponse<RecommendationPage>) => void = () => {};
    vi.spyOn(matchingService, "recommendations").mockReturnValue(
      new Promise((done) => (resolve = done)),
    );
    open("/c/c1", "/c/:id", <CampaignRecommendationsPage />);
    expect(screen.getByRole("status")).toBeInTheDocument(); // PageLoader
    resolve(response(page()));
    const first = (await screen.findByText("Priya Cooks")).closest("article") as HTMLElement;
    expect(within(first).getByText("79%")).toBeInTheDocument(); // Sr as stored
    expect(within(first).getByText("82%")).toBeInTheDocument(); // Sb: for you
    expect(within(first).getByText("₹8,000")).toBeInTheDocument();
    const second = screen.getByText("Arjun Eats").closest("article") as HTMLElement;
    expect(within(second).getByText("₹25,000")).toBeInTheDocument();
    expect(within(second).getByText("Verified")).toBeInTheDocument();
    expect(within(second).getByText("1 flag")).toBeInTheDocument();
    // REVIEW reason as a flag; INFO as plain information
    expect(within(second).getByText("Budget")).toBeInTheDocument();
    expect(within(second).getByText(/Why ranked 2nd/)).toBeInTheDocument();
    expect(within(second).getByLabelText("For information")).toHaveTextContent(
      "Creator based outside the target area",
    );
    expect(screen.getByRole("heading", { name: "2 creators, ranked" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "see who and why" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /See the 3 left out/ })).toBeInTheDocument();
    // Nobody shortlisted yet: nothing to invite.
    for (const invite of screen.getAllByRole("button", { name: /Invite selected \(0\)/ })) expect(invite).toBeDisabled();
    expect(screen.getAllByText(/a recommendation allowance, not permission to spend/).length).toBeGreaterThan(0);
  });

  it("numbers the listed creators 1, 2, 3… and keeps the full-run rank for reference", async () => {
    vi.spyOn(matchingService, "recommendations").mockResolvedValue(
      response(
        page({
          listed: { eligible: 2, review: 0 },
          items: [
            row({ rank: 1, position: 1 }),
            row({ creator_id: "k3", creator_name: "Meera Bakes", rank: 3, position: 2 }),
          ],
        }),
      ),
    );
    open("/c/c1", "/c/:id", <CampaignRecommendationsPage />);
    const second = (await screen.findByText("Meera Bakes")).closest("article") as HTMLElement;
    const shown = within(second).getByText("2");
    expect(shown).toHaveAttribute("title", "Rank 3 in the full run");
    expect(within(second).queryByText("3")).not.toBeInTheDocument();
    const first = screen.getByText("Priya Cooks").closest("article") as HTMLElement;
    expect(within(first).getByText("1")).not.toHaveAttribute("title");
  });

  it("a run with nobody eligible says so and points to the reasons, not 'not generated'", async () => {
    vi.spyOn(matchingService, "recommendations").mockResolvedValue(
      response(
        page({
          total: 0,
          items: [],
          totals: { eligible: 0, review: 152, excluded: 1230 },
          listed: { eligible: 0, review: 0 },
          staleness: { stale: false, reasons: [], computed_at: "2026-11-30T13:43:03Z" },
        }),
      ),
    );
    open("/c/c1", "/c/:id", <CampaignRecommendationsPage />);
    expect(await screen.findByRole("heading", { name: "0 creators, ranked" })).toBeInTheDocument();
    expect(screen.getByText(/No creator is eligible for this campaign yet\. 152 need your review and 1230 were left out/)).toBeInTheDocument();
    expect(screen.queryByText("No recommendations yet for this campaign.")).not.toBeInTheDocument();
    expect(screen.queryByText("No creators match these filters.")).not.toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "see who and why" }).length).toBeGreaterThan(0);
  });

  it("hides the Hide flagged filter when no flagged (review) creators are stored", async () => {
    vi.spyOn(matchingService, "recommendations").mockResolvedValue(
      response(page({ listed: { eligible: 2, review: 0 }, items: [row()] })),
    );
    const { unmount } = open("/c/c1", "/c/:id", <CampaignRecommendationsPage />);
    await screen.findByText("Priya Cooks");
    expect(screen.queryByRole("button", { name: "Hide flagged" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Verified only" })).toBeInTheDocument();
    unmount();
    // Stored review rows (older sets): the filter is there.
    vi.spyOn(matchingService, "recommendations").mockResolvedValue(
      response(page({ listed: { eligible: 1, review: 1 } })),
    );
    open("/c/c1", "/c/:id", <CampaignRecommendationsPage />);
    expect(await screen.findByRole("button", { name: "Hide flagged" })).toBeInTheDocument();
  });

  it("filters send the right query", async () => {
    const call = vi.spyOn(matchingService, "recommendations").mockResolvedValue(response(page()));
    open("/c/c1?flagged=hide&price=ABOVE_BUDGET&platform=YOUTUBE", "/c/:id", <CampaignRecommendationsPage />);
    await waitFor(() => expect(call).toHaveBeenCalled());
    expect(call.mock.calls[0].slice(1)).toEqual([
      "c1",
      { status: "eligible", price_band: "ABOVE_BUDGET", platform: "YOUTUBE", limit: 20, offset: 0 },
    ]);
  });

  it("shows the empty and the not-generated states, and Refresh generates", async () => {
    vi.spyOn(matchingService, "recommendations").mockResolvedValue(
      response(page({ items: [], total: 0, staleness: { stale: true, reasons: ["not_generated"], computed_at: null } })),
    );
    const generate = vi.spyOn(matchingService, "generate").mockResolvedValue(
      response({ campaign_id: "c1", run_id: "r", counts: { candidates: 0, eligible: 0, review: 0, excluded: 0, excluded_by_rule: {}, review_by_rule: {} }, first_page: null }),
    );
    open("/c/c1", "/c/:id", <CampaignRecommendationsPage />);
    expect(await screen.findByText("No creators match these filters.")).toBeInTheDocument();
    expect(screen.getByText("No recommendations yet for this campaign.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(generate).toHaveBeenCalledWith(expect.anything(), "c1");
  });

  it("shows an error", async () => {
    vi.spyOn(matchingService, "recommendations").mockRejectedValue(failure());
    open("/c/c1", "/c/:id", <CampaignRecommendationsPage />);
    expect(await screen.findByRole("button", { name: /try again/i })).toBeInTheDocument();
  });

  it("renders a failing shortlist total from the API", async () => {
    vi.spyOn(matchingService, "recommendations").mockResolvedValue(response(page()));
    const failing: ShortlistCheck = {
      campaign_id: "c1", band: "OVER_LIMIT", total_ask: 50000, budget: 20000, limit: 41000,
      overrun_inr: 30000, overrun_pct: 150, strict: false, unknown_creator_ids: [], note: "",
    };
    const check = vi.spyOn(matchingService, "shortlistCheck").mockResolvedValue(response(failing));
    open("/c/c1", "/c/:id", <CampaignRecommendationsPage />);
    await userEvent.click(await screen.findByRole("checkbox", { name: "Shortlist Priya Cooks" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Shortlist Arjun Eats" }));
    await userEvent.click(screen.getByRole("button", { name: "Check against budget" }));
    expect(check).toHaveBeenCalledWith(expect.anything(), "c1", ["k1", "k2"]);
    const result = await screen.findByText("The total is over the stretch limit by ₹9,000.");
    expect(result.closest("[role=status]")).toBeInTheDocument();
    expect(screen.getByText("Total ask ₹50,000 of a ₹20,000 budget (stretch limit ₹41,000).")).toBeInTheDocument();
    // Invite opens E05 for the shortlist, which is kept for E02 / E04.
    for (const invite of screen.getAllByRole("link", { name: /Invite selected \(2\)/ }))
      expect(invite).toHaveAttribute("href", "/dashboard/campaigns/c1/invite?creators=k1,k2");
    expect(JSON.parse(window.localStorage.getItem("brandbridge.shortlist.c1") ?? "[]")).toEqual(["k1", "k2"]);
  });
});

describe("E02 / B12 match detail", () => {
  it("brand view: contribution bars equal the API values, flags, info, badge, price", async () => {
    vi.spyOn(matchingService, "match").mockResolvedValue(response(detail()));
    open("/m/c1/k1", "/m/:campaignId/:creatorId", <MatchPage />);
    const bar = await screen.findByTestId("bar-content_fit");
    expect(within(bar).getByText("0.400")).toBeInTheDocument(); // 0.8 × 0.5 from the API
    expect(within(screen.getByTestId("bar-budget_fit")).getByText("0.200")).toBeInTheDocument();
    expect(within(screen.getByTestId("bar-values_fit")).getByText("No data yet: a neutral value")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Why this creator/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Invite" })).toBeEnabled(); // → E05
    await userEvent.click(screen.getByRole("button", { name: "Add to shortlist" }));
    expect(screen.getByRole("button", { name: "Shortlisted" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("Content signals are not in use yet: the content models are still being checked.")).toBeInTheDocument();
    expect(screen.getByLabelText("For information")).toHaveTextContent("Creator based outside the target area");
    expect(screen.getByText("Verified account")).toBeInTheDocument(); // the source label
    expect(screen.getByText("Budget per creator: ₹20,000")).toBeInTheDocument();
    expect(screen.getByText("Suggested stretch limit: ₹41,000 (105% over the budget)")).toBeInTheDocument();
    expect(screen.getByText("Over budget by ₹5,000 (25%)")).toBeInTheDocument();
  });

  it("creator view shows only what the API's creator view returns", async () => {
    vi.spyOn(matchingService, "match").mockResolvedValue(
      response(detail({
        view: "creator",
        brand_side_score: null,
        components: { ...detail().components, brand: [], price: { band: "ABOVE_BUDGET", ask: 25000 } },
        evidence: [detail().evidence[0]],
        review_reasons: [{ rule: "EXCLUSIVITY", detail: "Sattva: locked until 2027-04-09" }],
      })),
    );
    open("/m/c1/k1", "/m/:campaignId/:creatorId", <MatchPage />);
    expect(await screen.findByRole("heading", { name: /Millet launch/ })).toBeInTheDocument();
    expect(screen.queryByText("For the brand")).not.toBeInTheDocument();
    expect(screen.queryByText(/Budget per creator/)).not.toBeInTheDocument();
    expect(screen.getByText("What they're asking for")).toBeInTheDocument();
    // B12 → C01 Apply.
    expect(screen.getByRole("link", { name: /Apply/ })).toHaveAttribute("href", "/dashboard/opportunities/c1/apply");
    expect(screen.getByText("Deal: Paid")).toBeInTheDocument();
    expect(screen.getByText("Deliverables: 2 × Instagram Reel")).toBeInTheDocument();
    expect(screen.getByText("Paid within 15 days of delivery")).toBeInTheDocument();
    expect(screen.getAllByText(/Sattva: locked until 2027-04-09/).length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: "About the brand" })).toBeInTheDocument();
    expect(screen.queryByText("Brand page not published yet")).not.toBeInTheDocument();
  });

  it("creator view (B12) shows the server's card total with her bundle, not a sum of the lines", async () => {
    // Harish x Taj: Reel 67,000 + Story 25,000 + Video 1,22,000 = 2,14,000; his bundle makes it
    // 2,02,000, as on C01 / C02 / E05.
    vi.spyOn(matchingService, "match").mockResolvedValue(
      response(detail({
        view: "creator",
        brand_side_score: null,
        components: { ...detail().components, brand: [], price: { band: "NO_BUDGET", ask: 202000 } },
        terms: {
          ...detail().terms!,
          budget_per_creator: null,
          price_lines: [
            { content_type: "INSTAGRAM_REEL", count: 1, rate: 67000, total: 67000 },
            { content_type: "INSTAGRAM_STORY", count: 1, rate: 25000, total: 25000 },
            { content_type: "YOUTUBE_VIDEO", count: 1, rate: 122000, total: 122000 },
          ],
          card_total: 202000,
          price_adjustments: [
            { kind: "BUNDLE", label: "YouTube + Instagram combo", amount: -12000, covers_lines: false },
          ],
        },
      })),
    );
    open("/m/c1/k1", "/m/:campaignId/:creatorId", <MatchPage />);
    const total = await screen.findByRole("row", { name: /Your card total/ });
    expect(within(total).getByText("₹2,02,000")).toBeInTheDocument();
    const bundle = screen.getByRole("row", { name: /Bundle: YouTube \+ Instagram combo/ });
    expect(within(bundle).getByText("−₹12,000")).toBeInTheDocument();
    expect(screen.queryByText("₹2,14,000")).not.toBeInTheDocument();
  });

  it("creator view names an unpublished brand without a link to B16", async () => {
    vi.spyOn(matchingService, "match").mockResolvedValue(
      response(detail({
        view: "creator",
        brand_side_score: null,
        terms: { ...detail().terms!, brand_page_published: false },
      })),
    );
    open("/m/c1/k1", "/m/:campaignId/:creatorId", <MatchPage />);
    expect(await screen.findByText("Brand page not published yet")).toBeInTheDocument();
    expect(screen.getByText("Aurum")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "About the brand" })).not.toBeInTheDocument();
  });

  it("shows the intent line only when content is used", async () => {
    const used = detail();
    used.content = { used: true, reason: "all content models active" };
    used.components.content = {
      used: true,
      reason: "all content models active",
      intent: { used: true, wanted: { inform: 0.6, teach: 0.4 }, words_found: {}, creator_shares: { inform: 0.7, teach: 0.3 }, creator_posts: 12, intent_fit: 0.9, confidence: 1, value: 0.9, note: null },
    };
    vi.spyOn(matchingService, "match").mockResolvedValue(response(used));
    open("/m/c1/k1", "/m/:campaignId/:creatorId", <MatchPage />);
    expect(await screen.findByText("The brief asks mostly to inform, teach; 70% of the creator's posts inform.")).toBeInTheDocument();
  });

  it("shows an error (404 for another brand's campaign)", async () => {
    vi.spyOn(matchingService, "match").mockRejectedValue(failure(404));
    open("/m/c1/k1", "/m/:campaignId/:creatorId", <MatchPage />);
    expect(await screen.findByRole("button", { name: /try again/i })).toBeInTheDocument();
  });
});

describe("E03 left out and flagged", () => {
  const exclusions: ExclusionPage = {
    campaign_id: "c1",
    counts: { BUDGET: { FAIL: 2, REVIEW: 1 }, GEOGRAPHY: { FAIL: 1 } },
    total: 3,
    limit: 50,
    offset: 0,
    items: [{ creator_id: "k9", creator_name: "Kabir", rule: "BUDGET", outcome: "FAIL", detail: "Over the limit" }],
    suggestion: { rule: "BUDGET", change: "Allow budget stretch to ₹50,000 → +4 creators in the top 20", recovered_in_top: 4, top_n: 20, creators_excluded_only_by_rule: 6 },
    suggestions: [],
  };

  it("shows FAIL and REVIEW counts by rule and the recovery suggestion", async () => {
    vi.spyOn(matchingService, "recommendations").mockResolvedValue(response(page()));
    const call = vi.spyOn(matchingService, "exclusions").mockResolvedValue(response({ ...exclusions, suggestion: null }));
    vi.spyOn(matchingService, "exclusionSuggestions").mockResolvedValue(
      response({ campaign_id: "c1", suggestions: [exclusions.suggestion!] }),
    );
    open("/x/c1", "/x/:id", <CampaignExclusionsPage />);
    expect(await screen.findByText(/Allow budget stretch to ₹50,000/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "3 creators were left out" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Rule" })).toBeInTheDocument();
    const budget = screen.getAllByText("Budget")[0].closest("tr") as HTMLElement;
    expect(within(budget).getByText("2")).toBeInTheDocument(); // FAIL
    expect(within(budget).getByText("1")).toBeInTheDocument(); // REVIEW
    expect(screen.getByText("Kabir")).toBeInTheDocument();
    await userEvent.click(within(budget).getByRole("button", { name: "Show" }));
    await waitFor(() =>
      expect(call).toHaveBeenLastCalledWith(expect.anything(), "c1", { rule: "BUDGET", outcome: "FAIL" }),
    );
    expect(screen.getByRole("link", { name: "Edit the requirements" })).toBeInTheDocument();
  });

  it("shows the counts at once and says so when the suggestions are unavailable", async () => {
    vi.spyOn(matchingService, "recommendations").mockResolvedValue(response(page()));
    vi.spyOn(matchingService, "exclusions").mockResolvedValue(response({ ...exclusions, suggestion: null }));
    vi.spyOn(matchingService, "exclusionSuggestions").mockRejectedValue(new Error("boom"));
    open("/x/c1", "/x/:id", <CampaignExclusionsPage />);
    expect(await screen.findByRole("heading", { name: "3 creators were left out" })).toBeInTheDocument();
    expect((await screen.findAllByText("Suggestions unavailable")).length).toBeGreaterThan(0);
    expect(screen.getByText("Kabir")).toBeInTheDocument();
  });

  it("shows the empty state", async () => {
    vi.spyOn(matchingService, "recommendations").mockResolvedValue(response(page()));
    vi.spyOn(matchingService, "exclusions").mockResolvedValue(
      response({ ...exclusions, counts: {}, items: [], total: 0, suggestion: null }),
    );
    open("/x/c1", "/x/:id", <CampaignExclusionsPage />);
    expect(await screen.findByText("Nobody was left out or flagged.")).toBeInTheDocument();
  });
});

describe("B11 opportunities sections", () => {
  const feed: OpportunitiesV2 = {
    creator_name: "Priya",
    total: 1,
    recommended: [{ ...row(), title: "Millet launch" }],
    worth_a_look: [{ ...row({ campaign_id: "c2", gate: { state: "BELOW", badge: "Unlikely to accept" } }), title: "Sneaker sprint" }],
    not_shown: { BUDGET: 3 },
    staleness: { stale: false, reasons: [], computed_at: null },
  };

  it("shows Recommended, Worth a look and Not shown counts (no brand names)", async () => {
    vi.spyOn(matchingService, "opportunities").mockResolvedValue(response(feed));
    open("/o", "/o", <OpportunitiesPage />);
    expect(await screen.findByText("Millet launch")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Worth a look" })).getByText("Sneaker sprint")).toBeInTheDocument();
    const missed = screen.getByText("Why 3 didn't reach you").closest("[data-slot=card]") as HTMLElement;
    expect(within(missed).getByText("Budget")).toBeInTheDocument();
    expect(within(missed).getAllByText("3").length).toBeGreaterThan(0);
    for (const save of screen.getAllByRole("button", { name: /Save/ })) expect(save).toBeDisabled(); // later
    expect(screen.queryByText("For the brand")).not.toBeInTheDocument();
  });

  it("a price over their cap says so; within the cap the headroom shows (Kabita's Detox tea)", async () => {
    vi.spyOn(matchingService, "opportunities").mockResolvedValue(
      response({
        ...feed,
        recommended: [
          { ...row({ price: { band: "OVER_LIMIT", ask: 1344000, overrun_inr: 1290000, overrun_pct: 2388.9 } }),
            title: "Introducing Detox tea", budget_per_creator: 54000 },
          { ...row({ campaign_id: "c3", price: { band: "WITHIN_BUDGET", ask: 41000, overrun_inr: 0, overrun_pct: 0 } }),
            title: "Within cap", budget_per_creator: 54000 },
        ],
        worth_a_look: [],
      }),
    );
    open("/o", "/o", <OpportunitiesPage />);
    expect(await screen.findByText("Your price ₹13,44,000 · over their cap")).toBeInTheDocument();
    expect(screen.queryByText("₹13,000 headroom")).toBeInTheDocument(); // the within-cap card only
    expect(screen.getAllByText(/headroom/)).toHaveLength(1);
  });

  it("not generated: Refresh works it out", async () => {
    const get = vi.spyOn(matchingService, "opportunities").mockResolvedValue(
      response({ ...feed, recommended: [], worth_a_look: [], not_shown: {}, total: 0,
        staleness: { stale: true, reasons: ["not_generated"], computed_at: null } }),
    );
    const refresh = vi.spyOn(matchingService, "refreshOpportunities").mockResolvedValue(
      response({ creator_id: "k1", run_id: "r", campaigns: 1, scored: 1, excluded: 0 }),
    );
    open("/o", "/o", <OpportunitiesPage />);
    expect(await screen.findByText("Your opportunities haven't been worked out yet.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Find opportunities" }));
    expect(refresh).toHaveBeenCalled();
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  });

  it("shows an error", async () => {
    vi.spyOn(matchingService, "opportunities").mockRejectedValue(failure());
    open("/o", "/o", <OpportunitiesPage />);
    expect(await screen.findByRole("button", { name: /try again/i })).toBeInTheDocument();
  });
});

describe("B16 brand page", () => {
  it("shows the public fields", async () => {
    vi.spyOn(matchingService, "brandPublic").mockResolvedValue(
      response({ id: "b1", brand_name: "Aurum Foods", industry: "Food", vertical: "food_and_cooking", vertical_name: "Food & cooking", description: "Millet snacks", website_url: null, logo_uri: null, city: "Pune", country_code: "IN", live_campaigns: 2 }),
    );
    open("/b/b1", "/b/:id", <BrandPublicPage />);
    expect(await screen.findByRole("heading", { name: "Aurum Foods" })).toBeInTheDocument();
    expect(screen.getByText("Food & cooking · Pune")).toBeInTheDocument();
    expect(screen.getByText("Millet snacks")).toBeInTheDocument();
    expect(screen.getByText("No open campaigns right now.")).toBeInTheDocument();
    expect(screen.getByText("No completed collaborations yet.")).toBeInTheDocument();
  });

  it("an unpublished brand (404) reads as not taking creators yet; other errors can be retried", async () => {
    vi.spyOn(matchingService, "brandPublic").mockRejectedValueOnce(failure(404));
    open("/b/b1", "/b/:id", <BrandPublicPage />);
    expect(await screen.findByText("This brand isn't taking creators yet")).toBeInTheDocument();
    vi.spyOn(matchingService, "brandPublic").mockRejectedValueOnce(failure(500));
    open("/b/b2", "/b/:id", <BrandPublicPage />);
    expect(await screen.findByRole("button", { name: /try again/i })).toBeInTheDocument();
  });
});

describe("labels", () => {
  it("price bands read as the design says", () => {
    expect(priceLabel({ band: "WITHIN_BUDGET" })).toBe("Within budget");
    expect(priceLabel({ band: "ABOVE_BUDGET", overrun_inr: 5000, overrun_pct: 25 })).toBe("Above budget +₹5,000 (25%)");
    expect(priceLabel({ band: "PRICE_UNKNOWN" })).toBe("Price unknown");
    expect(priceLabel({ band: "NO_BUDGET" })).toBe("No cap set");
    expect(priceLabel(null)).toBe("Price unknown");
  });
});

describe("D08 deal terms", () => {
  it("offers four deal types, uses the brief's counts and shows what the brief was read as", async () => {
    const { DealTermsCard } = await import("@/pages/dashboard/campaign-setup/DealTermsCard");
    const { COLLABORATION_MODELS } = await import("@/features/matching/dealTerms");
    expect(COLLABORATION_MODELS).toEqual(["PAID", "AFFILIATE", "BARTER", "GIFTING"]);
    const onChange = vi.fn();
    const campaign = {
      requirements: {},
      deliverable_suggestions: [
        { content_type: "INSTAGRAM_REEL", count: 3 },
        { content_type: "INSTAGRAM_STORY", count: 2 },
      ],
      intent_reading: {
        wanted: [
          { id: "inform", name: "Inform", share: 0.5 },
          { id: "teach", name: "Teach", share: 0.3 },
        ],
        words_found: {},
      },
    } as never;
    render(
      <DealTermsCard
        campaign={campaign}
        value={{ collaboration_model: "", deliverables: [], strict_budget: false }}
        onChange={onChange}
      />,
    );
    expect(screen.getByText("We read the brief as: Inform, Teach")).toBeInTheDocument();
    expect(screen.getByText("We read these counts in the brief: 3 × Instagram Reel, 2 × Instagram Story")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Use these counts" }));
    expect(onChange).toHaveBeenLastCalledWith({
      collaboration_model: "",
      deliverables: [
        { content_type: "INSTAGRAM_REEL", count: 3 },
        { content_type: "INSTAGRAM_STORY", count: 2 },
      ],
      strict_budget: false,
    });
    await userEvent.click(screen.getByRole("switch", { name: "Strict budget" }));
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ strict_budget: true }));
    expect(screen.getByText("Only show creators at or under your budget.")).toBeInTheDocument();
  });

  it("offers the brief's deal type only as a suggestion the brand applies", async () => {
    const { DealTermsCard } = await import("@/pages/dashboard/campaign-setup/DealTermsCard");
    const onChange = vi.fn();
    const campaign = {
      requirements: {},
      collaboration_model_suggestion: { value: "AFFILIATE", source_span: "discount code" },
    } as never;
    const value = { collaboration_model: "" as const, deliverables: [], strict_budget: false };
    const { rerender } = render(<DealTermsCard campaign={campaign} value={value} onChange={onChange} />);
    expect(onChange).not.toHaveBeenCalled(); // nothing is chosen for the brand
    expect(
      screen.getByText("We read the deal type in the brief as Affiliate (commission) (from “discount code”)."),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Use this deal type" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...value, collaboration_model: "AFFILIATE" });
    rerender(
      <DealTermsCard campaign={campaign} value={{ ...value, collaboration_model: "AFFILIATE" }} onChange={onChange} />,
    );
    expect(screen.queryByRole("button", { name: "Use this deal type" })).not.toBeInTheDocument();
  });
});

describe("A05 search", () => {
  it("without the flag, lists relevance results", async () => {
    vi.stubEnv("VITE_MATCHING_V2_ENABLED", "false");
    const { SearchPage } = await import("@/pages/dashboard/search/SearchPage");
    vi.spyOn(searchService, "search").mockResolvedValue(
      response({
        query: "millet", total: 1, counts: { brand: 1, campaign: 0, creator: 0 }, corpus_version: "v",
        items: [{ kind: "brand", id: "b1", title: "Aurum", snippet: "Millet snacks", brand_id: null,
          semantic_similarity: -1, lexical_score: 1, rank_score: 0.01,
          reason: "Keyword relevance (no current vector for this entry)" }],
      }),
    );
    render(
      <MemoryRouter initialEntries={["/s?q=millet"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <SearchPage />
      </MemoryRouter>,
    );
    expect(await screen.findByRole("heading", { name: "Aurum" })).toBeInTheDocument();
    expect(screen.getByText("Millet snacks")).toBeInTheDocument();
  });

  it("with the flag, a creator's search is ranked like Opportunities (v10 A05)", async () => {
    const { SearchPage } = await import("@/pages/dashboard/search/SearchPage");
    useAuthStore.setState({ activeRole: "CREATOR" });
    const ranked = vi.spyOn(matchingService, "searchCampaigns").mockResolvedValue(
      response({ query: "millet", sort: "match", platform: null, brands: [], matched: 0, total: 0, limit: 20,
        offset: 0, campaigns: [], not_open: 0, not_open_by_rule: {} }),
    );
    render(
      <MemoryRouter initialEntries={["/s?q=millet"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <SearchPage />
      </MemoryRouter>,
    );
    expect(await screen.findByText("Nothing open to you matches “millet”.")).toBeInTheDocument();
    expect(ranked).toHaveBeenCalledWith(expect.anything(), expect.objectContaining({ q: "millet", sort: "match" }));
    useAuthStore.setState({ activeRole: null });
  });
});
