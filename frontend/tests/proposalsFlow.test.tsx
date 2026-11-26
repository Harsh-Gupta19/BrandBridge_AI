import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AxiosHeaders, type AxiosResponse } from "axios";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CollaborationDetailPage } from "@/pages/dashboard/collaborations/CollaborationDetailPage";
import { ApplyPage } from "@/pages/dashboard/creator-portal/ApplyPage";
import { aiService } from "@/services/Ai/aiService";
import type { ProposalDraft } from "@/services/Ai/types";
import { proposalService } from "@/services/Proposals/proposalService";
import type { ApplyContext, CollaborationDetail, ProposalDetail } from "@/services/Proposals/types";

function response<T>(data: T): AxiosResponse<T> {
  return { data, status: 200, statusText: "OK", headers: {}, config: { headers: new AxiosHeaders() } };
}

const context = (overrides: Partial<ApplyContext> = {}): ApplyContext => ({
  campaign_id: "c1",
  creator_id: "k1",
  title: "Festive gifting boxes",
  brand_name: "Sattva Foods",
  brand_industry: null,
  brand_city: "Mumbai",
  starts_on: "2026-10-12",
  ends_on: "2026-10-26",
  cap: 18000,
  exclusivity_days: null,
  exclusivity_scope: null,
  constraints: [],
  lines: [{ content_type: "INSTAGRAM_REEL", platform: "INSTAGRAM", quantity: 1, unit_rate: 12000 }],
  card_total: 12000,
  floor: null,
  slots_total: null,
  slots_used: 0,
  checks: [],
  match_score_id: "m1",
  reciprocal: 0.81,
  open_proposal_id: null,
  draft: "Hi Sattva Foods team, template.",
  saved_draft: false,
  ...overrides,
});

const aiDraft: ProposalDraft = {
  sender: "creator", subject: "Proposal", message: "Hi Sattva team, AI words.", source: "ai",
  note: null, prompt_version: "proposal_draft_v1", guideline_sources: [], sent: false, run_id: "run-1",
};

function open(path: string, route: string, element: JSX.Element) {
  return render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        <Route path={route} element={element} />
      </Routes>
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
});

describe("C01 Apply: the AI-drafted message (LangChain)", () => {
  it("starts from the AI draft, labels it, and Save draft sends its run", async () => {
    vi.stubEnv("VITE_AI_CHAINS_ENABLED", "true");
    vi.spyOn(proposalService, "applyContext").mockResolvedValue(response(context()));
    const draft = vi.spyOn(aiService, "proposalDraft").mockResolvedValue(response(aiDraft));
    const pitch = vi
      .spyOn(proposalService, "pitch")
      .mockResolvedValue(response({ status: "DRAFT" } as ProposalDetail));
    open("/o/c1/apply", "/o/:id/apply", <ApplyPage />);
    expect(await screen.findByDisplayValue("Hi Sattva team, AI words.")).toBeInTheDocument();
    expect(screen.getByText("AI-assisted draft")).toBeInTheDocument();
    expect(draft).toHaveBeenCalledWith(expect.anything(), "c1", "k1");
    await userEvent.click(screen.getByRole("button", { name: "Redraft" }));
    await waitFor(() => expect(draft).toHaveBeenCalledTimes(2));
    await userEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await waitFor(() => expect(pitch).toHaveBeenCalled());
    expect(pitch.mock.calls[0][2]).toMatchObject({
      status: "DRAFT", ai_draft_run_id: "run-1", message: "Hi Sattva team, AI words.", amount: 12000,
    });
    expect(await screen.findByText("Saved draft")).toBeInTheDocument();
  });

  it("with AI off keeps the suggestion and offers Reset, not Redraft", async () => {
    vi.spyOn(proposalService, "applyContext").mockResolvedValue(response(context()));
    const draft = vi.spyOn(aiService, "proposalDraft");
    open("/o/c1/apply", "/o/:id/apply", <ApplyPage />);
    expect(await screen.findByDisplayValue("Hi Sattva Foods team, template.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Redraft" })).not.toBeInTheDocument();
    expect(draft).not.toHaveBeenCalled();
  });
});

describe("C06 Agreement drafted by AI", () => {
  it("shows the AI badge, each clause's source and flags the template clause", async () => {
    const detail = {
      id: "col1", my_side: "CREATOR", status: "ACTIVE", campaign: { id: "c1", title: "Diwali", status: "PUBLISHED" },
      brand: { id: "b1", name: "Aurum Foods" }, creator: { id: "k1", name: "Priya" },
      agreed_amount: 18000, currency: "INR", starts_on: null, ends_on: null, paid_at: null, created_at: null,
      agreement_status: "DRAFT", agreement_version: 1, brand_approved_at: null, creator_approved_at: null,
      deliverables: [], proposal_id: "p1", context: null, outcome: null, messages: [],
      permissions: { next_status: null, can_cancel: true, can_mark_paid: false, can_draft_agreement: true, can_approve_agreement: true, can_message: true },
      agreement: {
        id: "a1", version: 1, draft_text: "", evidence_refs: [], generated_by: "AI_DRAFT", status: "DRAFT",
        brand_approved_at: "2026-10-11T10:02:00Z", creator_approved_at: null, created_at: "2026-10-11T10:00:00Z",
        clauses: [
          { number: 4, title: "Fee", text: "Aurum Foods pays INR 18,000.", sources: [{ kind: "PROPOSAL", label: "proposal v2", flagged: false }] },
          { number: 5, title: "Disclosure", text: "Marked as a paid partnership.", sources: [{ kind: "TEMPLATE", label: "platform template", flagged: true }] },
        ],
      },
    } as unknown as CollaborationDetail;
    vi.spyOn(proposalService, "collaboration").mockResolvedValue(response(detail));
    open("/col/col1", "/col/:id", <CollaborationDetailPage />);
    expect(await screen.findByText("AI draft, checked")).toBeInTheDocument();
    expect(screen.getByText("Aurum Foods pays INR 18,000.")).toBeInTheDocument();
    expect(screen.getAllByText("proposal v2").length).toBeGreaterThan(0);
    expect(screen.getByText(/Flagged for you/)).toBeInTheDocument();
  });
});
