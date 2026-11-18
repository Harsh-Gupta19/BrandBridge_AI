import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AxiosHeaders, type AxiosResponse } from "axios";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SearchPage } from "@/pages/dashboard/search/SearchPage";
import { useAuthStore } from "@/features/auth/authStore";
import { searchService, type SearchResult } from "@/services/Search/searchService";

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

function response(data: SearchResult): AxiosResponse<SearchResult> {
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
  it("hides the creator filter for creator accounts, including a shared creator-filter URL", async () => {
    useAuthStore.setState({ user: {
      id: "creator-user", email: "creator@example.com", roles: ["CREATOR"], is_active: true,
    } });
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
