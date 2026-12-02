import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AxiosHeaders, type AxiosResponse } from "axios";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "@/features/auth/authStore";
import { AskPanel } from "@/features/knowledge/AskPanel";
import { KnowledgeChat } from "@/pages/dashboard/knowledge/KnowledgeChat";
import { knowledgeService } from "@/services/Knowledge/knowledgeService";
import type {
  KnowledgeAnswer,
  KnowledgeConversation,
  KnowledgeConversationHistory,
} from "@/services/Knowledge/types";

// Saved Ask conversations (B4): the history list, "New conversation", reopening and deleting a
// thread, and the conversation id that goes with a follow-up, all only with
// VITE_RAG_CONVERSATIONS_ENABLED=true.

const ok = <T,>(data: T) =>
  ({ data, status: 200, statusText: "OK", headers: {}, config: { headers: new AxiosHeaders() } }) as AxiosResponse<T>;

const LABEL = "Based on a sample guideline written by BrandBridge AI. Not issued by Aurum.";

const answer = (text: string, conversationId: string | null): KnowledgeAnswer => ({
  status: "ANSWERED",
  answer: text,
  route: null,
  target: null,
  fallback: "none",
  language: "en",
  citations: [],
  disclaimer: null,
  conversation_id: conversationId,
  cache_hit: false,
  prompt_version: "v2",
  latency_ms: 10,
});

const thread = (id: string, title: string, campaign: string | null = null): KnowledgeConversation => ({
  conversation_id: id,
  title,
  campaign_id: campaign,
  message_count: 2,
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:05:00Z",
});

const saved: KnowledgeConversationHistory = {
  conversation_id: "t-1",
  title: "What are the usage rights?",
  messages: [
    {
      id: "m-1",
      question: "What are the usage rights?",
      answer: "We can reuse your content for 60 days.",
      status: "ANSWERED",
      campaign_id: null,
      product_id: null,
      citations: [
        {
          document_id: "d-1",
          title: "Aurum - sample guideline (AI-written)",
          section_title: "Usage rights",
          page_from: 1,
          page_to: 1,
          snippet: "We can reuse your content for 60 days.",
          source_kind: "AI_SAMPLE_GUIDELINE",
        },
      ],
      disclaimer: LABEL,
      created_at: "2026-12-01T10:00:00Z",
    },
  ],
};

const wrap = (node: React.ReactNode) =>
  render(<MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>{node}</MemoryRouter>);

beforeEach(() => {
  vi.stubEnv("VITE_RAG_ENABLED", "true");
  vi.stubEnv("VITE_RAG_CONVERSATIONS_ENABLED", "true");
  vi.stubEnv("VITE_RAG_SAMPLE_GUIDELINES_ENABLED", "true");
  useAuthStore.getState().signIn({
    user: { id: "u", email: "u@example.com", roles: ["BRAND"], is_active: true },
    tokens: { access_token: "t", token_type: "bearer", expires_in: 1800 },
  });
  useAuthStore.getState().setActiveRole("BRAND");
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
  useAuthStore.getState().clearSession();
});

function mockApi(items: KnowledgeConversation[]) {
  const list = vi
    .spyOn(knowledgeService.conversations, "list")
    .mockResolvedValue(ok({ items, total: items.length, limit: 50, offset: 0 }));
  const history = vi.spyOn(knowledgeService.conversations, "history").mockResolvedValue(ok(saved));
  const remove = vi.spyOn(knowledgeService.conversations, "remove").mockResolvedValue(ok(undefined));
  return { list, history, remove };
}

describe("AskPanel with saved conversations", () => {
  it("shows nothing and never calls the thread endpoints when the flag is off", () => {
    vi.stubEnv("VITE_RAG_CONVERSATIONS_ENABLED", "false");
    const { list } = mockApi([]);
    wrap(<AskPanel audience="brand" />);
    expect(screen.queryByText("Saved conversations")).not.toBeInTheDocument();
    expect(list).not.toHaveBeenCalled();
  });

  it("sends no conversation id when off and keeps the answer", async () => {
    vi.stubEnv("VITE_RAG_CONVERSATIONS_ENABLED", "false");
    const ask = vi.spyOn(knowledgeService, "ask").mockResolvedValue(ok(answer("Paid in 15 days.", null)));
    const user = userEvent.setup();
    wrap(<AskPanel audience="brand" />);
    await user.type(screen.getByLabelText("Your question"), "When are creators paid?{Enter}");
    await screen.findByText("Paid in 15 days.");
    expect(ask.mock.calls[0][1]).not.toHaveProperty("conversation_id");
  });

  it("lists this role's threads, and a follow-up carries the thread's id", async () => {
    mockApi([thread("t-1", "What are the usage rights?")]);
    const ask = vi
      .spyOn(knowledgeService, "ask")
      .mockResolvedValueOnce(ok(answer("First answer.", "t-9")))
      .mockResolvedValueOnce(ok(answer("Second answer.", "t-9")));
    const user = userEvent.setup();
    wrap(<AskPanel audience="brand" />);
    expect(await screen.findByText("What are the usage rights?")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Your question"), "When are creators paid?{Enter}");
    await screen.findByText("First answer.");
    expect(ask.mock.calls[0][1]).not.toHaveProperty("conversation_id");
    await user.type(screen.getByLabelText("Your question"), "And how?{Enter}");
    await screen.findByText("Second answer.");
    expect(ask.mock.calls[1][1]).toMatchObject({ conversation_id: "t-9" });
  });

  it("opens a saved thread with its label and AI sample marker as it was shown", async () => {
    mockApi([thread("t-1", "What are the usage rights?")]);
    const user = userEvent.setup();
    wrap(<AskPanel audience="brand" />);
    await user.click(await screen.findByRole("button", { name: /Open conversation: What are the usage rights\?/ }));
    expect(await screen.findByText("We can reuse your content for 60 days.", { selector: "p, div, span" })).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent(LABEL);
    expect(screen.getByText("AI sample")).toBeInTheDocument();
  });

  it("starts a new conversation without the old id", async () => {
    mockApi([thread("t-1", "What are the usage rights?")]);
    const ask = vi.spyOn(knowledgeService, "ask").mockResolvedValue(ok(answer("A fresh answer.", "t-2")));
    const user = userEvent.setup();
    wrap(<AskPanel audience="brand" />);
    await user.click(await screen.findByRole("button", { name: /Open conversation/ }));
    await screen.findByRole("note");
    await user.click(screen.getByRole("button", { name: "New conversation" }));
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Your question"), "Something else?{Enter}");
    await screen.findByText("A fresh answer.");
    expect(ask.mock.calls[0][1]).not.toHaveProperty("conversation_id");
  });

  it("deletes a thread and clears it when it was the open one", async () => {
    const api = mockApi([thread("t-1", "What are the usage rights?")]);
    const user = userEvent.setup();
    wrap(<AskPanel audience="brand" />);
    await user.click(await screen.findByRole("button", { name: /Open conversation/ }));
    await screen.findByRole("note");
    api.list.mockResolvedValue(ok({ items: [], total: 0, limit: 50, offset: 0 }));
    await user.click(screen.getByRole("button", { name: /Delete conversation: What are the usage rights\?/ }));
    await waitFor(() => expect(api.remove).toHaveBeenCalledWith(expect.anything(), "t-1"));
    await waitFor(() => expect(screen.queryByRole("note")).not.toBeInTheDocument());
    expect(await screen.findByText("Your conversations will appear here.")).toBeInTheDocument();
  });
});

describe("KnowledgeChat with saved conversations", () => {
  it("lists only this campaign's threads", async () => {
    mockApi([thread("t-1", "Question in this campaign", "c-1"), thread("t-2", "Question elsewhere", "c-2")]);
    wrap(<KnowledgeChat campaignId="c-1" brandName="Aurum" />);
    expect(await screen.findByText("Question in this campaign")).toBeInTheDocument();
    expect(screen.queryByText("Question elsewhere")).not.toBeInTheDocument();
  });

  it("reopens a thread into the chat with the label, then continues it", async () => {
    mockApi([thread("t-1", "What are the usage rights?", "c-1")]);
    const ask = vi.spyOn(knowledgeService, "ask").mockResolvedValue(ok(answer("For 60 days.", "t-1")));
    const user = userEvent.setup();
    wrap(<KnowledgeChat campaignId="c-1" brandName="Aurum" />);
    await user.click(await screen.findByRole("button", { name: /Open conversation/ }));
    expect(await screen.findByRole("note")).toHaveTextContent(LABEL);
    await user.type(screen.getByLabelText("Your question"), "And for how long?{Enter}");
    await screen.findByText("For 60 days.");
    expect(ask.mock.calls[0][1]).toMatchObject({ conversation_id: "t-1", campaign_id: "c-1" });
    expect(within(screen.getByRole("region", { name: /Saved conversations/ })).getByText("What are the usage rights?")).toBeInTheDocument();
  });
});
