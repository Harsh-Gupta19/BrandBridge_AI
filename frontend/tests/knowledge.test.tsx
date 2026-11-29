import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AxiosError, AxiosHeaders, type AxiosResponse } from "axios";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { dashboardNavItems, paths } from "@/app/paths";
import { useAuthStore } from "@/features/auth/authStore";
import { AnswerCard } from "@/features/knowledge/AnswerCard";
import { AskPanel } from "@/features/knowledge/AskPanel";
import { CampaignDetailPage } from "@/pages/dashboard/campaigns/CampaignDetailPage";
import { KnowledgePage, POLL_MS } from "@/pages/dashboard/knowledge/KnowledgePage";
import { brandService } from "@/services/Brands/brandService";
import { type BrandDocument, DocumentIngestStatus } from "@/services/Brands/types";
import { knowledgeService } from "@/services/Knowledge/knowledgeService";
import type { KnowledgeAnswer } from "@/services/Knowledge/types";

function response<T>(data: T, status = 200): AxiosResponse<T> {
  return { data, status, statusText: "OK", headers: {}, config: { headers: new AxiosHeaders() } };
}

function httpError(status: number, detail = "error") {
  return new AxiosError("Request failed", "ERR_BAD_RESPONSE", undefined, undefined, {
    ...response({ detail }, status),
    statusText: "Error",
  });
}

const answered: KnowledgeAnswer = {
  status: "ANSWERED",
  answer: "A box of 6 costs ₹249.",
  route: null,
  target: null,
  fallback: "none",
  language: "en",
  citations: [
    {
      document_id: "doc-1",
      title: "Aurum Millet Bar",
      section_title: "Overview",
      page_from: 1,
      page_to: 1,
      snippet: "A 40 g pack costs ₹45. A box of 6 costs ₹249.",
    },
  ],
  cache_hit: false,
  prompt_version: "knowledge_answer_v1",
  latency_ms: 1800,
};

const wrap = (ui: React.ReactNode, path = "/") =>
  render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      {ui}
    </MemoryRouter>,
  );

const doc = (status: DocumentIngestStatus, extra: Partial<BrandDocument> = {}): BrandDocument => ({
  id: "doc-1",
  filename: "guidelines.pdf",
  document_type: "GUIDELINE",
  page_count: 3,
  ingest_status: status,
  sections: status === DocumentIngestStatus.Ready ? 5 : null,
  error: null,
  created_at: "2026-11-23T10:00:00Z",
  ...extra,
});

beforeEach(() => vi.stubEnv("VITE_RAG_ENABLED", "true"));

afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
  vi.useRealTimers();
  useAuthStore.getState().clearSession();
});

// ---- AnswerCard -------------------------------------------------------------------------

describe("AnswerCard", () => {
  it("shows the answer and a source chip whose excerpt opens on click or Enter", async () => {
    const user = userEvent.setup();
    wrap(<AnswerCard question="How much is a box?" answer={answered} audience="brand" />);
    expect(screen.getByText("A box of 6 costs ₹249.")).toBeInTheDocument();
    expect(screen.queryByText("Quoted from the document")).not.toBeInTheDocument();
    const chip = screen.getByRole("button", { name: /Aurum Millet Bar · Overview · p\.1/ });
    expect(chip).toHaveAttribute("title", answered.citations[0].snippet);
    expect(chip).toHaveAttribute("aria-expanded", "false");
    await user.click(chip);
    expect(chip).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText(answered.citations[0].snippet)).toBeInTheDocument();
    chip.focus();
    await user.keyboard("{Enter}");
    expect(screen.queryByText(answered.citations[0].snippet)).not.toBeInTheDocument();
  });

  it.each(["extractive", "search_only"] as const)("labels a %s answer as quoted", (fallback) => {
    wrap(<AnswerCard question="q?" answer={{ ...answered, fallback }} audience="brand" />);
    expect(screen.getByText("Quoted from the document")).toBeInTheDocument();
  });

  it("explains NOT_COVERED for a creator and for a brand", () => {
    const notCovered = { ...answered, status: "NOT_COVERED" as const, citations: [] };
    const { unmount } = wrap(<AnswerCard question="q?" answer={notCovered} audience="creator" />);
    expect(screen.getByText(/The brand's documents don't cover this — ask the brand directly/))
      .toBeInTheDocument();
    unmount();
    wrap(<AnswerCard question="q?" answer={notCovered} audience="brand" />);
    expect(screen.getByText("Your documents don't cover this.")).toBeInTheDocument();
  });

  it("offers Search or Opportunities for marketplace questions, a polite note otherwise", () => {
    const oos = { ...answered, status: "OUT_OF_SCOPE" as const, citations: [] };
    const { unmount } = wrap(
      <AnswerCard question="q?" answer={{ ...oos, route: "SEARCH", target: "search" }} audience="brand" />,
    );
    expect(screen.getByRole("link", { name: /Open Search/ })).toHaveAttribute("href", paths.dashboard.search);
    unmount();
    const second = wrap(
      <AnswerCard
        question="q?"
        answer={{ ...oos, route: "OPPORTUNITIES", target: "opportunities" }}
        audience="creator"
      />,
    );
    expect(screen.getByRole("link", { name: /Open Opportunities/ })).toHaveAttribute(
      "href",
      paths.dashboard.opportunities,
    );
    second.unmount();
    wrap(<AnswerCard question="q?" answer={oos} audience="creator" />);
    expect(screen.getByText("I can only answer questions about these documents.")).toBeInTheDocument();
  });

  it("marks Hindi answers so Devanagari renders with the right language", () => {
    wrap(
      <AnswerCard
        question="Hair oil की कीमत कितनी है?"
        answer={{ ...answered, answer: "Hair oil की लिस्ट कीमत ₹370 है।", language: "hi" }}
        audience="creator"
      />,
    );
    expect(screen.getByText("Hair oil की लिस्ट कीमत ₹370 है।")).toHaveAttribute("lang", "hi");
    expect(screen.getByText("Hair oil की कीमत कितनी है?")).toHaveAttribute("lang", "hi");
  });
});

// ---- AskPanel ---------------------------------------------------------------------------

describe("AskPanel", () => {
  it("asks, shows loading then the answer, and keeps this session's history", async () => {
    const user = userEvent.setup();
    let resolve: (value: AxiosResponse<KnowledgeAnswer>) => void = () => {};
    const ask = vi
      .spyOn(knowledgeService, "ask")
      .mockImplementationOnce(() => new Promise((r) => (resolve = r)))
      .mockResolvedValueOnce(response({ ...answered, answer: "Tag @aurumfoods." }));
    wrap(<AskPanel audience="creator" campaignId="camp-1" />);

    await user.type(screen.getByLabelText("Your question"), "How much is a box?");
    await user.click(screen.getByRole("button", { name: /Ask/ }));
    expect(screen.getByText("Looking in the documents…")).toBeInTheDocument();
    expect(ask).toHaveBeenCalledWith(expect.any(AbortSignal), {
      question: "How much is a box?",
      campaign_id: "camp-1",
    });
    await act(async () => resolve(response(answered)));
    expect(await screen.findByText("A box of 6 costs ₹249.")).toBeInTheDocument();

    await user.type(screen.getByLabelText("Your question"), "Which handle?{Enter}");
    expect(await screen.findByText("Tag @aurumfoods.")).toBeInTheDocument();
    expect(screen.getByText("Earlier questions")).toBeInTheDocument();
    expect(screen.getByText("A box of 6 costs ₹249.")).toBeInTheDocument();
  });

  it("validates the question before sending", async () => {
    const user = userEvent.setup();
    const ask = vi.spyOn(knowledgeService, "ask");
    wrap(<AskPanel audience="brand" />);
    await user.type(screen.getByLabelText("Your question"), "hi");
    await user.click(screen.getByRole("button", { name: /Ask/ }));
    expect(await screen.findByText("Write at least 3 characters.")).toBeInTheDocument();
    expect(ask).not.toHaveBeenCalled();
  });

  it("shows a friendly message on 429", async () => {
    const user = userEvent.setup();
    vi.spyOn(knowledgeService, "ask").mockRejectedValue(httpError(429, "Wait a minute"));
    wrap(<AskPanel audience="brand" />);
    await user.type(screen.getByLabelText("Your question"), "What is the price?{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "You've asked a lot of questions. Wait a minute and try again",
    );
  });

  it("shows the error screen with a retry on other errors", async () => {
    const user = userEvent.setup();
    const ask = vi
      .spyOn(knowledgeService, "ask")
      .mockRejectedValueOnce(httpError(500))
      .mockResolvedValueOnce(response(answered));
    wrap(<AskPanel audience="brand" />);
    await user.type(screen.getByLabelText("Your question"), "What is the price?{Enter}");
    expect(await screen.findByText("We couldn't get an answer right now.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /try again/i }));
    expect(await screen.findByText("A box of 6 costs ₹249.")).toBeInTheDocument();
    expect(ask).toHaveBeenCalledTimes(2);
  });
});

// ---- KnowledgePage ------------------------------------------------------------------------

describe("KnowledgePage", () => {
  it("polls every 5 s while a document is being read and stops when it is READY", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const list = vi
      .spyOn(brandService, "listMyDocuments")
      .mockResolvedValueOnce(response([doc(DocumentIngestStatus.Pending)]))
      .mockResolvedValueOnce(response([doc(DocumentIngestStatus.Processing)]))
      .mockResolvedValue(response([doc(DocumentIngestStatus.Ready)]));
    wrap(<KnowledgePage />);
    expect(await screen.findByText("Waiting")).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTime(POLL_MS));
    expect(await screen.findByText("Reading")).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTime(POLL_MS));
    expect(await screen.findByText("Ready")).toBeInTheDocument();
    expect(screen.getByText("3 pages · 5 sections")).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTime(POLL_MS * 3));
    expect(list).toHaveBeenCalledTimes(3);
  });

  it("stops polling at FAILED and shows the reason", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const list = vi
      .spyOn(brandService, "listMyDocuments")
      .mockResolvedValueOnce(response([doc(DocumentIngestStatus.Processing)]))
      .mockResolvedValue(
        response([doc(DocumentIngestStatus.Failed, { error: "This PDF is a scan with no text." })]),
      );
    wrap(<KnowledgePage />);
    expect(await screen.findByText("Reading")).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTime(POLL_MS));
    expect(await screen.findByText("This PDF is a scan with no text.")).toBeInTheDocument();
    expect(screen.getByText("Failed")).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTime(POLL_MS * 3));
    expect(list).toHaveBeenCalledTimes(2);
  });
});

// ---- the feature flag ------------------------------------------------------------------

describe("VITE_RAG_ENABLED", () => {
  const knowledgeItem = () => dashboardNavItems.find((item) => item.to === paths.dashboard.knowledge);

  it("hides the nav item, the page and the creator panel when off", async () => {
    vi.stubEnv("VITE_RAG_ENABLED", "false");
    expect(knowledgeItem()?.enabled?.()).toBe(false);
    const list = vi.spyOn(brandService, "listMyDocuments").mockResolvedValue(response([]));
    render(
      <MemoryRouter initialEntries={["/k"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Routes>
          <Route path="/k" element={<KnowledgePage />} />
          <Route path={paths.dashboard.home} element={<p>home</p>} />
        </Routes>
      </MemoryRouter>,
    );
    expect(await screen.findByText("home")).toBeInTheDocument();
    useAuthStore.setState({ activeRole: "CREATOR" });
    wrap(
      <Routes>
        <Route path="/c/:id" element={<CampaignDetailPage />} />
      </Routes>,
      "/c/camp-1",
    );
    expect(screen.queryByText("Ask about this product")).not.toBeInTheDocument();
    await waitFor(() => expect(list.mock.calls.length).toBeLessThanOrEqual(1));
  });

  // Phase 5 (D4): creators ask on B15 only, so the campaign page shows an "Ask about their rules"
  // button (to B15) instead of the embedded panel.
  it("shows the nav item for brands and the Ask button for creators when on", () => {
    expect(knowledgeItem()?.enabled?.()).toBe(true);
    expect(knowledgeItem()?.roles).toEqual(["BRAND"]);
    useAuthStore.setState({ activeRole: "CREATOR" });
    const { unmount } = wrap(
      <Routes>
        <Route path="/c/:id" element={<CampaignDetailPage />} />
      </Routes>,
      "/c/camp-1",
    );
    expect(screen.getByText("Ask about their rules")).toBeInTheDocument();
    unmount();
    useAuthStore.setState({ activeRole: "BRAND" });
    wrap(
      <Routes>
        <Route path="/c/:id" element={<CampaignDetailPage />} />
      </Routes>,
      "/c/camp-1",
    );
    expect(screen.queryByText("Ask about their rules")).not.toBeInTheDocument();
  });
});
