import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AxiosHeaders, type AxiosResponse } from "axios";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SearchPage } from "@/pages/dashboard/search/SearchPage";
import { OpportunitiesPage } from "@/pages/dashboard/search/OpportunitiesPage";
import { useAuthStore } from "@/features/auth/authStore";
import {
  searchService,
  type SearchResult,
  type OpportunityResult,
} from "@/services/Search/searchService";

const result: SearchResult = {
  query: "protein",
  total: 1,
  counts: { brand: 1, campaign: 0, creator: 0 },
  corpus_version: "test",
  items: [
    {
      kind: "brand",
      id: "brand-1",
      title: "Protein Kitchen",
      snippet: "Affordable protein recipes",
      brand_id: null,
      semantic_similarity: 0.8,
      lexical_score: 1,
      rank_score: 0.03,
      reason: "Keyword and semantic relevance",
    },
  ],
};

function open(path = "/dashboard/search") {
  return render(
    <MemoryRouter
      initialEntries={[path]}
      future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
    >
      <SearchPage />
    </MemoryRouter>,
  );
}

function response<T>(data: T): AxiosResponse<T> {
  return {
    data,
    status: 200,
    statusText: "OK",
    headers: {},
    config: { headers: new AxiosHeaders() },
  };
}

afterEach(() => {
  vi.restoreAllMocks();
  useAuthStore.getState().clearSession();
});

describe("global search", () => {
  it("refreshes result scope when a dual-role user changes active role", async () => {
    useAuthStore.setState({
      activeRole: "BRAND",
      user: {
        id: "dual-user",
        email: "dual@example.com",
        roles: ["CREATOR", "BRAND"],
        is_active: true,
      },
    });
    const search = vi.spyOn(searchService, "search").mockResolvedValue(response(result));
    open("/dashboard/search?q=protein");
    await waitFor(() => expect(search).toHaveBeenCalledTimes(1));
    act(() => useAuthStore.getState().setActiveRole("CREATOR"));
    await waitFor(() => expect(search).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole("button", { name: /^Creators/ })).not.toBeInTheDocument();
  });
  it("shows creator search for a dual-role account in brand mode", () => {
    useAuthStore.setState({
      activeRole: "BRAND",
      user: {
        id: "dual-user",
        email: "dual@example.com",
        roles: ["CREATOR", "BRAND"],
        is_active: true,
      },
    });
    open();
    expect(screen.getByRole("button", { name: "Creators" })).toBeInTheDocument();
  });
  it("hides the creator filter for creator accounts, including a shared creator-filter URL", async () => {
    useAuthStore.setState({
      user: {
        id: "creator-user",
        email: "creator@example.com",
        roles: ["CREATOR"],
        is_active: true,
      },
    });
    const search = vi.spyOn(searchService, "search").mockResolvedValue(response(result));
    open("/dashboard/search?q=protein&kind=creator");
    expect(await screen.findByText("Protein Kitchen")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Creators/ })).not.toBeInTheDocument();
    expect(search).toHaveBeenCalledWith(expect.any(AbortSignal), "protein", undefined, 0);
  });
  it("does not search before a query is entered", () => {
    const search = vi.spyOn(searchService, "search");
    open();
    expect(screen.getByText(/Enter a name, topic/)).toBeInTheDocument();
    expect(search).not.toHaveBeenCalled();
  });

  it("submits a query, displays results and changes the entity filter", async () => {
    const search = vi.spyOn(searchService, "search").mockResolvedValue(response(result));
    const user = userEvent.setup();
    open();
    await user.type(screen.getByLabelText("What are you looking for?"), "protein");
    await user.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText("Protein Kitchen")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Brands (1)" }));
    await waitFor(() =>
      expect(search).toHaveBeenLastCalledWith(expect.any(AbortSignal), "protein", "brand", 0),
    );
  });

  it("loads a shared query URL and handles empty results", async () => {
    vi.spyOn(searchService, "search").mockResolvedValue(
      response({ ...result, items: [], total: 0 }),
    );
    open("/dashboard/search?q=protein&kind=campaign");
    expect(await screen.findByText(/No matching results/)).toBeInTheDocument();
  });
});

const opportunityResult: OpportunityResult = {
  creator_name: "Recipe Creator",
  total: 11,
  as_of: "2026-11-18",
  eligible_count: 12,
  excluded: [],
  creator_gate_excluded: [],
  items: [
    {
      campaign_id: "campaign-1",
      title: "Protein campaign",
      brief_excerpt: "Make a recipe",
      eligibility: "REVIEW_REQUIRED",
      review_flags: ["BUDGET: Rate is negotiable"],
      brand_side_score: 0.9,
      creator_side_score: 0.8,
      reciprocal_score: 0.847,
    },
  ],
};

function openOpportunities() {
  return render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <OpportunitiesPage />
    </MemoryRouter>,
  );
}

describe("creator opportunities", () => {
  it("loads suggestions, scores and review flags and paginates", async () => {
    const request = vi
      .spyOn(searchService, "opportunities")
      .mockResolvedValue(response(opportunityResult));
    const user = userEvent.setup();
    openOpportunities();
    expect(await screen.findByText("Protein campaign")).toBeInTheDocument();
    expect(screen.getByText("0.85")).toBeInTheDocument();
    expect(screen.getByText("Rate is negotiable")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(request).toHaveBeenLastCalledWith(expect.any(AbortSignal), 10));
    expect(screen.getByRole("link", { name: "Review my creator profile" })).toBeInTheDocument();
  });

  it("shows an honest loading state and disables refresh while pending", () => {
    vi.spyOn(searchService, "opportunities").mockReturnValue(new Promise(() => {}));
    openOpportunities();
    expect(screen.getByText(/Checking campaigns against your profile/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refresh suggestions" })).toBeDisabled();
  });

  it("shows the empty state and gated campaign explanation", async () => {
    vi.spyOn(searchService, "opportunities").mockResolvedValue(
      response({
        ...opportunityResult,
        total: 0,
        items: [],
        creator_gate_excluded: [
          { campaign_id: "other", title: "Travel campaign", reasons: ["Below gate"] },
        ],
      }),
    );
    openOpportunities();
    expect(await screen.findByText(/No campaign suggestions right now/)).toBeInTheDocument();
    expect(screen.getByText("Why some campaigns are not shown")).toBeInTheDocument();
    expect(screen.getByText("Travel campaign")).toBeInTheDocument();
  });
});
