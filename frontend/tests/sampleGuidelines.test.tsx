import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AxiosHeaders, type AxiosResponse } from "axios";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { paths } from "@/app/paths";
import { useAuthStore } from "@/features/auth/authStore";
import { AnswerCard } from "@/features/knowledge/AnswerCard";
import { CreatorAskPage } from "@/pages/dashboard/knowledge/CreatorAskPage";
import { KnowledgeChat } from "@/pages/dashboard/knowledge/KnowledgeChat";
import {
  type KnowledgeCampaign,
  knowledgeCampaignsService,
} from "@/services/Knowledge/knowledgeCampaignsService";
import { knowledgeService } from "@/services/Knowledge/knowledgeService";
import type { KnowledgeAnswer, KnowledgeCitation } from "@/services/Knowledge/types";

// AI sample guidelines (R8): the API's `disclaimer` under the answer and an "AI sample" marker
// on sample citations, both only with VITE_RAG_SAMPLE_GUIDELINES_ENABLED=true.

const LABEL = "Based on a sample guideline written by BrandBridge AI. Not issued by Aurum.";

const sheet: KnowledgeCitation = {
  document_id: "doc-sheet",
  title: "Aurum Millet Bar",
  section_title: "Overview",
  page_from: 1,
  page_to: 1,
  snippet: "A box of 6 costs ₹249.",
  source_kind: "DOCUMENT",
};

const sample: KnowledgeCitation = {
  document_id: "doc-sample",
  title: "Aurum - sample guideline (AI-written)",
  section_title: "Payment",
  page_from: 1,
  page_to: 1,
  snippet: "You will be paid within 15 days once the content is live.",
  source_kind: "AI_SAMPLE_GUIDELINE",
};

const fromSample: KnowledgeAnswer = {
  status: "ANSWERED",
  answer: "You are paid within 15 days once the content is live.",
  route: null,
  target: null,
  fallback: "extractive",
  language: "en",
  citations: [sample, sheet],
  disclaimer: LABEL,
  cache_hit: false,
  prompt_version: "knowledge_answer_v2",
  latency_ms: 900,
};

const wrap = (node: React.ReactNode) =>
  render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>{node}</MemoryRouter>,
  );

beforeEach(() => {
  vi.stubEnv("VITE_RAG_ENABLED", "true");
  useAuthStore.getState().signIn({
    user: { id: "u", email: "u@example.com", roles: ["CREATOR"], is_active: true },
    tokens: { access_token: "t", token_type: "bearer", expires_in: 1800 },
  });
  useAuthStore.getState().setActiveRole("CREATOR");
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
  useAuthStore.getState().clearSession();
});

describe("AnswerCard with sample guidelines", () => {
  it("shows the label under the answer and marks only the sample citation when on", () => {
    vi.stubEnv("VITE_RAG_SAMPLE_GUIDELINES_ENABLED", "true");
    wrap(<AnswerCard question="When am I paid?" answer={fromSample} audience="creator" />);
    expect(screen.getByRole("note", { name: "Sample guideline" })).toHaveTextContent(LABEL);
    const sampleChip = screen.getByRole("button", { name: /sample guideline \(AI-written\)/ });
    expect(sampleChip).toHaveTextContent("AI sample");
    const sheetChip = screen.getByRole("button", { name: /Aurum Millet Bar/ });
    expect(sheetChip).not.toHaveTextContent("AI sample");
  });

  it("has no label when nothing from a sample is cited", () => {
    vi.stubEnv("VITE_RAG_SAMPLE_GUIDELINES_ENABLED", "true");
    const plain = { ...fromSample, citations: [sheet], disclaimer: null };
    wrap(<AnswerCard question="How much is a box?" answer={plain} audience="brand" />);
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
    expect(screen.queryByText("AI sample")).not.toBeInTheDocument();
  });

  it("shows neither the label nor the marker when the flag is off", () => {
    vi.stubEnv("VITE_RAG_SAMPLE_GUIDELINES_ENABLED", "false");
    wrap(<AnswerCard question="When am I paid?" answer={fromSample} audience="creator" />);
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
    expect(screen.queryByText("AI sample")).not.toBeInTheDocument();
  });
});

describe("B15 side card with sample guidelines", () => {
  const item: KnowledgeCampaign = {
    campaign_id: "c-1",
    campaign_name: "Festive gifting boxes",
    brand_id: "b-1",
    brand_name: "Aurum",
    link: "proposal",
    askable: true,
    match_pct: 81,
    documents: { ready: 2, reading: 0, failed: 0 },
    shared_documents: [
      { id: "d-1", title: "Suit sets", filename: "suit-sets.pdf", document_type: "PRODUCT_SHEET",
        product_name: "Suit sets", page_count: 2, sections: 2, status: "ready", source_kind: "DOCUMENT" },
      { id: "d-2", title: "Aurum - sample guideline (AI-written)",
        filename: "ai-sample-guideline-b-1.md", document_type: "GUIDELINE", product_name: null,
        page_count: 1, sections: 9, status: "ready", source_kind: "AI_SAMPLE_GUIDELINE" },
    ],
  };
  const ok = <T,>(data: T) => ({ data, status: 200 }) as AxiosResponse<T>;
  const renderPage = () => {
    vi.spyOn(knowledgeCampaignsService, "get").mockResolvedValue(ok(item));
    vi.spyOn(knowledgeCampaignsService, "list").mockResolvedValue(ok({ items: [item], total: 1 }));
    return render(
      <MemoryRouter
        initialEntries={[paths.dashboard.knowledgeCampaign("c-1")]}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <Routes>
          <Route path={paths.dashboard.knowledgeCampaignPattern} element={<CreatorAskPage />} />
        </Routes>
      </MemoryRouter>,
    );
  };

  it("lists the sample by its title with \"AI sample\" when on", async () => {
    vi.stubEnv("VITE_RAG_SAMPLE_GUIDELINES_ENABLED", "true");
    renderPage();
    const sample = await screen.findByText("Aurum - sample guideline (AI-written)");
    expect(sample).toHaveTextContent("AI sample");
    expect(screen.queryByText("ai-sample-guideline-b-1.md")).not.toBeInTheDocument();
    expect(screen.getByText("suit-sets.pdf")).not.toHaveTextContent("AI sample");
  });

  it("shows no marker when off", async () => {
    vi.stubEnv("VITE_RAG_SAMPLE_GUIDELINES_ENABLED", "false");
    renderPage();
    expect(await screen.findByText("suit-sets.pdf")).toBeInTheDocument();
    expect(screen.queryByText("AI sample")).not.toBeInTheDocument();
  });
});

describe("KnowledgeChat (B15) with sample guidelines", () => {
  it("shows the label under a creator's answer and marks the sample source", async () => {
    vi.stubEnv("VITE_RAG_SAMPLE_GUIDELINES_ENABLED", "true");
    vi.spyOn(knowledgeService, "ask").mockResolvedValue({
      data: fromSample,
      status: 200,
      statusText: "OK",
      headers: {},
      config: { headers: new AxiosHeaders() },
    } as AxiosResponse<KnowledgeAnswer>);
    const user = userEvent.setup();
    wrap(<KnowledgeChat campaignId="c-1" brandName="Aurum" />);
    await user.type(screen.getByLabelText("Your question"), "When am I paid?{Enter}");
    await waitFor(() => expect(screen.getByRole("note")).toHaveTextContent(LABEL));
    expect(screen.getByRole("button", { name: /sample guideline \(AI-written\)/ })).toHaveTextContent(
      "AI sample",
    );
  });
});
