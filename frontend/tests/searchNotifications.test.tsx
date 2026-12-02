import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AxiosHeaders, type AxiosResponse } from "axios";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { NotificationsBell } from "@/components/NotificationsBell/NotificationsBell";
import { SearchPalette } from "@/components/SearchPalette/SearchPalette";
import { useAuthStore } from "@/features/auth/authStore";
import { BrandSearchResults } from "@/pages/dashboard/search/BrandSearchResults";
import { CreatorSearchResults } from "@/pages/dashboard/search/CreatorSearchResults";
import { campaignService } from "@/services/Campaigns/campaignService";
import type { CampaignSummary } from "@/services/Campaigns/types";
import { matchingService } from "@/services/Matching/matchingService";
import type {
  BrandSearchHit,
  CampaignSearchCard,
  CampaignSearchPage,
  CreatorSearchPage,
  CreatorSearchRow,
  SearchReason,
} from "@/services/Matching/types";
import { notificationService } from "@/services/Notifications/notificationService";
import type { NotificationItem } from "@/services/Notifications/types";
import { proposalService } from "@/services/Proposals/proposalService";
import { searchService } from "@/services/Search/searchService";

function response<T>(data: T): AxiosResponse<T> {
  return { data, status: 200, statusText: "OK", headers: {}, config: { headers: new AxiosHeaders() } };
}

const reason = (overrides: Partial<SearchReason> = {}): SearchReason => ({
  matched_by: "words", semantic_similarity: null, lexical_score: 1, exact_name: false,
  snippet: "Millet-first festive snack box", relevance: 1, ...overrides,
});

const row = {
  rank: null, position: 1, status: "eligible" as const, brand_side_score: 0.82, creator_side_score: 0.78,
  reciprocal_score: 0.8, gate: { state: "PASS", badge: null },
  price: { band: "WITHIN_BUDGET" as const, ask: 18000, budget: 18000, limit: null, overrun_inr: null, overrun_pct: null },
  coverage: { brand: 0.9, creator: 0.8 }, reason: "Pays your rate or more", review_reasons: [], info: [],
  verified: true, creator: null,
};

const card = (overrides: Partial<CampaignSearchCard> = {}): CampaignSearchCard => ({
  ...row, campaign_id: "c1", creator_id: "me", creator_name: null, title: "Millet Munchies — Diwali",
  brand_id: "b1", brand_name: "Aurum Foods", starts_on: "2026-10-12", ends_on: "2026-10-26",
  budget_per_creator: 18000, brief_excerpt: "Millet-first festive snack box.", deliverables: [],
  languages: ["mr"], search: reason(), in_collaboration: false, collaboration_id: null, ...overrides,
} as CampaignSearchCard);

const brand = (overrides: Partial<BrandSearchHit> = {}): BrandSearchHit => ({
  id: "b1", brand_name: "Aurum Foods", industry: "Millet snacks", city: "Mumbai", open_campaigns: 2,
  name_match: null, search: reason(), collaborations_in_progress: 0, collaboration_id: null,
  collaboration_campaign: null, ...overrides,
});

const campaignPage = (overrides: Partial<CampaignSearchPage> = {}): CampaignSearchPage => ({
  query: "millet snacks", sort: "match", platform: null, brands: [brand()], matched: 3, total: 1,
  limit: 20, offset: 0, campaigns: [card()], not_open: 2, not_open_by_rule: { BUDGET: 2 }, ...overrides,
});

const creatorRow = (overrides: Partial<CreatorSearchRow> = {}): CreatorSearchRow => ({
  ...row, campaign_id: "c1", creator_id: "k1", creator_name: "Meera Iyer",
  search: reason({ matched_by: "meaning", semantic_similarity: 0.84 }), ...overrides,
} as CreatorSearchRow);

const creatorPage = (overrides: Partial<CreatorSearchPage> = {}): CreatorSearchPage => ({
  campaign: { id: "c1", title: "Millet Munchies — Diwali", status: "PUBLISHED", deliverables: [], budget_min: null, budget_max: 300000, confirmed_at: null },
  query: "millet", sort: "match", matched: 17, passed: 14, left_out: 3,
  left_out_by_rule: { BUDGET: 2, FOLLOWERS: 1 }, total: 14, limit: 20, offset: 0,
  items: [creatorRow(), creatorRow({ creator_id: "k2", creator_name: "Priya Nair", position: 2, reciprocal_score: 0.78 })],
  ...overrides,
});

const liveCampaign = { id: "c1", title: "Millet Munchies — Diwali", status: "PUBLISHED", matched: 200, invited: 6 } as CampaignSummary;

const notification = (overrides: Partial<NotificationItem> = {}): NotificationItem => ({
  id: "proposal:p1:1", kind: "PROPOSAL", category: "proposals", actor: "Meera Iyer",
  title: "Millet Munchies — Diwali", body: null, status: "SUBMITTED", amount: 9000, previous_amount: null,
  currency: "INR", match: 0.84, pages: null, needs_action: true, target_kind: "PROPOSAL", target_id: "p1",
  created_at: new Date(Date.now() - 5 * 3_600_000).toISOString(), ...overrides,
});

function signIn(role: "CREATOR" | "BRAND") {
  useAuthStore.setState({
    user: { id: "u1", email: "me@example.com", roles: [role], is_active: true },
    activeRole: role,
    profiles: [{ role, profile_id: "p", display_name: role === "CREATOR" ? "Priya Nair" : "Aurum Foods", initials: "PN",
      status: null, completeness: 1, publish_threshold: 0.6, setup_step: null }],
  });
}

function at(path: string, element: React.ReactNode) {
  return render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        <Route path="*" element={element} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.stubEnv("VITE_MATCHING_V2_ENABLED", "true");
  // jsdom has no layout: the palette scrolls the active row into view.
  Element.prototype.scrollIntoView = vi.fn();
  vi.spyOn(searchService, "documents").mockResolvedValue(response({ query: "", items: [] }));
  // A creator's palette loads her best campaigns when it opens.
  vi.spyOn(matchingService, "opportunities").mockResolvedValue(response({
    creator_name: "Priya Nair", total: 0, recommended: [], worth_a_look: [], not_shown: {}, staleness: null,
  } as never));
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  window.localStorage.clear();
  useAuthStore.setState({ user: null, activeRole: null, profiles: [] });
});

describe("A04 / A04b universal search palette", () => {
  it("a creator's palette lists campaigns with her match, brands and actions, and never asks for creators", async () => {
    signIn("CREATOR");
    vi.spyOn(proposalService, "list").mockResolvedValue(response({
      items: [{ id: "p1", campaign: { id: "c1", title: "Millet Munchies — Diwali" }, brand: { id: "b1", name: "Aurum Foods" },
        creator: { id: "me", name: "Priya Nair" }, status: "COUNTER_OFFER", my_side: "CREATOR", last_actor: "CREATOR",
        current_version: 2, amount: 18000, opening_amount: 15000, updated_at: "2026-10-10T15:42:00Z" }],
      counts: {},
    } as never));
    vi.spyOn(searchService, "documents").mockResolvedValue(response({
      query: "millet snacks",
      items: [{ document_id: "d1", title: "aurum_creator_guidelines_v2.pdf", page: 7, snippet: "Say millet-based, not millet-only…" }],
    }));
    const search = vi.spyOn(matchingService, "searchCampaigns").mockResolvedValue(response(campaignPage()));
    const creators = vi.spyOn(matchingService, "searchCreators");
    at("/", <SearchPalette />);
    await userEvent.type(screen.getByRole("combobox", { name: "Search" }), "millet snacks");
    expect(await screen.findByText("Campaigns")).toBeInTheDocument();
    expect(search).toHaveBeenCalledWith(expect.anything(), { q: "millet snacks", limit: 5 });
    expect(creators).not.toHaveBeenCalled();
    const list = screen.getByRole("listbox");
    expect(within(list).getAllByRole("option")[0]).toHaveTextContent("Millet Munchies — Diwali");
    expect(within(list).getByText("80%")).toBeInTheDocument();
    expect(within(list).getByText("Brands")).toBeInTheDocument();
    expect(screen.getByText("Searching as Creator · Priya Nair")).toBeInTheDocument();
    // The mock's groups: Campaigns, Brands, Proposals, Documents, then Actions (even while typing).
    expect(await within(list).findByText("Documents")).toBeInTheDocument();
    expect(within(list).getByText("aurum_creator_guidelines_v2.pdf")).toBeInTheDocument();
    expect(within(list).getByText("p.7")).toBeInTheDocument();
    expect(within(list).getByText("Proposals")).toBeInTheDocument();
    expect(within(list).getByText(/v2 · you countered ₹18,000 against ₹15,000/)).toBeInTheDocument();
    expect(within(list).getByText("Edit rate card")).toBeInTheDocument();
    expect(within(list).getByText("Block dates")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /See all results for ‘millet snacks’/ })).toBeInTheDocument();
  });

  it("a brand's palette ranks creators for its live campaign and counts who was left out", async () => {
    signIn("BRAND");
    vi.spyOn(proposalService, "list").mockResolvedValue(response({ items: [], counts: {} }));
    vi.spyOn(campaignService, "listMine").mockResolvedValue(response([liveCampaign]));
    const search = vi.spyOn(matchingService, "searchCreators").mockResolvedValue(response(creatorPage()));
    at("/", <SearchPalette />);
    await userEvent.type(screen.getByRole("combobox", { name: "Search" }), "millet");
    expect(await screen.findByText("Meera Iyer")).toBeInTheDocument();
    expect(search).toHaveBeenCalledWith(expect.anything(), "c1", { q: "millet", limit: 3 });
    expect(screen.getByText("+ 12 more · 3 left out (budget 2, followers 1)")).toBeInTheDocument();
    expect(screen.getAllByText("you 82%")).toHaveLength(2);
    expect(screen.getByDisplayValue("Millet Munchies — Diwali")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /See all 14 creators/ })).toBeInTheDocument();
    expect(screen.getByText("New campaign")).toBeInTheDocument();
  });

  it("a brand searching a creator's name sees them even when a must-have leaves them out", async () => {
    signIn("BRAND");
    vi.spyOn(proposalService, "list").mockResolvedValue(response({ items: [], counts: {} }));
    vi.spyOn(campaignService, "listMine").mockResolvedValue(response([liveCampaign]));
    vi.spyOn(matchingService, "searchCreators").mockResolvedValue(response(creatorPage({
      query: "aakash ranison", matched: 3, passed: 0, left_out: 3, left_out_by_rule: { FOLLOWERS: 2, BUDGET: 1 },
      total: 0, items: [],
      named_left_out: [{
        creator_id: "k9", creator_name: "Aakash Ranison", name_match: "exact",
        reasons: [{ rule: "FOLLOWERS", detail: "12K below 50K" }, { rule: "BUDGET", detail: null }],
        search: reason({ matched_by: "name", exact_name: true }),
      }, ...["Travels", "Vlogs", "Shorts"].map((suffix, i) => ({
        creator_id: `p${i}`, creator_name: `Aakash Ranison ${suffix}`, name_match: "partial" as const,
        reasons: [{ rule: "FOLLOWERS", detail: null }], search: reason({ matched_by: "words" }),
      }))],
    })));
    at("/", <SearchPalette />);
    await userEvent.type(screen.getByRole("combobox", { name: "Search" }), "aakash ranison");
    await waitFor(() =>
      expect(within(screen.getByRole("listbox")).getAllByRole("option")[0]).toHaveTextContent("Aakash Ranison"));
    const first = within(screen.getByRole("listbox")).getAllByRole("option")[0];
    expect(first).toHaveTextContent("Left out");
    expect(first).toHaveTextContent("Left out of this campaign: followers, budget");
    expect(screen.queryByText(/Nothing matches/)).not.toBeInTheDocument();
    // names that start with the words ("harshit" → "Harshit Gupta") follow, at most two
    const options = within(screen.getByRole("listbox")).getAllByRole("option");
    expect(options[1]).toHaveTextContent("Aakash Ranison Travels");
    expect(options[2]).toHaveTextContent("Aakash Ranison Vlogs");
    expect(within(screen.getByRole("listbox")).queryByText(/Shorts/)).not.toBeInTheDocument();
  });

  it("before typing, a creator sees her best campaigns and the proposals waiting on her, then actions", async () => {
    signIn("CREATOR");
    vi.spyOn(proposalService, "list").mockResolvedValue(response({
      items: [
        { id: "p0", campaign: { id: "c0", title: "Ragi chips" }, brand: { id: "b1", name: "Aurum Foods" },
          creator: { id: "me", name: "Priya Nair" }, status: "SUBMITTED", my_side: "CREATOR", last_actor: "CREATOR",
          waiting_on: "THEM", current_version: 1, amount: 9000, opening_amount: 9000, updated_at: "2026-10-09T10:00:00Z" },
        { id: "p1", campaign: { id: "c1", title: "Millet Munchies — Diwali" }, brand: { id: "b1", name: "Aurum Foods" },
          creator: { id: "me", name: "Priya Nair" }, status: "COUNTER_OFFER", my_side: "CREATOR", last_actor: "BRAND",
          waiting_on: "ME", current_version: 2, amount: 15000, opening_amount: 18000, updated_at: "2026-10-10T15:42:00Z" },
      ],
      counts: {},
    } as never));
    const opportunities = vi.spyOn(matchingService, "opportunities").mockResolvedValue(response({
      creator_name: "Priya Nair", total: 1, recommended: [{
        campaign_id: "c2", creator_id: "me", title: "Festive gifting boxes", brand_name: "Sattva Foods",
        budget_per_creator: 18000, reciprocal_score: 0.81,
      }], worth_a_look: [], not_shown: {}, staleness: null,
    } as never));
    const search = vi.spyOn(matchingService, "searchCampaigns");
    at("/", <SearchPalette />);
    await userEvent.click(screen.getByRole("combobox", { name: "Search" }));
    const list = screen.getByRole("listbox");
    expect(await within(list).findByText("Campaigns · best for you")).toBeInTheDocument();
    expect(within(list).getByText("Festive gifting boxes")).toBeInTheDocument();
    expect(within(list).getByText("Sattva Foods · cap ₹18,000")).toBeInTheDocument();
    expect(within(list).getByText("81%")).toBeInTheDocument();
    const options = within(list).getAllByRole("option").map((o) => o.textContent ?? "");
    // The counter-offer waiting on her comes before the one waiting on the brand.
    expect(options.findIndex((t) => t.includes("Millet Munchies"))).toBeLessThan(options.findIndex((t) => t.includes("Ragi chips")));
    expect(within(list).getByText("Edit rate card")).toBeInTheDocument();
    expect(opportunities).toHaveBeenCalledTimes(1);
    expect(search).not.toHaveBeenCalled();
  });

  it("before typing, a brand sees its campaigns (live first) and its proposals", async () => {
    signIn("BRAND");
    vi.spyOn(proposalService, "list").mockResolvedValue(response({
      items: [{ id: "p1", campaign: { id: "c1", title: "Millet Munchies — Diwali" }, brand: { id: "b1", name: "Aurum Foods" },
        creator: { id: "k1", name: "Meera Iyer" }, status: "SUBMITTED", my_side: "BRAND", last_actor: "CREATOR",
        waiting_on: "ME", current_version: 1, amount: 9000, opening_amount: 9000, updated_at: "2026-10-13T08:00:00Z" }],
      counts: {},
    } as never));
    vi.spyOn(campaignService, "listMine").mockResolvedValue(response([
      { ...liveCampaign, id: "c9", title: "Jowar relaunch", status: "PARSED" },
      liveCampaign,
    ] as never));
    const opportunities = vi.spyOn(matchingService, "opportunities");
    at("/", <SearchPalette />);
    await userEvent.click(screen.getByRole("combobox", { name: "Search" }));
    const list = screen.getByRole("listbox");
    expect(await within(list).findByText("Your campaigns")).toBeInTheDocument();
    const options = within(list).getAllByRole("option").map((o) => o.textContent ?? "");
    expect(options[0]).toContain("Millet Munchies — Diwali");
    expect(options[1]).toContain("Jowar relaunch");
    expect(within(list).getByText("Meera Iyer · ₹9,000")).toBeInTheDocument();
    expect(within(list).getByText("Waiting on you")).toBeInTheDocument();
    expect(within(list).getByText("New campaign")).toBeInTheDocument();
    expect(opportunities).not.toHaveBeenCalled();
  });
});

describe("A05 / A05c / A05b results", () => {
  it("A05: campaigns open to the creator, best for her first, with why the others didn't reach her", async () => {
    signIn("CREATOR");
    vi.spyOn(matchingService, "searchCampaigns").mockResolvedValue(response(campaignPage()));
    at("/dashboard/search?q=millet%20snacks", <CreatorSearchResults />);
    expect(await screen.findByRole("heading", { name: "1 campaign for “millet snacks”" })).toBeInTheDocument();
    expect(screen.getByText("Why 2 didn't reach you")).toBeInTheDocument();
    expect(screen.getByText("Matches “millet snacks” · pays your rate or more")).toBeInTheDocument();
    expect(screen.getByText("Brands for “millet snacks”")).toBeInTheDocument();
  });

  it("A05c: an exact brand name puts the brand card first with its campaigns", async () => {
    signIn("CREATOR");
    vi.spyOn(matchingService, "searchCampaigns").mockResolvedValue(response(campaignPage({
      query: "aurum foods",
      brands: [brand({ name_match: "exact", collaborations_in_progress: 1, collaboration_id: "col1", collaboration_campaign: "Millet Munchies — Diwali" })],
      campaigns: [card({ in_collaboration: true, collaboration_id: "col1", search: reason({ matched_by: "brand" }) })],
    })));
    at("/dashboard/search?q=aurum%20foods", <CreatorSearchResults />);
    expect(await screen.findByRole("heading", { name: "Results for “aurum foods”" })).toBeInTheDocument();
    expect(screen.getByText("Exact name")).toBeInTheDocument();
    expect(screen.getByText("In collaboration")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open collaboration" })).toHaveAttribute("href", "/dashboard/collaborations/col1");
    expect(screen.getByRole("link", { name: "Ask about their rules" })).toBeInTheDocument();
  });

  it("A05b: the brand's results are E01 rows with why each creator matched, and the shared shortlist", async () => {
    signIn("BRAND");
    vi.spyOn(campaignService, "listMine").mockResolvedValue(response([liveCampaign]));
    const search = vi.spyOn(matchingService, "searchCreators").mockResolvedValue(response(creatorPage()));
    at("/dashboard/search?q=millet", <BrandSearchResults />);
    expect(await screen.findByRole("heading", { name: "14 creators for “millet”" })).toBeInTheDocument();
    expect(search).toHaveBeenCalledWith(expect.anything(), "c1", expect.objectContaining({ q: "millet", sort: "match" }));
    expect(screen.getAllByText("Matched “millet”")).toHaveLength(2);
    expect(screen.getAllByText("close in meaning 0.84")).toHaveLength(2);
    // A row's place in the search is not its Discover rank: the link names what E02 explains.
    expect(screen.getAllByRole("link", { name: "Why this creator →" })).toHaveLength(2);
    await userEvent.click(screen.getByRole("checkbox", { name: /Meera Iyer/ }));
    expect(JSON.parse(window.localStorage.getItem("brandbridge.shortlist.c1") ?? "[]")).toEqual(["k1"]);
    // The header button and the shortlist card both invite the shortlist (E05).
    for (const link of screen.getAllByRole("link", { name: /Invite selected \(1\)/ }))
      expect(link).toHaveAttribute("href", expect.stringContaining("/dashboard/campaigns/c1/invite?creators=k1"));
  });

  it("A05b: a creator found by name but left out is listed with the rule and a link to the profile", async () => {
    signIn("BRAND");
    vi.spyOn(campaignService, "listMine").mockResolvedValue(response([liveCampaign]));
    vi.spyOn(matchingService, "searchCreators").mockResolvedValue(response(creatorPage({
      named_left_out: [{
        creator_id: "k9", creator_name: "Aakash Ranison", name_match: "exact",
        reasons: [{ rule: "FOLLOWERS", detail: "12K below 50K" }],
        search: reason({ matched_by: "name", exact_name: true }),
      }],
    })));
    at("/dashboard/search?q=millet", <BrandSearchResults />);
    expect(await screen.findByText("Found by name, left out of this campaign")).toBeInTheDocument();
    expect(screen.getByText("Aakash Ranison")).toBeInTheDocument();
    expect(screen.getByText(": 12K below 50K", { exact: false })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open profile" })).toHaveAttribute("href", "/dashboard/campaigns/c1/creators/k9");
  });
});

describe("A06 notifications", () => {
  it("lists what needs the reader, unread first, and marks all as read in this browser", async () => {
    signIn("BRAND");
    vi.spyOn(notificationService, "list").mockResolvedValue(response({
      role: "BRAND",
      items: [
        notification(),
        notification({ id: "document:d1:READY", kind: "DOCUMENT", category: "documents", actor: null, title: "diwali_moodboard.pdf",
          status: "READY", amount: null, match: null, pages: 6, needs_action: false, target_kind: "DOCUMENT", target_id: "d1" }),
      ],
      counts: { proposals: 1, documents: 1 },
    }));
    at("/", <NotificationsBell />);
    const bell = await screen.findByRole("button", { name: "Notifications, 2 unread" });
    await userEvent.click(bell);
    expect(await screen.findByText("Meera Iyer applied — ₹9,000")).toBeInTheDocument();
    expect(screen.getByText("Millet Munchies — Diwali · 84% match")).toBeInTheDocument();
    expect(screen.getByText("diwali_moodboard.pdf finished processing")).toBeInTheDocument();
    expect(screen.getByText("all 6 pages read, now searchable and quoted in answers")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Meera Iyer applied/ })).toHaveAttribute("href", "/dashboard/proposals/p1");
    await userEvent.click(screen.getByRole("button", { name: "Mark all as read" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Notifications" })).toBeInTheDocument());
    expect(JSON.parse(window.localStorage.getItem("brandbridge.notifications.read.u1.BRAND") ?? "[]")).toHaveLength(2);
  });

  it("says when there is nothing new", async () => {
    signIn("CREATOR");
    vi.spyOn(notificationService, "list").mockResolvedValue(response({ role: "CREATOR", items: [], counts: {} }));
    at("/", <NotificationsBell />);
    await userEvent.click(await screen.findByRole("button", { name: "Notifications" }));
    expect(await screen.findByText("You are up to date.")).toBeInTheDocument();
  });
});
