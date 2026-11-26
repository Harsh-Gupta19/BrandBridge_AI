import { render, screen, within } from "@testing-library/react";
import { AxiosError, AxiosHeaders, type AxiosResponse } from "axios";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { paths } from "@/app/paths";
import { useAuthStore } from "@/features/auth/authStore";
import { AskAboutRulesButton } from "@/features/knowledgeCampaigns/AskAboutRulesButton";
import { TheirRulesCard } from "@/features/knowledgeCampaigns/TheirRulesCard";
import { CreatorAskPage } from "@/pages/dashboard/knowledge/CreatorAskPage";
import { KnowledgeByRolePage } from "@/pages/dashboard/knowledge/KnowledgeByRolePage";
import { brandService } from "@/services/Brands/brandService";
import {
  type KnowledgeCampaign,
  knowledgeCampaignsService,
} from "@/services/Knowledge/knowledgeCampaignsService";

const campaign = (overrides: Partial<KnowledgeCampaign> = {}): KnowledgeCampaign => ({
  campaign_id: "c-1",
  campaign_name: "Festive gifting boxes",
  brand_id: "b-1",
  brand_name: "Sattva Foods",
  link: "proposal",
  askable: true,
  match_pct: 81,
  documents: { ready: 2, reading: 0, failed: 0 },
  ...overrides,
});

function ok<T>(data: T) {
  return { data, status: 200 } as AxiosResponse<T>;
}

function notFound() {
  const headers = new AxiosHeaders();
  return new AxiosError("Not Found", "ERR_BAD_REQUEST", undefined, undefined, {
    status: 404, data: { detail: "Not found." }, headers, statusText: "Not Found",
    config: { headers },
  } as AxiosResponse);
}

function signInAs(role: "CREATOR" | "BRAND") {
  useAuthStore.getState().signIn({
    user: { id: "u", email: "u@example.com", roles: ["CREATOR", "BRAND"], is_active: true },
    tokens: { access_token: "t", token_type: "bearer", expires_in: 1800 },
  });
  useAuthStore.getState().setActiveRole(role);
}

function renderAt(element: React.ReactNode, at = "/x", path = "/x") {
  return render(
    <MemoryRouter initialEntries={[at]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        <Route path={path} element={element} />
        <Route path={paths.dashboard.home} element={<p>home page</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.stubEnv("VITE_RAG_ENABLED", "true");
  signInAs("CREATOR");
});
afterEach(() => {
  vi.unstubAllEnvs();
  useAuthStore.getState().clearSession();
});

describe("Ask about their rules (B12 / campaign page)", () => {
  it("opens B15 when linked with a ready shared document", async () => {
    vi.spyOn(knowledgeCampaignsService, "get").mockResolvedValue(ok(campaign()));
    renderAt(<AskAboutRulesButton campaignId="c-1" />);
    expect(await screen.findByRole("link", { name: "Ask about their rules" })).toHaveAttribute(
      "href",
      paths.dashboard.knowledgeCampaign("c-1"),
    );
  });

  it.each([
    [campaign({ documents: { ready: 0, reading: 1, failed: 0 } }), "No documents shared yet"],
    [campaign({ link: "review", askable: false }), "Ask once you're matched"],
  ])("is disabled with the reason", async (item, reason) => {
    vi.spyOn(knowledgeCampaignsService, "get").mockResolvedValue(ok(item));
    renderAt(<AskAboutRulesButton campaignId="c-1" />);
    expect(await screen.findByText(reason)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ask about their rules" })).toBeDisabled();
  });

  it("is disabled when not linked (404), and hidden with RAG off", async () => {
    vi.spyOn(knowledgeCampaignsService, "get").mockRejectedValue(notFound());
    const { unmount } = renderAt(<AskAboutRulesButton campaignId="c-1" />);
    expect(await screen.findByText("Ask once you match or apply")).toBeInTheDocument();
    unmount();
    vi.stubEnv("VITE_RAG_ENABLED", "false");
    const get = vi.spyOn(knowledgeCampaignsService, "get");
    get.mockClear();
    renderAt(<AskAboutRulesButton campaignId="c-1" />);
    expect(screen.queryByText("Ask about their rules")).not.toBeInTheDocument();
    expect(get).not.toHaveBeenCalled();
  });
});

describe("B16 Their rules", () => {
  it("one linked campaign → B15 for it", async () => {
    vi.spyOn(knowledgeCampaignsService, "list").mockResolvedValue(ok({ items: [campaign()], total: 1 }));
    const { unmount } = renderAt(<TheirRulesCard brandId="b-1" />);
    expect(await screen.findByRole("link", { name: "Ask about their rules" })).toHaveAttribute(
      "href",
      paths.dashboard.knowledgeCampaign("c-1"),
    );
    expect(screen.getByText(/Creator guidelines · 2 documents ready/)).toBeInTheDocument();
    unmount();
    vi.spyOn(knowledgeCampaignsService, "list").mockResolvedValue(
      ok({ items: [campaign({ documents: { ready: 1, reading: 0, failed: 0 } })], total: 1 }),
    );
    renderAt(<TheirRulesCard brandId="b-1" />);
    expect(await screen.findByText(/Creator guidelines · 1 document ready\./)).toBeInTheDocument();
  });

  it("several → B15a filtered to the brand", async () => {
    vi.spyOn(knowledgeCampaignsService, "list").mockResolvedValue(
      ok({ items: [campaign(), campaign({ campaign_id: "c-2", link: "match" })], total: 2 }),
    );
    renderAt(<TheirRulesCard brandId="b-1" />);
    expect(await screen.findByRole("link", { name: "Ask about their rules" })).toHaveAttribute(
      "href",
      paths.dashboard.knowledgeForBrand("b-1"),
    );
  });

  it("none (or Review only) → locked, no button", async () => {
    vi.spyOn(knowledgeCampaignsService, "list").mockResolvedValue(
      ok({ items: [campaign({ link: "review", askable: false })], total: 1 }),
    );
    renderAt(<TheirRulesCard brandId="b-1" />);
    expect(await screen.findByText("Ask once you match or apply")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Ask about their rules" })).not.toBeInTheDocument();
  });

  it("a brand viewing the page sees the locked card and nothing is fetched", () => {
    signInAs("BRAND");
    const list = vi.spyOn(knowledgeCampaignsService, "list");
    renderAt(<TheirRulesCard brandId="b-1" />);
    expect(screen.getByText(/guidelines open once you match/)).toBeInTheDocument();
    expect(list).not.toHaveBeenCalled();
  });
});

describe("B15a creator knowledge home (draft)", () => {
  it("groups the campaigns, counts documents and disables Review", async () => {
    vi.spyOn(knowledgeCampaignsService, "list").mockResolvedValue(ok({
      items: [
        campaign(),
        campaign({ campaign_id: "c-2", campaign_name: "Protein bar launch", link: "invitation",
                   documents: { ready: 1, reading: 0, failed: 0 } }),
        campaign({ campaign_id: "c-3", campaign_name: "Clean label series", link: "match",
                   documents: { ready: 0, reading: 1, failed: 0 } }),
        campaign({ campaign_id: "c-4", campaign_name: "Ragi chips", link: "review", askable: false }),
      ],
      total: 4,
    }));
    renderAt(<KnowledgeByRolePage />);
    expect(await screen.findByRole("heading", { name: "Knowledge", level: 1 })).toBeInTheDocument();
    expect(screen.getByText("Draft")).toBeInTheDocument();
    const applied = screen.getByRole("heading", { name: /Applied, invited and in progress/ }).closest("div[data-slot='card']") as HTMLElement;
    expect(within(applied).getByText("2 documents ready")).toBeInTheDocument();
    expect(within(applied).getByText("1 document ready")).toBeInTheDocument();
    expect(within(applied).getByRole("link", { name: "Ask about their rules · Festive gifting boxes" }))
      .toHaveAttribute("href", paths.dashboard.knowledgeCampaign("c-1"));
    expect(screen.getByText("1 being read")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ask about their rules · Ask once you're matched" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Ask about their rules · No documents shared yet" })).toBeDisabled();
  });

  it("empty state points to Opportunities", async () => {
    vi.spyOn(knowledgeCampaignsService, "list").mockResolvedValue(ok({ items: [], total: 0 }));
    renderAt(<KnowledgeByRolePage />);
    expect(await screen.findByRole("link", { name: "Open Opportunities" })).toHaveAttribute(
      "href",
      paths.dashboard.opportunities,
    );
  });

  it("the brand role still gets D10 at /dashboard/knowledge", async () => {
    signInAs("BRAND");
    const list = vi.spyOn(knowledgeCampaignsService, "list");
    vi.spyOn(brandService, "listMyDocuments").mockResolvedValue(ok([]));
    renderAt(<KnowledgeByRolePage />);
    expect(await screen.findByText("Your documents")).toBeInTheDocument();
    expect(list).not.toHaveBeenCalled();
  });
});

describe("B15 creator ask page", () => {
  const at = paths.dashboard.knowledgeCampaign("c-1");
  const pattern = paths.dashboard.knowledgeCampaignPattern;

  it("not linked (404) → the friendly state", async () => {
    vi.spyOn(knowledgeCampaignsService, "get").mockRejectedValue(notFound());
    vi.spyOn(knowledgeCampaignsService, "list").mockResolvedValue(ok({ items: [], total: 0 }));
    renderAt(<CreatorAskPage />, at, pattern);
    expect(await screen.findByText("You can ask once you've applied or matched")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("linked with ready documents → the ask box for this campaign", async () => {
    vi.spyOn(knowledgeCampaignsService, "get").mockResolvedValue(ok(campaign()));
    vi.spyOn(knowledgeCampaignsService, "list").mockResolvedValue(ok({ items: [campaign()], total: 1 }));
    renderAt(<CreatorAskPage />, at, pattern);
    expect(await screen.findByRole("heading", { name: "Ask about Festive gifting boxes", level: 1 })).toBeInTheDocument();
    expect(screen.getByRole("textbox")).toBeInTheDocument();
    expect(screen.getByText("2 ready · 0 being read · 0 failed")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sattva Foods" })).toHaveAttribute(
      "href",
      paths.dashboard.knowledgeForBrand("b-1"),
    );
  });

  it.each([
    [campaign({ documents: { ready: 0, reading: 0, failed: 0 } }), "No documents shared yet"],
    [campaign({ link: "review", askable: false }), "Ask once you're matched"],
  ])("no ask box when it can't answer", async (item, title) => {
    vi.spyOn(knowledgeCampaignsService, "get").mockResolvedValue(ok(item));
    vi.spyOn(knowledgeCampaignsService, "list").mockResolvedValue(ok({ items: [item], total: 1 }));
    renderAt(<CreatorAskPage />, at, pattern);
    expect(await screen.findByRole("heading", { name: title })).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });
});
